from pathlib import Path
from fastapi.testclient import TestClient

from app.core.path_security import is_ollama_url_loopback
from app.models.entities import File, Media, Source
from app.services.source_service import (
    VOLUME_MARKER_FILENAME,
    quick_verify_sources,
    read_volume_marker,
)


def test_volume_marker_created_and_blocks_swapped_disk_wipe(client: TestClient, auth_headers, db, tmp_path: Path):
    disk_dir = tmp_path / "ext_disk"
    disk_dir.mkdir()
    photo = disk_dir / "keep.jpg"
    photo.write_bytes(b"hello-photo")

    res = client.post(
        "/api/v1/sources",
        json={"name": "MyDisk", "source_type": "external_drive", "root_path": str(disk_dir)},
        headers=auth_headers,
    )
    assert res.status_code == 201
    src_id = res.json()["id"]
    marker = read_volume_marker(str(disk_dir))
    assert marker is not None
    assert (disk_dir / VOLUME_MARKER_FILENAME).is_file()

    src = db.query(Source).filter(Source.id == src_id).first()
    assert src.persistent_identifier == marker

    # Add indexed file record
    m = Media(user_id=src.user_id, media_type="image", canonical_sha256="1" * 64)
    db.add(m)
    db.flush()
    f = File(
        media_id=m.id,
        source_id=src.id,
        filename="keep.jpg",
        relative_path="keep.jpg",
        extension="jpg",
        mime_type="image/jpeg",
        size_bytes=11,
        sha256="1" * 64,
        availability_status="available",
    )
    db.add(f)
    db.commit()

    # Simulate swapped disk mounted at the exact same path with a DIFFERENT marker ID
    photo.unlink()
    (disk_dir / "other_disk_file.jpg").write_bytes(b"other")
    (disk_dir / VOLUME_MARKER_FILENAME).write_text("different-disk-uuid\n", encoding="utf-8")

    verify_res = quick_verify_sources(db, src.user_id, source_id=src.id)
    assert verify_res["checked_sources"] == 0
    assert verify_res["newly_missing"] == 0
    db.refresh(f)
    assert f.availability_status == "available"


def test_allow_cloud_metadata_setting_roundtrip(client: TestClient, auth_headers):
    get_res = client.get("/api/v1/ai/settings", headers=auth_headers)
    assert get_res.status_code == 200
    assert get_res.json()["allow_cloud_metadata"] is True

    put_res = client.put(
        "/api/v1/ai/settings",
        json={"allow_cloud_metadata": False, "provider": "gemini"},
        headers=auth_headers,
    )
    assert put_res.status_code == 200
    assert put_res.json()["allow_cloud_metadata"] is False
    assert is_ollama_url_loopback("http://127.0.0.1:11434") is True
    assert is_ollama_url_loopback("http://example.com:11434") is False
