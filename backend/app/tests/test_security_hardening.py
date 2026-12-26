from datetime import datetime, timezone
import os
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.path_security import (
    escape_like,
    resolve_safe_thumbnail_path,
    sanitize_csv_cell,
    validate_ollama_base_url,
)
from app.models.entities import ScanJob


def test_sha256_path_traversal_rejected(client: TestClient, auth_headers):
    src = client.post(
        "/api/v1/sources",
        json={"name": "SecSrc", "source_type": "local_folder"},
        headers=auth_headers,
    )
    assert src.status_code == 201
    source_id = src.json()["id"]

    start = client.post(
        f"/api/v1/scans/{source_id}/start",
        json={"total_files_discovered": 1},
        headers=auth_headers,
    )
    assert start.status_code == 201
    scan_id = start.json()["id"]

    for bad_sha in ["../../evil", "/etc/passwd", "a" * 63, "z" * 64]:
        res = client.post(
            f"/api/v1/scans/{scan_id}/batch",
            json={
                "items": [
                    {
                        "filename": "x.jpg",
                        "relative_path": "x.jpg",
                        "extension": "jpg",
                        "mime_type": "image/jpeg",
                        "size_bytes": 10,
                        "sha256": bad_sha,
                    }
                ]
            },
            headers=auth_headers,
        )
        assert res.status_code == 422, f"Expected 422 for sha256={bad_sha!r}, got {res.status_code}"


def test_resolve_safe_thumbnail_path_blocks_escapes():
    assert resolve_safe_thumbnail_path("../../etc/passwd") is None
    assert resolve_safe_thumbnail_path("/tmp/escape.webp") is None
    assert resolve_safe_thumbnail_path("ab/cd/../../ef.webp") is None
    assert resolve_safe_thumbnail_path("ab/cd/file.webp") is not None


def test_backup_db_requires_owner_and_bearer_header(client: TestClient, auth_headers, other_user_headers):
    # Query token must not authenticate backup/db anymore
    token = auth_headers["Authorization"].split(" ", 1)[1]
    res_q = client.get(f"/api/v1/settings/backup/db?token={token}")
    assert res_q.status_code == 401

    # Non-owner authenticated user must be denied
    res_other = client.get("/api/v1/settings/backup/db", headers=other_user_headers)
    assert res_other.status_code == 403

    # Owner with Bearer header succeeds
    res_owner = client.get("/api/v1/settings/backup/db", headers=auth_headers)
    assert res_owner.status_code == 200


def test_browse_filesystem_requires_owner(client: TestClient, auth_headers, other_user_headers):
    res = client.get("/api/v1/sources/browse/filesystem", headers=other_user_headers)
    assert res.status_code == 403


def test_source_root_path_blocks_system_roots(client: TestClient, auth_headers):
    for bad_root in ["/", "/etc", "/System"]:
        if os.path.exists(bad_root):
            res = client.post(
                "/api/v1/sources",
                json={"name": "Bad", "source_type": "local_folder", "root_path": bad_root},
                headers=auth_headers,
            )
            assert res.status_code == 403, f"Expected 403 for root_path={bad_root}"


def test_maintenance_cleanup_scoped_to_user(client: TestClient, auth_headers, other_user_headers, db):
    owner_src = client.post(
        "/api/v1/sources",
        json={"name": "OwnerScanSrc", "source_type": "local_folder"},
        headers=auth_headers,
    ).json()
    job = ScanJob(
        source_id=owner_src["id"],
        status="running",
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    # Second user runs cleanup -> must NOT touch owner's running scan
    res = client.post("/api/v1/settings/maintenance/cleanup-stale-scans", headers=other_user_headers)
    assert res.status_code == 200
    assert res.json()["recovered_count"] == 0
    db.refresh(job)
    assert job.status == "running"

    # Owner runs cleanup -> recovers own scan
    res_own = client.post("/api/v1/settings/maintenance/cleanup-stale-scans", headers=auth_headers)
    assert res_own.status_code == 200
    assert res_own.json()["recovered_count"] >= 1
    db.refresh(job)
    assert job.status == "failed"


def test_ollama_ssrf_validation(client: TestClient, auth_headers):
    for bad_url in [
        "http://169.254.169.254/latest/meta-data",
        "http://evil.example.com:11434",
        "file:///etc/passwd",
        "http://user:pass@localhost:11434",
    ]:
        res = client.put(
            "/api/v1/ai/settings",
            json={"ollama_base_url": bad_url},
            headers=auth_headers,
        )
        assert res.status_code == 400, f"Expected 400 for ollama_base_url={bad_url}"

    assert validate_ollama_base_url("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"


def test_bcrypt_long_password_rejected_cleanly(client: TestClient):
    res = client.post(
        "/api/v1/auth/register",
        json={"email": "longpwd@example.com", "password": "A" * 80},
    )
    assert res.status_code == 422


def test_logout_revokes_token(client: TestClient):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "logout.user@example.com", "password": "StrongPassword123!"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_tag_color_validated(client: TestClient, auth_headers):
    res = client.post(
        "/api/v1/tags",
        json={"name": "badcolor", "color": "red;background:url(x)"},
        headers=auth_headers,
    )
    assert res.status_code == 422


def test_allow_registration_blocks_when_disabled(client: TestClient, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_REGISTRATION", False)
    res = client.post(
        "/api/v1/auth/register",
        json={"email": "blocked.user@example.com", "password": "StrongPassword123!"},
    )
    assert res.status_code == 403


def test_csv_and_like_helpers():
    assert sanitize_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_csv_cell("+1+2") == "'+1+2"
    assert sanitize_csv_cell("photo.jpg") == "photo.jpg"
    assert escape_like("a%b_c\\d") == "a\\%b\\_c\\\\d"


def test_security_headers_present(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert res.headers.get("Referrer-Policy") == "same-origin"


def test_httponly_cookie_session_flow(client: TestClient):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "cookie.user@example.com", "password": "StrongPassword123!"},
    )
    assert reg.status_code == 201
    set_cookie = reg.headers.get("set-cookie", "").lower()
    assert "pmm_session=" in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie

    # Subsequent call works via cookie alone (no Authorization header)
    me_res = client.get("/api/v1/auth/me")
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "cookie.user@example.com"

    # Logout clears cookie and revokes token
    out_res = client.post("/api/v1/auth/logout")
    assert out_res.status_code == 200
    client.cookies.clear()
    assert client.get("/api/v1/auth/me").status_code == 401
