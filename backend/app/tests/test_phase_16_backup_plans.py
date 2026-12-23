import hashlib
import json
import os
from datetime import datetime, timezone
from app.models.entities import File, Media, Source, User


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_backup_plans_full_lifecycle(client, db, auth_headers, tmp_path):
    user = db.query(User).filter(User.email == "test@example.com").first()
    assert user is not None

    disk_online = tmp_path / "disk_online"
    disk_target = tmp_path / "disk_target"
    disk_offline_path = tmp_path / "disk_offline_missing"
    disk_online.mkdir()
    disk_target.mkdir()
    # Intentionally do NOT create disk_offline_path so it is offline

    src_online = Source(user_id=user.id, name="MacBook", root_path=str(disk_online), source_type="local_folder")
    src_offline = Source(user_id=user.id, name="Toshiba_Offline", root_path=str(disk_offline_path), source_type="local_folder", status="offline")
    src_target = Source(user_id=user.id, name="006_Toshiba", root_path=str(disk_target), source_type="local_folder")
    db.add_all([src_online, src_offline, src_target])
    db.flush()

    # Create 2 Apple files on src_online, 1 Apple file on src_offline, 1 Sony file on src_online
    p1 = disk_online / "IMG_001.JPG"
    p2 = disk_online / "IMG_002.JPG"
    p4 = disk_online / "DSC_004.JPG"
    d1, d2, d3, d4 = b"apple-photo-1", b"apple-photo-2", b"apple-photo-3-offline", b"sony-photo-4"
    p1.write_bytes(d1)
    p2.write_bytes(d2)
    p4.write_bytes(d4)

    h1, h2, h3, h4 = _sha256_bytes(d1), _sha256_bytes(d2), _sha256_bytes(d3), _sha256_bytes(d4)
    m1 = Media(user_id=user.id, canonical_sha256=h1, media_type="image")
    m2 = Media(user_id=user.id, canonical_sha256=h2, media_type="image")
    m3 = Media(user_id=user.id, canonical_sha256=h3, media_type="image")
    m4 = Media(user_id=user.id, canonical_sha256=h4, media_type="image")
    db.add_all([m1, m2, m3, m4])
    db.flush()

    apple_meta = json.dumps({"Make": "Apple", "Model": "iPhone 13 Pro"})
    sony_meta = json.dumps({"Make": "SONY", "Model": "ILCE-7M4"})
    db.add_all([
        File(media_id=m1.id, source_id=src_online.id, filename="IMG_001.JPG", relative_path="IMG_001.JPG", extension="jpg", mime_type="image/jpeg", size_bytes=len(d1), sha256=h1, metadata_json=apple_meta, availability_status="available"),
        File(media_id=m2.id, source_id=src_online.id, filename="IMG_002.JPG", relative_path="IMG_002.JPG", extension="jpg", mime_type="image/jpeg", size_bytes=len(d2), sha256=h2, metadata_json=apple_meta, availability_status="available"),
        File(media_id=m3.id, source_id=src_offline.id, filename="IMG_003.JPG", relative_path="IMG_003.JPG", extension="jpg", mime_type="image/jpeg", size_bytes=len(d3), sha256=h3, metadata_json=apple_meta, availability_status="available"),
        File(media_id=m4.id, source_id=src_online.id, filename="DSC_004.JPG", relative_path="DSC_004.JPG", extension="jpg", mime_type="image/jpeg", size_bytes=len(d4), sha256=h4, metadata_json=sony_meta, availability_status="available"),
    ])
    db.commit()

    # 1. Create plan from filter_params (Apple, not in 006_Toshiba, unprotected)
    res_create = client.post(
        "/api/v1/backup-plans",
        headers=auth_headers,
        json={
            "name": "Apple mancanti su 006_Toshiba",
            "target_source_id": src_target.id,
            "filter_params": {
                "camera_make": "Apple",
                "exclude_source_id": src_target.id,
                "protection_status": "unprotected",
            },
        },
    )
    assert res_create.status_code == 200, res_create.text
    plan = res_create.json()
    plan_id = plan["id"]
    assert plan["total_items"] == 3  # m1, m2, m3 (not m4 Sony)
    assert plan["completed_items"] == 0
    assert plan["ready_now_count"] == 2  # m1 and m2 are on online disk, m3 is offline
    assert plan["target_online"] is True

    # 2. Detail shows ready_only=True returns 2 items
    res_detail = client.get(f"/api/v1/backup-plans/{plan_id}?ready_only=true", headers=auth_headers)
    assert res_detail.status_code == 200
    detail = res_detail.json()
    assert detail["total_filtered_items"] == 2
    item_m1 = next(it for it in detail["items"] if it["media_id"] == m1.id)
    assert item_m1["protection_status"] == "unprotected"

    # 3. Single-item execution for m1
    res_exec_single = client.post(
        f"/api/v1/backup-plans/{plan_id}/execute",
        headers=auth_headers,
        json={"item_ids": [item_m1["id"]]},
    )
    assert res_exec_single.status_code == 200, res_exec_single.text
    exec_single = res_exec_single.json()
    assert exec_single["copied_count"] == 1
    assert exec_single["plan"]["completed_items"] == 1
    assert exec_single["plan"]["ready_now_count"] == 1
    assert os.path.exists(disk_target / "IMG_001.JPG")

    # Verify m1 is now protected (2+ disks) in plan detail
    res_detail_after_single = client.get(f"/api/v1/backup-plans/{plan_id}?status_filter=completed", headers=auth_headers)
    assert res_detail_after_single.status_code == 200
    completed_items = res_detail_after_single.json()["items"]
    assert len(completed_items) == 1
    assert completed_items[0]["protection_status"] == "protected"

    # 4. Massive execution copies remaining ready item (m2) and skips offline (m3)
    res_exec_all = client.post(f"/api/v1/backup-plans/{plan_id}/execute", headers=auth_headers, json={})
    assert res_exec_all.status_code == 200, res_exec_all.text
    exec_all = res_exec_all.json()
    assert exec_all["copied_count"] == 1
    assert exec_all["skipped_offline_count"] == 1
    assert exec_all["plan"]["completed_items"] == 2
    assert exec_all["plan"]["pending_items"] == 1
    assert exec_all["plan"]["ready_now_count"] == 0
    assert os.path.exists(disk_target / "IMG_002.JPG")

    # 5. Add m4 manually to existing plan, then remove it, then delete plan
    res_add = client.post(f"/api/v1/backup-plans/{plan_id}/items", headers=auth_headers, json={"media_ids": [m4.id]})
    assert res_add.status_code == 200
    assert res_add.json()["added_count"] == 1

    res_del = client.delete(f"/api/v1/backup-plans/{plan_id}", headers=auth_headers)
    assert res_del.status_code == 200
    assert client.get("/api/v1/backup-plans", headers=auth_headers).json()["plans"] == []


