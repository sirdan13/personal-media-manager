from sqlalchemy import text
from app.core.database import ensure_files_fts
from app.models.entities import File, Media, Source


def test_files_fts_sync_and_search(client, auth_headers, db):
    # Ensure FTS5 table + triggers exist without committing the outer test transaction
    ensure_files_fts(db.get_bind(), commit=False)

    src = client.post(
        "/api/v1/sources",
        json={"name": "FTSSrc", "source_type": "local_folder"},
        headers=auth_headers,
    ).json()

    owner_id = db.query(Source).filter(Source.id == src["id"]).first().user_id
    m = Media(
        user_id=owner_id,
        media_type="image",
        canonical_sha256="a" * 64,
        place_name="Città di Roma, IT",
    )
    db.add(m)
    db.flush()
    f = File(
        media_id=m.id,
        source_id=src["id"],
        filename="Vacanza_Colosseo.jpg",
        relative_path="2024/Roma/Vacanza_Colosseo.jpg",
        extension="jpg",
        mime_type="image/jpeg",
        size_bytes=1234,
        sha256="a" * 64,
        metadata_json='{"make":"Apple","model":"iPhone 15 Pro"}',
        availability_status="available",
    )
    db.add(f)
    db.commit()

    # Check diacritics-insensitive & EXIF search via API
    for q in ["Colosseo", "citta", "iPhone", "roma"]:
        res = client.get(f"/api/v1/media?search={q}", headers=auth_headers)
        assert res.status_code == 200
        ids = [item["id"] for item in res.json()]
        assert m.id in ids, f"Expected media {m.id} to match search={q!r}"

    # Verify delete trigger cleans up files_fts
    db.delete(f)
    db.commit()
    left = db.execute(text("SELECT count(*) FROM files_fts WHERE media_id = :mid"), {"mid": m.id}).scalar()
    assert left == 0
