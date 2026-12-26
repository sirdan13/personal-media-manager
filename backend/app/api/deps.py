import threading
import time
from typing import Optional, Dict
from fastapi import Depends, HTTPException, status, Query, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.entities import User

SESSION_COOKIE_NAME = "pmm_session"
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)

# Lightweight short-TTL cache for high-frequency media/thumbnail auth checks
_USER_EXISTS_CACHE: Dict[str, float] = {}
_USER_CACHE_LOCK = threading.Lock()
_USER_CACHE_TTL_SECONDS = 30.0


def invalidate_user_auth_cache(user_id: Optional[str] = None) -> None:
    with _USER_CACHE_LOCK:
        if user_id:
            _USER_EXISTS_CACHE.pop(user_id, None)
        else:
            _USER_EXISTS_CACHE.clear()


def _resolve_user_from_payload(db: Session, payload: Optional[dict], allow_cache: bool = False) -> User:
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticazione richiesta o token scaduto",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user_id = str(payload["sub"])

    if allow_cache:
        now = time.time()
        with _USER_CACHE_LOCK:
            cached_exp = _USER_EXISTS_CACHE.get(user_id)
        if cached_exp and cached_exp > now:
            stub = User(id=user_id)
            return stub

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        invalidate_user_auth_cache(user_id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Utente non trovato",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if allow_cache:
        with _USER_CACHE_LOCK:
            _USER_EXISTS_CACHE[user_id] = time.time() + _USER_CACHE_TTL_SECONDS
    return user


def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> User:
    raw_token = token or request.cookies.get(SESSION_COOKIE_NAME)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticazione richiesta o token mancante",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(raw_token)
    return _resolve_user_from_payload(db, payload, allow_cache=False)


def get_current_user_from_header_or_query(
    request: Request,
    token: Optional[str] = Query(None),
    db: Session = Depends(get_db)
) -> User:
    raw_token = None
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        raw_token = auth_header.split(" ", 1)[1].strip()
    if not raw_token:
        raw_token = request.cookies.get(SESSION_COOKIE_NAME)
    # Allow deprecated ?token= query param only outside production mode
    if not raw_token and settings.ENV != "production":
        raw_token = token
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticazione richiesta o token mancante",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(raw_token)
    return _resolve_user_from_payload(db, payload, allow_cache=True)