def test_backup_plan_path_convention_detection_and_pattern_copy(client, db, auth_headers, tmp_path):
    user = db.query(User).filter(User.email == "test@example.com").first()
    assert user is not None

    disk_src = tmp_path / "macbook"
    disk_tgt = tmp_path / "toshiba_006"
    disk_src.mkdir()
    disk_tgt.mkdir()

    src = Source(user_id=user.id, name="MacBook", root_path=str(disk_src), source_type="local_folder")
    tgt = Source(user_id=user.id, name="006_Toshiba", root_path=str(disk_tgt), source_type="local_folder")
    db.add_all([src, tgt])
    db.flush()

    # Seed existing indexed files on target disk following 'DL iPhone/YYYY-MM/file'
    for idx, ym in enumerate(["2022-12", "2023-08", "2024-11"]):
        h = _sha256_bytes(f"existing-{idx}".encode())
        m_ex = Media(user_id=user.id, canonical_sha256=h, media_type="image")
        db.add(m_ex)
        db.flush()
        db.add(
            File(
                media_id=m_ex.id,
                source_id=tgt.id,
                filename=f"OLD_{idx}.JPG",
                relative_path=f"DL iPhone/{ym}/OLD_{idx}.JPG",
                extension="jpg",
                mime_type="image/jpeg",
                size_bytes=10,
                sha256=h,
                availability_status="available",
            )
        )

    # New 2025 photo on MacBook in an arbitrary source path
    (disk_src / "Desktop" / "Export").mkdir(parents=True, exist_ok=True)
    p_new = disk_src / "Desktop" / "Export" / "IMG_2025.JPG"
    d_new = b"new-2025-iphone-photo"
    p_new.write_bytes(d_new)
    h_new = _sha256_bytes(d_new)
    m_new = Media(
        user_id=user.id,
        canonical_sha256=h_new,
        media_type="image",
        captured_at=datetime(2025, 3, 14, 10, 30, tzinfo=timezone.utc),
    )
    db.add(m_new)
    db.flush()
    db.add(
        File(
            media_id=m_new.id,
            source_id=src.id,
            filename="IMG_2025.JPG",
            relative_path="Desktop/Export/IMG_2025.JPG",
            extension="jpg",
            mime_type="image/jpeg",
            size_bytes=len(d_new),
            sha256=h_new,
            availability_status="available",
        )
    )
    db.commit()

    # 1. Suggest path convention
    res_sug = client.post(
        "/api/v1/backup-plans/suggest-path",
        headers=auth_headers,
        json={"target_source_id": tgt.id, "media_ids": [m_new.id]},
    )
    assert res_sug.status_code == 200, res_sug.text
    sug = res_sug.json()
    assert sug["recommended_strategy"] == "pattern"
    assert sug["recommended_subfolder"] == "DL iPhone"
    assert sug["recommended_pattern"] == "{yyyy-mm}/{filename}"
    assert sug["preview_examples"][0]["dest_path"] == "DL iPhone/2025-03/IMG_2025.JPG"

    # 2. Create plan with detected pattern
    res_plan = client.post(
        "/api/v1/backup-plans",
        headers=auth_headers,
        json={
            "name": "iPhone 2025",
            "target_source_id": tgt.id,
            "target_subfolder": sug["recommended_subfolder"],
            "path_strategy": sug["recommended_strategy"],
            "path_pattern": sug["recommended_pattern"],
            "media_ids": [m_new.id],
        },
    )
    assert res_plan.status_code == 200, res_plan.text
    plan_id = res_plan.json()["id"]

    # Detail shows computed dest_relative_path
    detail = client.get(f"/api/v1/backup-plans/{plan_id}", headers=auth_headers).json()
    assert detail["items"][0]["dest_relative_path"] == "DL iPhone/2025-03/IMG_2025.JPG"

    # 3. Execute and verify physical file lands in DL iPhone/2025-03/IMG_2025.JPG
    res_exec = client.post(f"/api/v1/backup-plans/{plan_id}/execute", headers=auth_headers, json={})
    assert res_exec.status_code == 200, res_exec.text
    assert res_exec.json()["copied_count"] == 1
    assert os.path.exists(disk_tgt / "DL iPhone" / "2025-03" / "IMG_2025.JPG")


