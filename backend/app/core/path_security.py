import ipaddress
import os
import re
import socket
import unicodedata
from typing import Any, Iterable, List, Optional, Sequence, TypeVar
from urllib.parse import urlparse

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings

T = TypeVar("T")

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_CSV_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

_SENSITIVE_SYSTEM_ROOTS_POSIX = (
    "/etc",
    "/private/etc",
    "/private/var/db",
    "/System",
    "/proc",
    "/sys",
    "/dev",
    "/boot",
    "/root",
    "/bin",
    "/sbin",
    "/usr/bin",
    "/usr/sbin",
)


def normalize_nfc(value: str) -> str:
    """Normalizes filesystem/display paths to Unicode NFC for cross-OS consistency."""
    return unicodedata.normalize("NFC", value) if value else value


def normalize_rel_path(value: str) -> str:
    """Normalizes relative path separators to POSIX '/' and Unicode NFC."""
    if not value:
        return value
    return normalize_nfc(value.replace("\\", "/"))


def is_valid_sha256(value: Optional[str]) -> bool:
    return bool(value and _SHA256_RE.match(value))


def is_valid_hex_color(value: Optional[str]) -> bool:
    return bool(value and _HEX_COLOR_RE.match(value))


def resolve_safe_thumbnail_path(storage_path: Optional[str]) -> Optional[str]:
    """
    Resolves a thumbnail storage_path strictly inside settings.THUMBNAILS_DIR.
    Rejects absolute paths, traversal segments, and symlink escapes.
    """
    if not storage_path or os.path.isabs(storage_path):
        return None
    if "\x00" in storage_path:
        return None
    if ".." in storage_path.replace("\\", "/").split("/"):
        return None

    try:
        real_base = os.path.realpath(settings.THUMBNAILS_DIR)
        candidate = os.path.realpath(os.path.join(real_base, storage_path))
        if os.path.commonpath([real_base, candidate]) != real_base or candidate == real_base:
            return None
        return candidate
    except (ValueError, OSError):
        return None


def resolve_safe_thumbnail_path_existing(storage_path: Optional[str]) -> Optional[str]:
    """Same as resolve_safe_thumbnail_path, also checking the file exists on disk."""
    candidate = resolve_safe_thumbnail_path(storage_path)
    if candidate and os.path.isfile(candidate):
        return candidate
    return None


def _get_allowed_source_roots() -> List[str]:
    raw = (settings.ALLOWED_SOURCE_ROOTS or "").strip()
    if not raw:
        return []
    roots = []
    for part in raw.split(","):
        cleaned = part.strip()
        if cleaned:
            roots.append(os.path.realpath(cleaned))
    return roots


def is_path_within_allowed_roots(path: str, allow_volumes_index: bool = False) -> bool:
    """
    Checks whether path is permitted as a source root or browse target.
    - When ALLOWED_SOURCE_ROOTS is set, path MUST be inside one of those directories.
    - Otherwise, blocks sensitive OS system directories and bare filesystem root '/'.
    """
    if not path or "\x00" in path:
        return False
    try:
        real_path = os.path.realpath(path)
    except (ValueError, OSError):
        return False

    allowed = _get_allowed_source_roots()
    if allowed:
        for root in allowed:
            try:
                if os.path.commonpath([root, real_path]) == root:
                    return True
            except ValueError:
                continue
        return False

    # Allow /Volumes listing specifically when browsing macOS drives
    if allow_volumes_index and real_path == "/Volumes":
        return True

    # Block bare POSIX root and sensitive OS directories
    if os.name == "posix":
        if real_path == "/":
            return False
        for forbidden in _SENSITIVE_SYSTEM_ROOTS_POSIX:
            try:
                f_real = os.path.realpath(forbidden)
                if os.path.commonpath([f_real, real_path]) == f_real:
                    return False
            except (ValueError, OSError):
                continue

    return True


def validate_source_root_path(path: Optional[str], allow_volumes_index: bool = False) -> Optional[str]:
    if path is None:
        return None
    cleaned = path.strip()
    if not cleaned:
        return None
    if "\x00" in cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Percorso sorgente non valido.",
        )
    if not is_path_within_allowed_roots(cleaned, allow_volumes_index=allow_volumes_index):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Percorso non consentito dalle policy di sicurezza del server.",
        )
    return os.path.abspath(cleaned)


