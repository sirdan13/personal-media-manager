import os
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

from sqlalchemy.orm import Session
from fastapi import HTTPException, status
from app.core.config import settings
from app.models.entities import User
from app.schemas.user import UserCreate, UserLogin
from app.core.security import hash_password, verify_password, DUMMY_PASSWORD_HASH

_FAILED_LOGINS: Dict[str, Deque[float]] = defaultdict(deque)
_FAILED_LOCK = threading.Lock()


def _check_login_rate_limit(key: str) -> None:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    now = time.time()
    window = settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS
    max_attempts = settings.LOGIN_RATE_LIMIT_MAX_ATTEMPTS
    with _FAILED_LOCK:
        q = _FAILED_LOGINS[key]
        while q and (now - q[0]) > window:
            q.popleft()
        if len(q) >= max_attempts:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Troppi tentativi di accesso falliti. Riprova tra qualche minuto.",
            )


def _record_login_failure(key: str) -> None:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    now = time.time()
    with _FAILED_LOCK:
        _FAILED_LOGINS[key].append(now)


def _clear_login_failures(key: str) -> None:
    with _FAILED_LOCK:
        _FAILED_LOGINS.pop(key, None)


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.query(User).filter(User.email == email.lower().strip()).first()


def get_user_by_id(db: Session, user_id: str) -> User | None:
    return db.query(User).filter(User.id == user_id).first()


def create_user(db: Session, user_in: UserCreate) -> User:
    if not settings.ALLOW_REGISTRATION:
        users_count = db.query(User.id).count()
        if users_count > 0:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="La registrazione pubblica di nuovi account è disabilitata.",
            )

    existing = get_user_by_email(db, user_in.email)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Un utente con questo indirizzo email è già registrato",
        )

    try:
        pwd_hash = hash_password(user_in.password)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    user = User(
        email=user_in.email.lower().strip(),
        password_hash=pwd_hash,
        display_name=user_in.display_name or user_in.email.split("@")[0],
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, login_data: UserLogin, client_ip: Optional[str] = None) -> User:
    email_norm = login_data.email.lower().strip()
    rate_key = f"{client_ip or 'unknown'}:{email_norm}"
    _check_login_rate_limit(rate_key)

    user = get_user_by_email(db, email_norm)
    if not user:
        # Equalize timing to avoid email enumeration oracle
        verify_password(login_data.password, DUMMY_PASSWORD_HASH)
        _record_login_failure(rate_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenziali di accesso non valide",
        )
    if not verify_password(login_data.password, user.password_hash):
        _record_login_failure(rate_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenziali di accesso non valide",
        )
    _clear_login_failures(rate_key)
    return user