def test_multi_and_exclude_camera_makes_filter_and_plan(client, db, auth_headers, tmp_path):
    user = db.query(User).filter(User.email == "test@example.com").first()
    assert user is not None

    disk = tmp_path / "src_disk"
    disk.mkdir()
    src = Source(user_id=user.id, name="MainDisk", root_path=str(disk), source_type="local_folder")
    tgt = Source(user_id=user.id, name="BackupDisk", root_path=str(tmp_path / "tgt"), source_type="local_folder")
    db.add_all([src, tgt])
    db.flush()

    samples = [
        ("apple.jpg", {"Make": "Apple"}),
        ("nikon1.nef", {"Make": "NIKON"}),
        ("nikon2.nef", {"Make": "NIKON CORPORATION"}),
        ("sony.jpg", {"Make": "SONY"}),
        ("nomake.mov", {}),  # e.g. video/screenshot without Make
    ]
    for fname, meta in samples:
        h = _sha256_bytes(fname.encode())
        m = Media(user_id=user.id, canonical_sha256=h, media_type="image")
        db.add(m)
        db.flush()
        db.add(
            File(
                media_id=m.id,
                source_id=src.id,
                filename=fname,
                relative_path=fname,
                extension=fname.split(".")[-1],
                mime_type="image/jpeg",
                size_bytes=10,
                sha256=h,
                metadata_json=json.dumps(meta),
                availability_status="available",
            )
        )
    db.commit()

    # Include Apple + SONY
    res_inc = client.get(
        "/api/v1/media?camera_makes=Apple&camera_makes=SONY",
        headers=auth_headers,
    )
    assert res_inc.status_code == 200
    inc_names = {it["primary_filename"] for it in res_inc.json()}
    assert inc_names == {"apple.jpg", "sony.jpg"}

    # Exclude NIKON & NIKON CORPORATION (must keep apple, sony, AND nomake.mov!)
    res_exc = client.get(
        "/api/v1/media?exclude_camera_makes=NIKON&exclude_camera_makes=NIKON%20CORPORATION",
        headers=auth_headers,
    )
    assert res_exc.status_code == 200
    exc_names = {it["primary_filename"] for it in res_exc.json()}
    assert exc_names == {"apple.jpg", "sony.jpg", "nomake.mov"}

    # Save Backup Plan using exclude_camera_makes
    res_plan = client.post(
        "/api/v1/backup-plans",
        headers=auth_headers,
        json={
            "name": "Tutto tranne Nikon",
            "target_source_id": tgt.id,
            "filter_params": {"exclude_camera_makes": ["NIKON", "NIKON CORPORATION"]},
        },
    )
    assert res_plan.status_code == 200, res_plan.text
    assert res_plan.json()["total_items"] == 3


