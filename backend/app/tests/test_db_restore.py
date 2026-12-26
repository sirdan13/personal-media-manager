import io
import sqlite3
from pathlib import Path
from fastapi.testclient import TestClient

from app.core.config import settings


def test_restore_rejects_invalid_file_and_non_owner(client: TestClient, auth_headers, other_user_headers):
    # Non-owner forbidden
    res_forbidden = client.post(
        "/api/v1/settings/backup/db/restore",
        files={"file": ("bad.db", io.BytesIO(b"not sqlite"), "application/octet-stream")},
        headers=other_user_headers,
    )
    assert res_forbidden.status_code == 403

    # Owner with non-SQLite payload rejected
    res_bad = client.post(
        "/api/v1/settings/backup/db/restore",
        files={"file": ("bad.db", io.BytesIO(b"not sqlite content"), "application/octet-stream")},
        headers=auth_headers,
    )
    assert res_bad.status_code == 400


def test_restore_valid_sqlite_backup(client: TestClient, auth_headers, tmp_path: Path, monkeypatch):
    live_db = tmp_path / "live.db"
    src_db = tmp_path / "upload.db"
    for p in (live_db, src_db):
        conn = sqlite3.connect(str(p))
        conn.execute("CREATE TABLE users (id TEXT PRIMARY KEY)")
        conn.execute("CREATE TABLE sources (id TEXT PRIMARY KEY)")
        conn.execute("CREATE TABLE media (id TEXT PRIMARY KEY)")
        conn.execute("CREATE TABLE files (id TEXT PRIMARY KEY)")
        if p == src_db:
            conn.execute("INSERT INTO users VALUES ('u1')")
        conn.commit()
        conn.close()

    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite:///{live_db}")
    res = client.post(
        "/api/v1/settings/backup/db/restore",
        files={"file": ("backup.db", io.BytesIO(src_db.read_bytes()), "application/x-sqlite3")},
        headers=auth_headers,
    )
    assert res.status_code == 200
    assert res.json()["status"] == "restored"
    assert res.json()["safety_backup"] is not None

    check = sqlite3.connect(str(live_db))
    assert check.execute("SELECT id FROM users").fetchall() == [("u1",)]
    check.close()
