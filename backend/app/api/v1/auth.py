from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db
from app.schemas.user import UserCreate, UserLogin, UserOut, Token
from app.services.auth_service import create_user, authenticate_user
from app.core.security import create_access_token, decode_access_token, revoke_token_payload
from app.api.deps import (
    SESSION_COOKIE_NAME,
    get_current_user,
    invalidate_user_auth_cache,
    oauth2_scheme,
)
from app.models.entities import User

router = APIRouter(prefix="/auth", tags=["Autenticazione"])


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    is_https = (
        request.url.scheme == "https"
        or (request.headers.get("x-forwarded-proto") or "").lower().startswith("https")
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )


@router.post("/register", response_model=Token, status_code=status.HTTP_201_CREATED)
def register(user_in: UserCreate, request: Request, response: Response, db: Session = Depends(get_db)):
    user = create_user(db, user_in)
    token = create_access_token(user.id)
    _set_session_cookie(response, request, token)
    return Token(access_token=token, token_type="bearer", user=UserOut.model_validate(user))


@router.post("/login", response_model=Token)
def login(login_data: UserLogin, request: Request, response: Response, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else None
    user = authenticate_user(db, login_data, client_ip=client_ip)
    token = create_access_token(user.id)
    _set_session_cookie(response, request, token)
    return Token(access_token=token, token_type="bearer", user=UserOut.model_validate(user))


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    token: str | None = Depends(oauth2_scheme),
    current_user: User = Depends(get_current_user),
):
    raw_token = token or request.cookies.get(SESSION_COOKIE_NAME)
    if raw_token:
        payload = decode_access_token(raw_token)
        if payload:
            revoke_token_payload(payload)
    invalidate_user_auth_cache(current_user.id)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/", samesite="lax", httponly=True)
    return {"status": "ok"}


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return UserOut.model_validate(current_user)