def test_size_filter_and_plan_modification_and_batch_remove(client, db, auth_headers, tmp_path):
    user = db.query(User).filter(User.email == "test@example.com").first()
    assert user is not None

    disk = tmp_path / "src_sz"
    disk.mkdir()
    src = Source(user_id=user.id, name="SrcDisk", root_path=str(disk), source_type="local_folder")
    tgt1 = Source(user_id=user.id, name="Tgt1", root_path=str(tmp_path / "t1"), source_type="local_folder")
    tgt2 = Source(user_id=user.id, name="Tgt2", root_path=str(tmp_path / "t2"), source_type="local_folder")
    db.add_all([src, tgt1, tgt2])
    db.flush()

    # 1 MB vs 10 MB vs 60 MB
    sizes = [
        ("small.jpg", 1 * 1024 * 1024),
        ("medium.jpg", 10 * 1024 * 1024),
        ("huge.mov", 60 * 1024 * 1024),
    ]
    for fname, sz in sizes:
        h = _sha256_bytes(fname.encode())
        m = Media(user_id=user.id, canonical_sha256=h, media_type="image")
        db.add(m)
        db.flush()
        db.add(
            File(
                media_id=m.id,
                source_id=src.id,
                filename=fname,
                relative_path=fname,
                extension=fname.split(".")[-1],
                mime_type="image/jpeg",
                size_bytes=sz,
                sha256=h,
                availability_status="available",
            )
        )
    db.commit()

    # Size filter: 5 MB .. 25 MB -> only medium.jpg
    res_sz = client.get("/api/v1/media?min_size_mb=5&max_size_mb=25", headers=auth_headers)
    assert res_sz.status_code == 200
    assert [it["primary_filename"] for it in res_sz.json()] == ["medium.jpg"]

    # Create plan with all 3 items
    res_plan = client.post(
        "/api/v1/backup-plans",
        headers=auth_headers,
        json={"name": "Piano Originale", "target_source_id": tgt1.id, "filter_params": {}},
    )
    assert res_plan.status_code == 200
    plan_id = res_plan.json()["id"]

    # Update plan name, target_source_id, strategy, subfolder, pattern
    res_upd = client.patch(
        f"/api/v1/backup-plans/{plan_id}",
        headers=auth_headers,
        json={
            "name": "Piano Modificato",
            "target_source_id": tgt2.id,
            "path_strategy": "pattern",
            "target_subfolder": "Archive",
            "path_pattern": "{yyyy-mm}/{filename}",
        },
    )
    assert res_upd.status_code == 200, res_upd.text
    upd = res_upd.json()
    assert upd["name"] == "Piano Modificato"
    assert upd["target_source_id"] == tgt2.id
    assert upd["path_strategy"] == "pattern"

    # Batch remove 2 items
    detail = client.get(f"/api/v1/backup-plans/{plan_id}?sort_by=size_desc", headers=auth_headers).json()
    assert detail["items"][0]["filename"] == "huge.mov"
    to_remove = [detail["items"][0]["id"], detail["items"][1]["id"]]
    res_rem = client.post(
        f"/api/v1/backup-plans/{plan_id}/items/remove-batch",
        headers=auth_headers,
        json={"item_ids": to_remove},
    )
    assert res_rem.status_code == 200
    assert res_rem.json()["deleted_count"] == 2
    detail_after = client.get(f"/api/v1/backup-plans/{plan_id}", headers=auth_headers).json()
    assert detail_after["plan"]["total_items"] == 1