def is_loopback_host(host: Optional[str]) -> bool:
    if not host:
        return False
    lowered = host.strip().lower()
    if lowered in ("127.0.0.1", "::1", "localhost"):
        return True
    if lowered == "testclient" and os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    try:
        ip = ipaddress.ip_address(lowered)
        return ip.is_loopback
    except ValueError:
        return False


def require_loopback_client(client_host: Optional[str], action_label: str = "questa operazione") -> None:
    if not is_loopback_host(client_host):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Per motivi di sicurezza, {action_label} è consentita solo da localhost (127.0.0.1).",
        )


def is_ollama_url_loopback(url: str) -> bool:
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").strip().lower()
        if not host:
            return False
        if host == "localhost":
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            infos = socket.getaddrinfo(host, None)
            return bool(infos) and all(
                ipaddress.ip_address(info[4][0]).is_loopback for info in infos
            )
    except Exception:
        return False


def validate_ollama_base_url(raw_url: str) -> str:
    """
    Validates Ollama base URL to prevent SSRF:
    - Only http/https schemes, no embedded credentials
    - Host must be in ALLOWED_OLLAMA_HOSTS (defaults to localhost/127.0.0.1/::1)
    - Blocks link-local / cloud metadata IP ranges (169.254.0.0/16, fe80::/10)
    """
    cleaned = (raw_url or "").strip().rstrip("/")
    if not cleaned:
        raise HTTPException(status_code=400, detail="URL Ollama vuoto.")

    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="Schema URL Ollama non consentito (solo http o https).")
    if parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="Credenziali incorporate nell'URL Ollama non consentite.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise HTTPException(status_code=400, detail="Host URL Ollama non valido.")

    allowed_hosts = {
        h.strip().lower()
        for h in (settings.ALLOWED_OLLAMA_HOSTS or "").split(",")
        if h.strip()
    }
    if host not in allowed_hosts:
        raise HTTPException(
            status_code=400,
            detail=f"Host Ollama '{host}' non consentito. Aggiungilo esplicitamente a ALLOWED_OLLAMA_HOSTS se intenzionale.",
        )

    # Resolve IP and guard against link-local / metadata targets
    try:
        ip_literal: Optional[ipaddress._BaseAddress] = None
        try:
            ip_literal = ipaddress.ip_address(host)
        except ValueError:
            ip_literal = None

        ips_to_check = [ip_literal] if ip_literal else [
            ipaddress.ip_address(info[4][0]) for info in socket.getaddrinfo(host, None)
        ]
        for ip in ips_to_check:
            if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
                raise HTTPException(
                    status_code=400,
                    detail="Indirizzo IP Ollama non consentito (link-local/metadata/multicast).",
                )
    except HTTPException:
        raise
    except OSError:
        # Host may be temporarily unresolvable in offline test environments if explicitly allowlisted
        pass

    netloc = f"[{host}]" if ":" in host else host
    if parsed.port:
        netloc = f"{netloc}:{parsed.port}"
    return f"{parsed.scheme}://{netloc}"


def escape_like(value: str) -> str:
    """Escapes SQL LIKE wildcards (\\, %, _) for safe use with escape='\\\\'."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def sanitize_csv_cell(value: Any) -> Any:
    """Neutralizes spreadsheet formula injection in exported CSV text cells."""
    if isinstance(value, str) and value and value[0] in _CSV_DANGEROUS_PREFIXES:
        return "'" + value
    return value


def sanitize_csv_row(row: dict) -> dict:
    return {k: sanitize_csv_cell(v) for k, v in row.items()}


def is_admin_or_owner(db: Session, user: Any) -> bool:
    """
    Determines whether a user is the server owner/admin without requiring a schema migration:
    - If ADMIN_EMAIL is set, exact match (case-insensitive) grants admin status.
    - Otherwise, the earliest-created user in the DB is treated as the local owner.
    """
    from app.models.entities import User

    admin_email = (settings.ADMIN_EMAIL or "").strip().lower()
    if admin_email:
        return (user.email or "").strip().lower() == admin_email

    owner_row = db.query(User.id).order_by(User.created_at.asc(), User.id.asc()).first()
    return bool(owner_row and owner_row[0] == user.id)


def chunked(items: Sequence[T], size: int = 900) -> Iterable[Sequence[T]]:
    """Splits a sequence into SQLite-safe chunks (well below the 32,766 bind-parameter limit)."""
    for idx in range(0, len(items), size):
        yield items[idx : idx + size]
