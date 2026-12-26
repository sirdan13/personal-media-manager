import os
import secrets
import sys
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_DATA_DIR = os.environ.get("STORAGE_DIR") or os.path.abspath(os.path.join(os.path.dirname(__file__), "../../data"))
_DEFAULT_DB_PATH = os.environ.get("DATABASE_PATH") or os.path.join(_DEFAULT_DATA_DIR, "personal_media_manager.db")
_DEFAULT_THUMBS_DIR = os.environ.get("THUMBNAILS_DIR") or os.path.join(_DEFAULT_DATA_DIR, "thumbnails")

_WEAK_SECRET_PLACEHOLDERS = {
    "dev-secret-key-change-in-production-1234567890",
    "pmm-secure-token-secret-change-in-production-2026",
    "generate-a-secure-random-key-with-openssl-rand-hex-32",
    "change-me",
    "secret",
}


def _resolve_secret_key(storage_dir: str, env_mode: str) -> str:
    env_key = (os.environ.get("JWT_SECRET_KEY") or os.environ.get("SECRET_KEY") or "").strip()
    if env_key:
        if env_mode == "production" and (env_key in _WEAK_SECRET_PLACEHOLDERS or len(env_key) < 32):
            raise RuntimeError(
                "JWT_SECRET_KEY non valido o troppo debole in produzione (minimo 32 caratteri casuali)."
            )
        return env_key

    if env_mode == "production":
        raise RuntimeError("JWT_SECRET_KEY obbligatorio quando ENV=production.")

    # Never write secret files during automated test runs
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return secrets.token_hex(32)

    os.makedirs(storage_dir, exist_ok=True)
    secret_file = os.path.join(storage_dir, ".jwt_secret")
    if os.path.isfile(secret_file):
        try:
            with open(secret_file, "r", encoding="utf-8") as f:
                persisted = f.read().strip()
            if len(persisted) >= 32:
                return persisted
        except OSError:
            pass

    generated = secrets.token_hex(32)
    try:
        fd = os.open(secret_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, generated.encode("utf-8"))
        finally:
            os.close(fd)
        return generated
    except FileExistsError:
        try:
            with open(secret_file, "r", encoding="utf-8") as f:
                persisted = f.read().strip()
            if len(persisted) >= 32:
                return persisted
        except OSError:
            pass
    except OSError:
        pass
    return generated


_ENV_MODE = (os.environ.get("ENV") or "local").strip().lower()


class Settings(BaseSettings):
    PROJECT_NAME: str = "Personal Media Manager API"
    VERSION: str = "0.1.0"
    API_V1_STR: str = "/api/v1"
    ENV: str = _ENV_MODE
    ENABLE_API_DOCS: bool = (
        os.environ.get("ENABLE_API_DOCS", "false" if _ENV_MODE == "production" else "true").lower()
        in ("1", "true", "yes")
    )

    # Security
    SECRET_KEY: str = _resolve_secret_key(_DEFAULT_DATA_DIR, _ENV_MODE)
    ALGORITHM: str = os.environ.get("JWT_ALGORITHM") or "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.environ.get("JWT_ACCESS_TOKEN_EXPIRE_MINUTES") or 60 * 24)  # 24 hours
    ALLOW_REGISTRATION: bool = (
        os.environ.get("ALLOW_REGISTRATION", "false" if _ENV_MODE == "production" else "true").lower()
        in ("1", "true", "yes")
    )
    ADMIN_EMAIL: str = os.environ.get("ADMIN_EMAIL") or ""
    ALLOWED_SOURCE_ROOTS: str = os.environ.get("ALLOWED_SOURCE_ROOTS") or ""
    ALLOWED_OLLAMA_HOSTS: str = os.environ.get("ALLOWED_OLLAMA_HOSTS") or "localhost,127.0.0.1,::1"
    LOGIN_RATE_LIMIT_MAX_ATTEMPTS: int = int(os.environ.get("LOGIN_RATE_LIMIT_MAX_ATTEMPTS") or 10)
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = int(os.environ.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS") or 300)

    # Database
    DATABASE_URL: str = os.environ.get("DATABASE_URL") or f"sqlite:///{_DEFAULT_DB_PATH}"

    # Storage
    STORAGE_DIR: str = _DEFAULT_DATA_DIR
    THUMBNAILS_DIR: str = _DEFAULT_THUMBS_DIR

    # Thumbnail Profiles
    THUMBNAIL_PROFILES: dict = {
        "compact": {"max_edge": 240, "quality": 55},
        "balanced": {"max_edge": 320, "quality": 65},
        "high": {"max_edge": 384, "quality": 75},
    }

    # CORS
    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8089",
        "http://127.0.0.1:8089",
    ]

    # AI Configuration
    GEMINI_API_KEY: str | None = os.environ.get("GEMINI_API_KEY")
    GEMINI_API_BASE: str = "https://generativelanguage.googleapis.com/v1beta"
    GEMINI_DEFAULT_MODEL: str = os.environ.get("GEMINI_DEFAULT_MODEL") or "auto"
    AI_REQUEST_TIMEOUT_SECONDS: int = 60
    AI_CACHE_TTL_DAYS: int = 30

    model_config = SettingsConfigDict(env_file=".env", extra="allow")


settings = Settings()

# Ensure directories exist with private permissions when newly created
os.makedirs(settings.STORAGE_DIR, mode=0o700, exist_ok=True)
os.makedirs(settings.THUMBNAILS_DIR, mode=0o700, exist_ok=True)