def test_browse_offline_source_and_split_compare(client, db, auth_headers, tmp_path):
    user = db.query(User).filter(User.email == "test@example.com").first()
    assert user is not None

    src_a = Source(user_id=user.id, name="Disco_A_Offline", root_path=str(tmp_path / "missing_a"), source_type="local_folder", status="offline")
    src_b = Source(user_id=user.id, name="Disco_B_Offline", root_path=str(tmp_path / "missing_b"), source_type="local_folder", status="offline")
    db.add_all([src_a, src_b])
    db.flush()

    h_shared = _sha256_bytes(b"shared-photo")
    h_only_a = _sha256_bytes(b"only-a-photo")
    m_shared = Media(user_id=user.id, canonical_sha256=h_shared, media_type="image")
    m_only_a = Media(user_id=user.id, canonical_sha256=h_only_a, media_type="image")
    db.add_all([m_shared, m_only_a])
    db.flush()

    db.add_all([
        File(media_id=m_shared.id, source_id=src_a.id, filename="SHARED.JPG", relative_path="2024/2024-05/SHARED.JPG", extension="jpg", mime_type="image/jpeg", size_bytes=100, sha256=h_shared, availability_status="available"),
        File(media_id=m_only_a.id, source_id=src_a.id, filename="ONLY_A.JPG", relative_path="2024/2024-05/ONLY_A.JPG", extension="jpg", mime_type="image/jpeg", size_bytes=200, sha256=h_only_a, availability_status="available"),
        File(media_id=m_shared.id, source_id=src_b.id, filename="SHARED_COPY.JPG", relative_path="Backup/SHARED_COPY.JPG", extension="jpg", mime_type="image/jpeg", size_bytes=100, sha256=h_shared, availability_status="available"),
    ])
    db.commit()

    # Browse root of offline Disco A
    res_root = client.get(f"/api/v1/sources/{src_a.id}/browse", headers=auth_headers)
    assert res_root.status_code == 200, res_root.text
    root = res_root.json()
    assert len(root["folders"]) == 1
    assert root["folders"][0]["name"] == "2024"
    assert root["folders"][0]["file_count"] == 2

    # Browse subfolder with compare_source_id=src_b.id
    res_sub = client.get(
        f"/api/v1/sources/{src_a.id}/browse?path=2024/2024-05&compare_source_id={src_b.id}",
        headers=auth_headers,
    )
    assert res_sub.status_code == 200
    sub = res_sub.json()
    by_name = {f["filename"]: f for f in sub["files"]}
    assert by_name["SHARED.JPG"]["exists_on_other"] is True
    assert by_name["ONLY_A.JPG"]["exists_on_other"] is False

    # Dashboard stats refresh
    res_stats = client.get("/api/v1/media/dashboard/stats?refresh=true", headers=auth_headers)
    assert res_stats.status_code == 200
    assert res_stats.json()["total_photos"] == 2


def test_source_notes_and_content_analyzer(client, db, auth_headers, tmp_path):
    user = db.query(User).filter(User.email == "test@example.com").first()
    assert user is not None

    src = Source(user_id=user.id, name="Archive_2024", root_path=str(tmp_path / "arch"), source_type="local_folder", status="offline")
    db.add(src)
    db.flush()

    h1 = _sha256_bytes(b"cam-photo-1")
    m1 = Media(
        user_id=user.id,
        canonical_sha256=h1,
        media_type="image",
        captured_at=datetime(2023, 7, 15, tzinfo=timezone.utc),
        place_name="Roma",
    )
    db.add(m1)
    db.flush()
    db.add(
        File(
            media_id=m1.id,
            source_id=src.id,
            filename="IMG_1.JPG",
            relative_path="Vacanze/Roma_2023/IMG_1.JPG",
            extension="jpg",
            mime_type="image/jpeg",
            size_bytes=5_000_000,
            sha256=h1,
            metadata_json=json.dumps({"Make": "Apple", "Model": "iPhone 14 Pro"}),
            availability_status="available",
        )
    )
    db.commit()

    # Save manual notes
    res_patch = client.patch(
        f"/api/v1/sources/{src.id}",
        headers=auth_headers,
        json={"notes": "Archivio vacanze 2023"},
    )
    assert res_patch.status_code == 200, res_patch.text
    assert res_patch.json()["notes"] == "Archivio vacanze 2023"

    # Analyze content deterministically
    res_analyze = client.post(
        f"/api/v1/sources/{src.id}/analyze-content?use_ai=false",
        headers=auth_headers,
    )
    assert res_analyze.status_code == 200, res_analyze.text
    data = res_analyze.json()
    assert data["engine_used"] == "heuristic"
    assert data["profile"]["total_files"] == 1
    assert data["profile"]["top_cameras"][0]["camera"] == "Apple iPhone 14 Pro"
    assert data["profile"]["top_folders"][0]["folder"] == "Vacanze/Roma_2023"
    assert data["profile"]["top_places"][0]["place"] == "Roma"
    assert "Apple iPhone 14 Pro" in data["suggested_notes"]
