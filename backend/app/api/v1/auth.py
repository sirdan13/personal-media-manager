from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.schemas.user import UserCreate, UserLogin, UserOut, Token
from app.services.auth_service import create_user, authenticate_user
from app.core.security import create_access_token, decode_access_token, revoke_token_payload
from app.api.deps import get_current_user, invalidate_user_auth_cache, oauth2_scheme
from app.models.entities import User

router = APIRouter(prefix="/auth", tags=["Autenticazione"])


@router.post("/register", response_model=Token, status_code=status.HTTP_201_CREATED)
def register(user_in: UserCreate, db: Session = Depends(get_db)):
    user = create_user(db, user_in)
    token = create_access_token(user.id)
    return Token(access_token=token, token_type="bearer", user=UserOut.model_validate(user))


@router.post("/login", response_model=Token)
def login(login_data: UserLogin, request: Request, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else None
    user = authenticate_user(db, login_data, client_ip=client_ip)
    token = create_access_token(user.id)
    return Token(access_token=token, token_type="bearer", user=UserOut.model_validate(user))


@router.post("/logout")
def logout(token: str = Depends(oauth2_scheme), current_user: User = Depends(get_current_user)):
    payload = decode_access_token(token)
    if payload:
        revoke_token_payload(payload)
    invalidate_user_auth_cache(current_user.id)
    return {"status": "ok"}


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return UserOut.model_validate(current_user)
