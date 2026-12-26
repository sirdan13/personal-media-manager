from datetime import datetime, timedelta, timezone
import threading
import time
import uuid
from typing import Optional, Any, Dict
import bcrypt
import jwt
from app.core.config import settings

MAX_BCRYPT_PASSWORD_BYTES = 72

# Precomputed dummy hash to equalize timing on unknown-email logins
DUMMY_PASSWORD_HASH = bcrypt.hashpw(b"timing-equalization-dummy-value", bcrypt.gensalt(rounds=12)).decode("utf-8")

# In-memory revoked token JTI store: {jti: expiry_unix_ts}
_REVOKED_TOKENS: Dict[str, float] = {}
_REVOKED_LOCK = threading.Lock()


def hash_password(password: str) -> str:
    pwd_bytes = password.encode("utf-8")
    if len(pwd_bytes) > MAX_BCRYPT_PASSWORD_BYTES:
        raise ValueError("La password non può superare i 72 byte UTF-8.")
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        pwd_bytes = plain_password.encode("utf-8")
        if len(pwd_bytes) > MAX_BCRYPT_PASSWORD_BYTES:
            return False
        hash_bytes = hashed_password.encode("utf-8")
        return bcrypt.checkpw(pwd_bytes, hash_bytes)
    except Exception:
        return False


def create_access_token(subject: str | Any, expires_delta: Optional[timedelta] = None) -> str:
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode = {
        "exp": expire,
        "iat": now,
        "jti": uuid.uuid4().hex,
        "sub": str(subject),
    }
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def revoke_token_payload(payload: dict) -> None:
    jti = payload.get("jti")
    exp = payload.get("exp")
    if not jti:
        return
    now_ts = time.time()
    exp_ts = float(exp) if isinstance(exp, (int, float)) else (now_ts + settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    with _REVOKED_LOCK:
        # Opportunistic cleanup of expired entries
        if len(_REVOKED_TOKENS) > 1000:
            expired = [k for k, v in _REVOKED_TOKENS.items() if v <= now_ts]
            for k in expired:
                _REVOKED_TOKENS.pop(k, None)
        _REVOKED_TOKENS[str(jti)] = exp_ts


def is_token_revoked(payload: dict) -> bool:
    jti = payload.get("jti")
    if not jti:
        return False
    now_ts = time.time()
    with _REVOKED_LOCK:
        exp_ts = _REVOKED_TOKENS.get(str(jti))
        if exp_ts is None:
            return False
        if exp_ts <= now_ts:
            _REVOKED_TOKENS.pop(str(jti), None)
            return False
        return True


def decode_access_token(token: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if is_token_revoked(payload):
            return None
        return payload
    except jwt.PyJWTError:
        return None
