import os
import sys
import threading
from typing import Optional
from cryptography.fernet import Fernet, InvalidToken
from app.core.config import settings

_PREFIX = "enc:v1:"
_LOCK = threading.Lock()
_EPHEMERAL_KEY: Optional[bytes] = None


def _get_fernet() -> Fernet:
    global _EPHEMERAL_KEY
    env_key = (os.environ.get("AI_ENCRYPTION_KEY") or "").strip()
    if env_key:
        return Fernet(env_key.encode("utf-8"))

    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        with _LOCK:
            if _EPHEMERAL_KEY is None:
                _EPHEMERAL_KEY = Fernet.generate_key()
            return Fernet(_EPHEMERAL_KEY)

    key_path = os.path.join(settings.STORAGE_DIR, ".ai_secret_key")
    with _LOCK:
        if os.path.isfile(key_path):
            with open(key_path, "rb") as f:
                return Fernet(f.read().strip())

        os.makedirs(settings.STORAGE_DIR, mode=0o700, exist_ok=True)
        new_key = Fernet.generate_key()
        try:
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.write(fd, new_key)
            finally:
                os.close(fd)
            return Fernet(new_key)
        except FileExistsError:
            with open(key_path, "rb") as f:
                return Fernet(f.read().strip())


def is_encrypted_secret(value: Optional[str]) -> bool:
    return bool(value and value.startswith(_PREFIX))


def encrypt_secret(value: Optional[str]) -> Optional[str]:
    if not value:
        return value
    if is_encrypted_secret(value):
        return value
    token = _get_fernet().encrypt(value.encode("utf-8")).decode("ascii")
    return f"{_PREFIX}{token}"


def decrypt_secret(value: Optional[str]) -> Optional[str]:
    if not value:
        return value
    if not is_encrypted_secret(value):
        return value
    raw = value[len(_PREFIX):].encode("ascii")
    try:
        return _get_fernet().decrypt(raw).decode("utf-8")
    except (InvalidToken, ValueError):
        return None
