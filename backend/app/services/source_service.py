import os
import platform
import fnmatch
import shutil
import hashlib
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any, Set
from sqlalchemy.orm import Session
from sqlalchemy import func, exists
from fastapi import HTTPException, status
from app.models.entities import Source, File, Thumbnail, Media, AlbumMedia, MediaTag, generate_uuid
from app.core.config import settings
from app.core.path_security import (
    escape_like,
    resolve_safe_thumbnail_path_existing,
    validate_source_root_path,
)
from app.schemas.source import SourceCreate, SourceUpdate, SourceOut

def cleanup_orphan_media_ids(db: Session, media_ids: Set[str]) -> int:
    """Deletes orphan Media records (with 0 remaining File records) along with thumbnails, albums, and tags."""
    purged_media_count = 0
    for m_id in media_ids:
        remaining = db.query(File).filter(File.media_id == m_id).count()
        if remaining == 0:
            thumbs = db.query(Thumbnail).filter(Thumbnail.media_id == m_id).all()
            for t in thumbs:
                disk_path = resolve_safe_thumbnail_path_existing(t.storage_path)
                if disk_path:
                    try:
                        os.remove(disk_path)
                    except Exception:
                        pass
                db.delete(t)
            db.query(AlbumMedia).filter(AlbumMedia.media_id == m_id).delete(synchronize_session=False)
            db.query(MediaTag).filter(MediaTag.media_id == m_id).delete(synchronize_session=False)
            db.query(Media).filter(Media.id == m_id).delete(synchronize_session=False)
            purged_media_count += 1
    return purged_media_count

def resolve_safe_source_file(root_path: str, relative_path: str) -> Optional[str]:
    if not root_path or not relative_path:
        return None
    try:
        real_root = os.path.realpath(root_path)
        real_target = os.path.realpath(os.path.join(real_root, relative_path))
        if os.path.commonpath([real_root, real_target]) != real_root:
            return None
        if os.path.isfile(real_target):
            return real_target
    except (ValueError, OSError):
        return None
    return None

def get_user_sources(db: Session, user_id: str) -> List[SourceOut]:
    sources = db.query(Source).filter(Source.user_id == user_id).all()
    results = []
    for s in sources:
        count = db.query(func.count(File.id)).filter(File.source_id == s.id).scalar() or 0
        
        # Real-time physical mount check for external drives / local folders with a root_path
        computed_status = s.status
        if s.root_path and s.source_type in ("external_drive", "local_folder", "network_share"):
            is_physically_present = os.path.exists(s.root_path)
            # If path doesn't exist on server/Mac, it is physically OFFLINE
            if not is_physically_present:
                computed_status = "offline"
                if s.status != "offline":
                    s.status = "offline"
                    db.commit()
            elif is_physically_present and s.status == "offline":
                # Automatically restore to online when plugged back in
                computed_status = "online"
                s.status = "online"
                db.commit()

        s_out = SourceOut(
            id=s.id,
            user_id=s.user_id,
            device_id=s.device_id,
            name=s.name,
            source_type=s.source_type,
            role=getattr(s, "role", "primary") or "primary",
            root_path=s.root_path,
            excluded_paths=getattr(s, "excluded_paths", None),
            persistent_identifier=s.persistent_identifier,
            status=computed_status,
            created_at=s.created_at,
            last_scanned_at=s.last_scanned_at,
            file_count=count
        )
        results.append(s_out)
    return results

def get_source_by_id(db: Session, user_id: str, source_id: str) -> Source:
    source = db.query(Source).filter(Source.id == source_id, Source.user_id == user_id).first()
    if not source:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Fonte non trovata o non accessibile"
        )
    return source

VOLUME_MARKER_FILENAME = ".pmm_volume_id"


def read_volume_marker(root_path: str) -> Optional[str]:
    """Reads the persistent volume UUID marker at {root_path}/.pmm_volume_id, rejecting symlinks."""
    if not root_path or not os.path.isdir(root_path):
        return None
    marker_path = os.path.join(root_path, VOLUME_MARKER_FILENAME)
    if os.path.islink(marker_path) or not os.path.isfile(marker_path):
        return None
    try:
        with open(marker_path, "r", encoding="utf-8") as f:
            val = f.read().strip()
        return val[:255] if val else None
    except OSError:
        return None


def ensure_volume_marker(root_path: str, preferred_id: Optional[str] = None) -> Optional[str]:
    """Returns existing volume marker or writes one if root_path is writable (no-op on read-only mounts)."""
    existing = read_volume_marker(root_path)
    if existing:
        return existing
    if not root_path or not os.path.isdir(root_path):
        return None
    marker_path = os.path.join(root_path, VOLUME_MARKER_FILENAME)
    if os.path.islink(marker_path):
        return None
    vol_id = (preferred_id or "").strip() or generate_uuid()
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(marker_path, flags, 0o600)
        try:
            os.write(fd, f"{vol_id}\n".encode("utf-8"))
        finally:
            os.close(fd)
        return vol_id
    except (FileExistsError, OSError):
        return read_volume_marker(root_path)


def create_source(db: Session, user_id: str, source_in: SourceCreate) -> Source:
    safe_root = validate_source_root_path(source_in.root_path) if source_in.root_path else None
    persistent_id = source_in.persistent_identifier
    if safe_root and os.path.isdir(safe_root):
        persistent_id = ensure_volume_marker(safe_root, preferred_id=persistent_id) or persistent_id
    source = Source(
        user_id=user_id,
        name=source_in.name,
        source_type=source_in.source_type,
        role=source_in.role or "primary",
        root_path=safe_root,
        excluded_paths=source_in.excluded_paths,
        persistent_identifier=persistent_id,
        status="online"
    )
    db.add(source)
    db.commit()
    db.refresh(source)
    return source

def update_source(db: Session, user_id: str, source_id: str, source_in: SourceUpdate) -> Source:
    source = get_source_by_id(db, user_id, source_id)
    if source_in.name is not None:
        source.name = source_in.name
    if source_in.status is not None:
        source.status = source_in.status
    if source_in.role is not None:
        source.role = source_in.role
    if source_in.root_path is not None:
        source.root_path = validate_source_root_path(source_in.root_path) if source_in.root_path.strip() else None
    if source_in.excluded_paths is not None:
        source.excluded_paths = source_in.excluded_paths
    if source_in.notes is not None:
        source.notes = source_in.notes
    
    db.commit()
    db.refresh(source)
    return source

def delete_source(db: Session, user_id: str, source_id: str) -> None:
    source = get_source_by_id(db, user_id, source_id)
    # Get all media_ids linked to files in this source
    affected_media_ids = [r[0] for r in db.query(File.media_id).filter(File.source_id == source.id).distinct().all()]

    # Delete the source (cascades to scan_jobs and files)
    db.delete(source)
    db.commit()
    from app.services.media_service import invalidate_dashboard_cache
    invalidate_dashboard_cache(user_id)

    # Clean up orphan media entities that have no remaining physical files anywhere
    if affected_media_ids:
        chunk_size = 500
        all_orphan_ids = []
        for i in range(0, len(affected_media_ids), chunk_size):
            chunk = affected_media_ids[i:i + chunk_size]
            orphans = db.query(Media.id).outerjoin(File, Media.id == File.media_id)\
                        .filter(Media.id.in_(chunk), File.id.is_(None)).all()
            all_orphan_ids.extend([o[0] for o in orphans])

        if all_orphan_ids:
            for i in range(0, len(all_orphan_ids), chunk_size):
                chunk = all_orphan_ids[i:i + chunk_size]
                # Collect thumbnail paths before deleting Media (which cascades to Thumbnail)
                thumbs = db.query(Thumbnail.storage_path).filter(Thumbnail.media_id.in_(chunk)).all()
                thumb_paths = [t[0] for t in thumbs if t[0]]

                # Explicitly delete dependent relation rows to be resilient across all SQLite configs
                db.query(Thumbnail).filter(Thumbnail.media_id.in_(chunk)).delete(synchronize_session=False)
                db.query(Media).filter(Media.id.in_(chunk)).delete(synchronize_session=False)
                db.commit()

                # Clean physical thumbnail files on disk if not referenced elsewhere
                for p in thumb_paths:
                    remaining = db.query(Thumbnail).filter(Thumbnail.storage_path == p).first()
                    if not remaining:
                        full_path = resolve_safe_thumbnail_path_existing(p)
                        if full_path:
                            try:
                                os.remove(full_path)
                            except OSError:
                                pass

def get_source_file_fingerprints(db: Session, user_id: str, source_id: str) -> dict:
    get_source_by_id(db, user_id, source_id) # ownership check
    rows = db.query(File, Thumbnail.id.label("thumb_id"))\
             .outerjoin(Thumbnail, File.media_id == Thumbnail.media_id)\
             .filter(File.source_id == source_id).all()
    fingerprints = {}
    for f, thumb_id in rows:
        fingerprints[f.relative_path] = {
            "id": f.id,
            "size_bytes": f.size_bytes,
            "filesystem_modified_at": f.filesystem_modified_at.isoformat() if f.filesystem_modified_at else None,
            "sha256": f.sha256,
            "availability_status": f.availability_status,
            "has_thumbnail": thumb_id is not None
        }
    return fingerprints

def reconcile_source_files(db: Session, user_id: str, source_id: str, seen_paths: List[str]) -> dict:
    get_source_by_id(db, user_id, source_id) # ownership check
    seen_set = set(seen_paths)
    
    files = db.query(File).filter(File.source_id == source_id).all()
    marked_missing = 0
    restored_available = 0
    total_active = 0
    moved_cleaned = 0

    active_sha256s = set()
    missing_candidates = []

    for f in files:
        if f.relative_path not in seen_set:
            if f.availability_status not in ("missing", "trashed"):
                f.availability_status = "missing"
                marked_missing += 1
            if f.availability_status == "missing":
                missing_candidates.append(f)
        else:
            total_active += 1
            active_sha256s.add(f.sha256)
            if f.availability_status in ("missing", "trashed"):
                f.availability_status = "available"
                f.trash_relative_path = None
                f.trashed_at = None
                restored_available += 1

    # Move/rename detection: if a missing file on this source has an active counterpart with identical SHA-256 on the same source, remove the dead missing reference
    for mf in missing_candidates:
        if mf.sha256 and mf.sha256 in active_sha256s:
            db.delete(mf)
            moved_cleaned += 1

    db.commit()
    return {
        "marked_missing": marked_missing,
        "restored_available": restored_available,
        "moved_cleaned": moved_cleaned,
        "total_active": total_active
    }

def quick_verify_sources(db: Session, user_id: str, source_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Fast O(N) os.path.isfile verification of indexed files on currently online sources.
    Detects externally deleted or restored files in <1s without hashing or thumbnailing.
    """
    query = db.query(Source).filter(Source.user_id == user_id)
    if source_id:
        get_source_by_id(db, user_id, source_id)
        query = query.filter(Source.id == source_id)
    sources = query.all()

    checked_sources = 0
    checked_files = 0
    newly_missing = 0
    restored_available = 0

    for s in sources:
        if not s.root_path or not os.path.isdir(s.root_path):
            if s.root_path and s.status != "offline":
                s.status = "offline"
            continue

        if s.status == "offline":
            s.status = "online"

        # Guard against swapped drives mounted at the same path using .pmm_volume_id
        disk_marker = read_volume_marker(s.root_path)
        if s.persistent_identifier and disk_marker and disk_marker != s.persistent_identifier:
            print(
                f"Warning: volume ID mismatch for source '{s.name}' at {s.root_path} "
                f"(expected {s.persistent_identifier}, found {disk_marker}); skipping verify."
            )
            continue
        if not s.persistent_identifier and disk_marker:
            s.persistent_identifier = disk_marker

        # Guard against unmounted empty mount-point stubs marking an entire disk as 'missing'
        files = db.query(File).filter(
            File.source_id == s.id,
            File.availability_status != "trashed"
        ).all()
        try:
            if len(files) >= 5 and len(os.listdir(s.root_path)) == 0:
                continue
        except OSError:
            continue

        checked_sources += 1

        for f in files:
            checked_files += 1
            exists_on_disk = bool(resolve_safe_source_file(s.root_path, f.relative_path))
            if not exists_on_disk:
                if f.availability_status == "available":
                    f.availability_status = "missing"
                    newly_missing += 1
            else:
                if f.availability_status == "missing":
                    f.availability_status = "available"
                    restored_available += 1

    db.commit()
    if newly_missing > 0 or restored_available > 0:
        from app.services.media_service import invalidate_dashboard_cache
        invalidate_dashboard_cache(user_id)

    total_missing_files = (
        db.query(func.count(File.id))
        .join(Media, File.media_id == Media.id)
        .filter(Media.user_id == user_id, File.availability_status == "missing")
        .scalar() or 0
    )

    active_media_exists = exists().where(
        File.media_id == Media.id,
        File.availability_status.notin_(("missing", "trashed"))
    )
    missing_file_exists = exists().where(
        File.media_id == Media.id,
        File.availability_status == "missing"
    )
    orphan_media_count = (
        db.query(func.count(Media.id))
        .filter(Media.user_id == user_id, ~active_media_exists, missing_file_exists)
        .scalar() or 0
    )

    return {
        "checked_sources": checked_sources,
        "checked_files": checked_files,
        "newly_missing": newly_missing,
        "restored_available": restored_available,
        "total_missing_files": total_missing_files,
        "orphan_media_count": orphan_media_count
    }

def purge_missing_records(
    db: Session,
    user_id: str,
    source_id: Optional[str] = None,
    media_ids: Optional[List[str]] = None
) -> Dict[str, Any]:
    """
    Removes File records marked as 'missing' from the catalog and cleans up any Media
    records (and their thumbnails) that are left with 0 remaining File records.
    """
    query = (
        db.query(File)
        .join(Media, File.media_id == Media.id)
        .filter(Media.user_id == user_id, File.availability_status == "missing")
    )
    if source_id:
        get_source_by_id(db, user_id, source_id)
        query = query.filter(File.source_id == source_id)
    if media_ids:
        query = query.filter(File.media_id.in_(media_ids))

    files_to_delete = query.all()
    if not files_to_delete:
        return {"purged_files_count": 0, "purged_orphan_media_count": 0}

    affected_media_ids = {f.media_id for f in files_to_delete}
    purged_files_count = len(files_to_delete)

    for f in files_to_delete:
        db.delete(f)
    db.flush()

    purged_orphan_media_count = cleanup_orphan_media_ids(db, affected_media_ids)
    db.commit()

    return {
        "purged_files_count": purged_files_count,
        "purged_orphan_media_count": purged_orphan_media_count
    }

def _sha256_file(filepath: str) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()

def compare_sources(
    db: Session,
    user_id: str,
    primary_source_id: str,
    secondary_source_id: str
) -> Dict[str, Any]:
    """
    Compares primary_source_id against secondary_source_id and returns media present
    on primary that are missing on secondary, grouped by top-level folder.
    """
    from app.services.media_service import compute_backup_gap
    gap = compute_backup_gap(db, user_id, primary_source_id, secondary_source_id, only_favorites=False)

    by_folder_map: Dict[str, Dict[str, Any]] = {}
    for item in gap["missing_items"]:
        rel = (item.get("relative_path") or "").replace("\\", "/").strip("/")
        parts = rel.split("/") if rel else []
        top_folder = parts[0] if len(parts) > 1 else "(Radice)"
        if top_folder not in by_folder_map:
            by_folder_map[top_folder] = {"folder": top_folder, "count": 0, "bytes": 0}
        by_folder_map[top_folder]["count"] += 1
        by_folder_map[top_folder]["bytes"] += (item.get("size_bytes") or 0)

    by_folder = sorted(by_folder_map.values(), key=lambda x: -x["bytes"])

    return {
        "primary_source_id": primary_source_id,
        "secondary_source_id": secondary_source_id,
        "total_primary_media": gap["total_primary_media"],
        "backed_up_media": gap["backed_up_media"],
        "missing_count": gap["missing_on_backup_count"],
        "missing_bytes": gap["missing_on_backup_bytes"],
        "coverage_pct": gap["coverage_pct"],
        "by_folder": by_folder,
        "missing_items": gap["missing_items"]
    }

def resolve_backup_dest_rel(
    media: Media,
    src_file: File,
    target_subfolder: str = "",
    path_strategy: str = "mirror_source",
    path_pattern: str = "",
) -> str:
    """Computes the destination relative path for a backup copy."""
    clean_sub = (target_subfolder or "").replace("\\", "/").strip("/")
    filename = os.path.basename(src_file.filename or src_file.relative_path)

    if path_strategy == "pattern" and (path_pattern or "").strip():
        dt = (
            media.captured_at
            or src_file.captured_at
            or src_file.filesystem_modified_at
            or src_file.filesystem_created_at
        )
        if dt is not None:
            yyyy = f"{dt.year:04d}"
            mm = f"{dt.month:02d}"
            dd = f"{dt.day:02d}"
            yyyy_mm = f"{yyyy}-{mm}"
            yyyy_slash_mm = f"{yyyy}/{mm}"
        else:
            yyyy = "Senza_Data"
            mm = "00"
            dd = "00"
            yyyy_mm = "Senza_Data"
            yyyy_slash_mm = "Senza_Data"

        make_val = "Altro"
        if src_file.metadata_json:
            try:
                import json as _json
                meta = _json.loads(src_file.metadata_json)
                raw_make = (meta.get("Make") or meta.get("make") or "").strip()
                if raw_make:
                    make_val = raw_make.replace("/", "_").replace("\\", "_")
            except Exception:
                pass

        pat = (path_pattern or "").replace("\\", "/").strip("/")
        if "{filename}" not in pat:
            pat = f"{pat}/{{filename}}" if pat else "{filename}"

        rendered = (
            pat.replace("{yyyy-mm}", yyyy_mm)
            .replace("{yyyy/mm}", yyyy_slash_mm)
            .replace("{yyyy}", yyyy)
            .replace("{mm}", mm)
            .replace("{dd}", dd)
            .replace("{make}", make_val)
            .replace("{filename}", filename)
        )
        # Sanitize any accidental path traversal segments
        parts = [p for p in rendered.split("/") if p and p not in (".", "..")]
        rel = "/".join(parts) if parts else filename
        if clean_sub and not rel.startswith(f"{clean_sub}/"):
            return f"{clean_sub}/{rel}"
        return rel

    clean_rel = src_file.relative_path.replace("\\", "/").lstrip("/")
    return f"{clean_sub}/{clean_rel}" if clean_sub else clean_rel


def backup_copy_to_source(
    db: Session,
    user_id: str,
    media_ids: List[str],
    target_source_id: str,
    target_subfolder: str = "",
    path_strategy: str = "mirror_source",
    path_pattern: str = "",
) -> Dict[str, Any]:
    """
    Copies physical files for selected media_ids from any online source onto target_source_id,
    verifies SHA-256 and size, and registers new File records so protection status updates immediately.
    """
    target_source = get_source_by_id(db, user_id, target_source_id)
    if not target_source.root_path or not os.path.isdir(target_source.root_path):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"La fonte di destinazione '{target_source.name}' è offline o non accessibile."
        )

    unique_ids = list(dict.fromkeys(media_ids or []))
    if not unique_ids:
        return {"copied_count": 0, "skipped_count": 0, "copied_bytes": 0, "copied_items": [], "errors": []}

    # Find media_ids already present on target_source_id
    existing_on_target = {
        r[0] for r in db.query(File.media_id).filter(
            File.source_id == target_source_id,
            File.media_id.in_(unique_ids),
            File.availability_status.notin_(("missing", "trashed"))
        ).all()
    }

    clean_sub = (target_subfolder or "").replace("\\", "/").strip("/")
    copied_items = []
    errors = []
    skipped_count = 0
    now_utc = datetime.now(timezone.utc)

    for m_id in unique_ids:
        if m_id in existing_on_target:
            skipped_count += 1
            continue

        media = db.query(Media).filter(Media.id == m_id, Media.user_id == user_id).first()
        if not media:
            errors.append({"media_id": m_id, "error": "Media non trovato."})
            continue

        # Find an online active source copy
        candidates = (
            db.query(File, Source)
            .join(Source, File.source_id == Source.id)
            .filter(
                File.media_id == m_id,
                Source.user_id == user_id,
                File.availability_status.notin_(("missing", "trashed"))
            ).all()
        )

        src_file_obj = None
        src_full_path = None
        for f, s in candidates:
            if s.root_path and os.path.isdir(s.root_path):
                resolved = resolve_safe_source_file(s.root_path, f.relative_path)
                if resolved:
                    src_file_obj = f
                    src_full_path = resolved
                    break

        if not src_file_obj or not src_full_path:
            errors.append({"media_id": m_id, "error": "Nessuna copia sorgente online trovata su disco."})
            continue

        dest_rel = resolve_backup_dest_rel(
            media=media,
            src_file=src_file_obj,
            target_subfolder=clean_sub,
            path_strategy=path_strategy,
            path_pattern=path_pattern,
        )

        # Resolve safe destination path inside target_source.root_path
        real_root = os.path.realpath(target_source.root_path)
        dest_full = os.path.realpath(os.path.join(real_root, dest_rel))
        if os.path.commonpath([real_root, dest_full]) != real_root or dest_full == real_root:
            errors.append({"media_id": m_id, "filename": src_file_obj.filename, "error": "Percorso di destinazione non valido."})
            continue

        # Handle collision if a different file already exists at dest_full
        if os.path.exists(dest_full):
            existing_sha = _sha256_file(dest_full)
            if existing_sha != src_file_obj.sha256:
                base, ext = os.path.splitext(dest_rel)
                dest_rel = f"{base}_{m_id[:8]}{ext}"
                dest_full = os.path.realpath(os.path.join(real_root, dest_rel))
                if os.path.commonpath([real_root, dest_full]) != real_root or dest_full == real_root:
                    errors.append({"media_id": m_id, "filename": src_file_obj.filename, "error": "Percorso di destinazione non valido."})
                    continue

        try:
            os.makedirs(os.path.dirname(dest_full), exist_ok=True)
            if not os.path.exists(dest_full):
                shutil.copy2(src_full_path, dest_full)

            copied_sha = _sha256_file(dest_full)
            copied_size = os.path.getsize(dest_full)

            if copied_sha != src_file_obj.sha256:
                try:
                    os.remove(dest_full)
                except Exception:
                    pass
                errors.append({"media_id": m_id, "filename": src_file_obj.filename, "error": "Verifica SHA-256 fallita dopo la copia."})
                continue

            new_file = File(
                id=generate_uuid(),
                media_id=media.id,
                source_id=target_source.id,
                filename=os.path.basename(dest_rel),
                relative_path=dest_rel,
                extension=src_file_obj.extension,
                mime_type=src_file_obj.mime_type,
                size_bytes=copied_size,
                filesystem_modified_at=src_file_obj.filesystem_modified_at,
                filesystem_created_at=src_file_obj.filesystem_created_at,
                captured_at=src_file_obj.captured_at,
                width=src_file_obj.width,
                height=src_file_obj.height,
                duration_seconds=src_file_obj.duration_seconds,
                metadata_json=src_file_obj.metadata_json,
                sha256=copied_sha,
                availability_status="available",
                first_indexed_at=now_utc,
                last_seen_at=now_utc
            )
            db.add(new_file)
            copied_items.append({
                "media_id": media.id,
                "filename": new_file.filename,
                "relative_path": dest_rel,
                "size_bytes": copied_size
            })
        except Exception as e:
            errors.append({"media_id": m_id, "filename": src_file_obj.filename, "error": str(e)})

    db.commit()
    return {
        "copied_count": len(copied_items),
        "skipped_count": skipped_count,
        "copied_bytes": sum(x["size_bytes"] for x in copied_items),
        "copied_items": copied_items,
        "errors": errors
    }

def is_path_excluded(rel_path: str, excluded_patterns: List[str]) -> bool:
    if not rel_path:
        return False
    rel_clean = rel_path.replace("\\", "/").strip("/").lower()
    parts = rel_clean.split("/")
    if ".pmm_trash" in parts or rel_clean == ".pmm_trash" or rel_clean.startswith(".pmm_trash/"):
        return True
    if not excluded_patterns:
        return False
    filename = os.path.basename(rel_clean)

    for pat in excluded_patterns:
        pat_clean = pat.replace("\\", "/").strip("/").lower()
        if not pat_clean:
            continue
        # 1. Match folder component anywhere in tree (e.g. 'Musica' matches 'Musica/...' or 'A/Musica/B')
        if pat_clean in parts:
            return True
        # 2. Match exact path or subpath prefix
        if rel_clean == pat_clean or rel_clean.startswith(pat_clean + "/"):
            return True
        # 3. Wildcard pattern matching (e.g. *cover*, *.iso)
        if fnmatch.fnmatch(rel_clean, pat_clean) or fnmatch.fnmatch(filename, pat_clean):
            return True
    return False

def get_source_folders(db: Session, user_id: str, source_id: str) -> List[Dict[str, Any]]:
    get_source_by_id(db, user_id, source_id)
    files = db.query(File.relative_path).filter(File.source_id == source_id).all()
    
    folder_counts: Dict[str, int] = {}
    for (rel_path,) in files:
        if not rel_path:
            continue
        parts = rel_path.replace("\\", "/").strip("/").split("/")
        if len(parts) > 1:
            top_folder = parts[0]
            folder_counts[top_folder] = folder_counts.get(top_folder, 0) + 1
            if len(parts) > 2:
                second_folder = f"{parts[0]}/{parts[1]}"
                folder_counts[second_folder] = folder_counts.get(second_folder, 0) + 1
        else:
            folder_counts["(Radice)"] = folder_counts.get("(Radice)", 0) + 1

    result = [
        {"folder": folder, "file_count": count}
        for folder, count in sorted(folder_counts.items(), key=lambda x: -x[1])
    ]
    return result

def exclude_and_purge_paths(
    db: Session,
    user_id: str,
    source_id: str,
    excluded_paths_str: str,
    purge_existing: bool = True
) -> Dict[str, Any]:
    source = get_source_by_id(db, user_id, source_id)
    
    # Clean and split patterns
    patterns = [p.strip() for p in (excluded_paths_str or "").split(",") if p.strip()]
    cleaned_excluded_str = ", ".join(patterns) if patterns else None
    source.excluded_paths = cleaned_excluded_str

    purged_files_count = 0
    purged_media_count = 0

    if purge_existing and patterns:
        all_files = db.query(File).filter(File.source_id == source_id).all()
        files_to_delete = []
        affected_media_ids = set()

        for f in all_files:
            if is_path_excluded(f.relative_path, patterns):
                files_to_delete.append(f)
                affected_media_ids.add(f.media_id)

        purged_files_count = len(files_to_delete)

        for f in files_to_delete:
            db.delete(f)
        
        db.flush()

        # Check for orphan Media records
        for m_id in affected_media_ids:
            remaining = db.query(File).filter(File.media_id == m_id).count()
            if remaining == 0:
                thumbs = db.query(Thumbnail).filter(Thumbnail.media_id == m_id).all()
                for t in thumbs:
                    disk_path = resolve_safe_thumbnail_path_existing(t.storage_path)
                    if disk_path:
                        try:
                            os.remove(disk_path)
                        except Exception:
                            pass
                    db.delete(t)
                
                db.query(Media).filter(Media.id == m_id).delete()
                purged_media_count += 1

    db.commit()
    return {
        "source_id": source_id,
        "excluded_paths": source.excluded_paths,
        "purged_files": purged_files_count,
        "purged_media": purged_media_count
    }

def browse_server_filesystem(requested_path: Optional[str] = None) -> Dict[str, Any]:
    is_mac = platform.system() == "Darwin"
    
    # 1. Discover mounted volumes / external drives
    volumes = []
    if is_mac and os.path.exists("/Volumes"):
        try:
            for item in sorted(os.listdir("/Volumes")):
                if item.startswith("."):
                    continue
                full = os.path.join("/Volumes", item)
                if os.path.isdir(full) and item != "Recovery":
                    is_system = os.path.islink(full) and os.path.realpath(full) == "/"
                    volumes.append({
                        "name": item,
                        "path": full,
                        "is_removable": not is_system,
                        "type": "internal_drive" if is_system else "external_drive"
                    })
        except Exception:
            pass
    elif os.name == "nt":
        import string
        from ctypes import windll
        try:
            bitmask = windll.kernel32.GetLogicalDrives()
            for letter in string.ascii_uppercase:
                if bitmask & 1:
                    drive_path = f"{letter}:\\"
                    volumes.append({
                        "name": f"Disco ({letter}:)",
                        "path": drive_path,
                        "is_removable": False,
                        "type": "drive"
                    })
                bitmask >>= 1
        except Exception:
            pass
    else:
        linux_bases = ["/media", "/mnt"]
        curr_user = os.environ.get("USER") or ""
        if curr_user:
            linux_bases.extend([f"/media/{curr_user}", f"/run/media/{curr_user}"])
        seen_paths = set()
        for base in linux_bases:
            if os.path.exists(base):
                try:
                    for item in sorted(os.listdir(base)):
                        full = os.path.join(base, item)
                        if full in seen_paths or item.startswith("."):
                            continue
                        if os.path.isdir(full):
                            seen_paths.add(full)
                            volumes.append({
                                "name": item,
                                "path": full,
                                "is_removable": True,
                                "type": "external_drive"
                            })
                except Exception:
                    pass

    # 2. Useful user home shortcuts
    home_dir = os.path.expanduser("~")
    user_shortcuts = []
    for folder_name, label in [
        ("Pictures", "Immagini"),
        ("Movies", "Filmati"),
        ("Documents", "Documenti"),
        ("Downloads", "Download"),
        ("Desktop", "Scrivania")
    ]:
        folder_path = os.path.join(home_dir, folder_name)
        if os.path.exists(folder_path) and os.path.isdir(folder_path):
            user_shortcuts.append({
                "name": label,
                "path": folder_path,
                "type": "user_folder"
            })

    # 3. Determine target directory (with root allowlist validation)
    if not requested_path or not os.path.exists(requested_path):
        target_path = "/Volumes" if (is_mac and os.path.exists("/Volumes")) else home_dir
    else:
        target_path = validate_source_root_path(requested_path, allow_volumes_index=is_mac) or home_dir

    # 4. List subdirectories
    subdirectories = []
    try:
        if os.path.isdir(target_path):
            for item in sorted(os.listdir(target_path), key=lambda x: x.lower()):
                if item.startswith(".") or item in ["$RECYCLE.BIN", "System Volume Information", "Recovery"]:
                    continue
                full_sub = os.path.join(target_path, item)
                try:
                    if os.path.isdir(full_sub) and not os.path.islink(full_sub):
                        subdirectories.append({
                            "name": item,
                            "path": full_sub
                        })
                except (PermissionError, OSError):
                    pass
    except (PermissionError, OSError):
        pass

    norm_target = os.path.normpath(target_path)
    calc_parent = os.path.dirname(norm_target)
    if norm_target in ("/", "/Volumes") or calc_parent == norm_target:
        parent_path = None
    else:
        parent_path = calc_parent

    return {
        "current_path": target_path,
        "parent_path": parent_path,
        "subdirectories": subdirectories,
        "volumes": volumes,
        "user_shortcuts": user_shortcuts
    }


def browse_source_folder(
    db: Session,
    user_id: str,
    source_id: str,
    path: str = "",
    compare_source_id: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "name_asc",
    offset: int = 0,
    limit: int = 300,
) -> Dict[str, Any]:
    """
    Virtual folder/file explorer over indexed catalog for any source (online or offline).
    When compare_source_id is provided, annotates direct files with exists_on_other.
    """
    source = get_source_by_id(db, user_id, source_id)
    if compare_source_id:
        get_source_by_id(db, user_id, compare_source_id)

    clean_path = (path or "").replace("\\", "/").strip("/")
    prefix = f"{clean_path}/" if clean_path else ""

    q = db.query(
        File.id,
        File.media_id,
        File.filename,
        File.relative_path,
        File.extension,
        File.size_bytes,
        File.sha256,
        File.captured_at,
        File.filesystem_modified_at,
    ).filter(
        File.source_id == source_id,
        File.availability_status.notin_(("missing", "trashed")),
    )
    if prefix:
        q = q.filter(File.relative_path.like(f"{escape_like(prefix)}%", escape="\\"))

    rows = q.all()

    folders_map: Dict[str, Dict[str, Any]] = {}
    direct_rows = []
    total_subtree_files = 0
    total_subtree_bytes = 0
    search_q = (search or "").strip().lower()

    for r in rows:
        rel = (r.relative_path or "").replace("\\", "/").lstrip("/")
        if prefix and not rel.startswith(prefix):
            continue
        rem = rel[len(prefix):] if prefix else rel
        if not rem:
            continue

        sz = int(r.size_bytes or 0)
        total_subtree_files += 1
        total_subtree_bytes += sz

        if "/" in rem:
            child_name = rem.split("/", 1)[0]
            if search_q and search_q not in child_name.lower():
                continue
            entry = folders_map.get(child_name)
            if not entry:
                entry = {
                    "name": child_name,
                    "path": f"{clean_path}/{child_name}" if clean_path else child_name,
                    "file_count": 0,
                    "total_bytes": 0,
                }
                folders_map[child_name] = entry
            entry["file_count"] += 1
            entry["total_bytes"] += sz
        else:
            if search_q and search_q not in (r.filename or "").lower():
                continue
            direct_rows.append(r)

    folders = list(folders_map.values())
    if sort_by == "size_desc":
        folders.sort(key=lambda f: (-f["total_bytes"], f["name"].lower()))
    elif sort_by == "size_asc":
        folders.sort(key=lambda f: (f["total_bytes"], f["name"].lower()))
    elif sort_by == "name_desc":
        folders.sort(key=lambda f: f["name"].lower(), reverse=True)
    else:
        folders.sort(key=lambda f: f["name"].lower())

    # Sort direct files before slicing
    if sort_by == "size_desc":
        direct_rows.sort(key=lambda r: -(r.size_bytes or 0))
    elif sort_by == "size_asc":
        direct_rows.sort(key=lambda r: (r.size_bytes or 0))
    elif sort_by == "date_desc":
        direct_rows.sort(key=lambda r: (r.captured_at or r.filesystem_modified_at or datetime.min), reverse=True)
    elif sort_by == "date_asc":
        direct_rows.sort(key=lambda r: (r.captured_at or r.filesystem_modified_at or datetime.max))
    elif sort_by == "name_desc":
        direct_rows.sort(key=lambda r: (r.filename or "").lower(), reverse=True)
    else:
        direct_rows.sort(key=lambda r: (r.filename or "").lower())

    total_direct_files = len(direct_rows)
    sliced_rows = direct_rows[max(0, offset) : max(0, offset) + max(1, limit)]

    # Hydrate media_type, thumbnail presence, and compare_source_id match for sliced files only
    media_ids = list({r.media_id for r in sliced_rows if r.media_id})
    media_type_map: Dict[str, str] = {}
    thumb_set = set()
    for i in range(0, len(media_ids), 900):
        chunk = media_ids[i : i + 900]
        for m_id, m_type in db.query(Media.id, Media.media_type).filter(Media.id.in_(chunk)).all():
            media_type_map[m_id] = m_type
        for (t_mid,) in db.query(Thumbnail.media_id).filter(Thumbnail.media_id.in_(chunk)).all():
            thumb_set.add(t_mid)

    other_shas = set()
    if compare_source_id and compare_source_id != source_id and sliced_rows:
        shas = list({r.sha256 for r in sliced_rows if r.sha256})
        for i in range(0, len(shas), 900):
            chunk = shas[i : i + 900]
            for (s_hash,) in db.query(File.sha256).filter(
                File.source_id == compare_source_id,
                File.availability_status.notin_(("missing", "trashed")),
                File.sha256.in_(chunk),
            ).all():
                other_shas.add(s_hash)

    files = []
    for r in sliced_rows:
        dt = r.captured_at or r.filesystem_modified_at
        files.append({
            "file_id": r.id,
            "media_id": r.media_id,
            "filename": r.filename,
            "relative_path": r.relative_path,
            "extension": r.extension,
            "media_type": media_type_map.get(r.media_id, "image"),
            "size_bytes": int(r.size_bytes or 0),
            "captured_at": dt.isoformat() if dt else None,
            "sha256": r.sha256,
            "has_thumbnail": r.media_id in thumb_set,
            "exists_on_other": (r.sha256 in other_shas) if (compare_source_id and compare_source_id != source_id) else None,
        })

    breadcrumbs = [{"name": "Radice", "path": ""}]
    if clean_path:
        acc = []
        for seg in clean_path.split("/"):
            acc.append(seg)
            breadcrumbs.append({"name": seg, "path": "/".join(acc)})

    return {
        "source": {
            "id": source.id,
            "name": source.name,
            "status": source.status,
            "root_path": source.root_path,
        },
        "current_path": clean_path,
        "breadcrumbs": breadcrumbs,
        "folders": folders,
        "files": files,
        "total_direct_files": total_direct_files,
        "total_subtree_files": total_subtree_files,
        "total_subtree_bytes": total_subtree_bytes,
    }


def analyze_source_content(
    db: Session,
    user_id: str,
    source_id: str,
    use_ai: bool = True,
) -> Dict[str, Any]:
    """
    Profiles the indexed content of a disk deterministically (folders, camera models,
    date ranges, places, media types) and optionally enriches the summary using AI.
    Works for both online and offline sources.
    """
    import json as _json
    from collections import Counter

    source = get_source_by_id(db, user_id, source_id)

    rows = (
        db.query(
            File.relative_path,
            File.extension,
            File.size_bytes,
            File.metadata_json,
            File.captured_at,
            Media.media_type,
            Media.captured_at.label("media_captured_at"),
            Media.place_name,
        )
        .join(Media, File.media_id == Media.id)
        .filter(
            File.source_id == source_id,
            File.availability_status.notin_(("missing", "trashed")),
        )
        .all()
    )

    total_files = len(rows)
    total_bytes = 0
    photo_count = 0
    video_count = 0
    raw_count = 0
    raw_exts = {"dng", "cr2", "cr3", "nef", "arw", "raf", "orf", "rw2", "raw", "pef"}

    year_counts: Counter = Counter()
    folder_counts: Counter = Counter()
    folder_bytes: Counter = Counter()
    camera_counts: Counter = Counter()
    place_counts: Counter = Counter()

    for r in rows:
        sz = int(r.size_bytes or 0)
        total_bytes += sz
        ext = (r.extension or "").lower().lstrip(".")
        if (r.media_type or "") == "video":
            video_count += 1
        else:
            photo_count += 1
        if ext in raw_exts:
            raw_count += 1

        dt = r.media_captured_at or r.captured_at
        if dt is not None:
            year_counts[dt.year] += 1

        rel = (r.relative_path or "").replace("\\", "/").strip("/")
        parts = rel.split("/")
        if len(parts) > 1:
            # Group at depth 1 or 2 for meaningful folder structure
            folder_key = "/".join(parts[:2]) if len(parts) > 2 else parts[0]
            folder_counts[folder_key] += 1
            folder_bytes[folder_key] += sz
        else:
            folder_counts["(Radice)"] += 1
            folder_bytes["(Radice)"] += sz

        if r.metadata_json:
            try:
                meta = _json.loads(r.metadata_json)
                make = (meta.get("Make") or meta.get("make") or "").strip()
                model = (meta.get("Model") or meta.get("model") or "").strip()
                if model:
                    label = model if (make and make.lower() in model.lower()) else (f"{make} {model}".strip() if make else model)
                    camera_counts[label] += 1
                elif make:
                    camera_counts[make] += 1
            except Exception:
                pass

        if r.place_name:
            place_counts[r.place_name.strip()] += 1

    years_sorted = sorted(year_counts.keys())
    date_span = (
        f"{years_sorted[0]}–{years_sorted[-1]}" if len(years_sorted) >= 2
        else (str(years_sorted[0]) if years_sorted else "N/D")
    )
    top_years = [{"year": y, "count": c} for y, c in year_counts.most_common(5)]
    top_folders = [
        {"folder": f, "count": c, "bytes": int(folder_bytes[f])}
        for f, c in folder_counts.most_common(10)
    ]
    top_cameras = [{"camera": cam, "count": c} for cam, c in camera_counts.most_common(8)]
    top_places = [{"place": pl, "count": c} for pl, c in place_counts.most_common(8)]

    def _fmt_gb(b: int) -> str:
        if b >= 1024 ** 3:
            return f"{b / (1024 ** 3):.1f} GB"
        if b >= 1024 ** 2:
            return f"{b / (1024 ** 2):.1f} MB"
        return f"{b} B"

    parts_desc = [
        f"• Contenuto: {total_files:,} file ({_fmt_gb(total_bytes)} · {photo_count:,} foto, {video_count:,} video"
        + (f", {raw_count:,} RAW" if raw_count else "")
        + ")"
    ]
    if date_span != "N/D":
        yr_top_str = ", ".join(str(y["year"]) for y in top_years[:3])
        parts_desc.append(f"• Periodo: {date_span} (picchi: {yr_top_str})")
    if top_cameras:
        cam_str = ", ".join(f"{c['camera']} ({c['count']:,})" for c in top_cameras[:3])
        parts_desc.append(f"• Dispositivi: {cam_str}")
    if top_folders:
        fld_str = ", ".join(f"{f['folder']} ({f['count']:,})" for f in top_folders[:4])
        parts_desc.append(f"• Cartelle: {fld_str}")
    if top_places:
        pl_str = ", ".join(p["place"] for p in top_places[:4])
        parts_desc.append(f"• Luoghi: {pl_str}")

    deterministic_summary = "\n".join(parts_desc)

    suggested_notes = deterministic_summary
    engine_used = "heuristic"
    ai_error = None

    if use_ai and total_files > 0:
        try:
            from app.services.ai_provider import run_ai_json, AIProviderError
            compact_profile = {
                "source_name": source.name,
                "total_files": total_files,
                "total_size": _fmt_gb(total_bytes),
                "photo_count": photo_count,
                "video_count": video_count,
                "raw_count": raw_count,
                "date_span": date_span,
                "top_years": top_years,
                "top_cameras": top_cameras[:6],
                "top_folders": top_folders[:8],
                "top_places": top_places[:6],
            }
            schema = {
                "type": "object",
                "properties": {
                    "summary": {"type": "string"},
                },
                "required": ["summary"],
            }
            ai_res = run_ai_json(
                db=db,
                user_id=user_id,
                feature="disk_analyzer",
                system_prompt=(
                    "Sei un analista tecnico di archivi media. "
                    "Dato il profilo di un disco, restituisci SOLO una scheda sintetica in italiano a bullet point (massimo 5 righe, usa '• '), "
                    "senza frasi narrative o introduzioni. Formato richiesto:\n"
                    "• Tipo: <ruolo/natura archivio in 3-6 parole>\n"
                    "• Periodo: <anni principali>\n"
                    "• Dispositivi: <top camere/telefoni>\n"
                    "• Cartelle/Eventi: <temi o cartelle principali>\n"
                    "• Luoghi: <città/paesi principali, solo se presenti>"
                ),
                user_prompt=_json.dumps(compact_profile, ensure_ascii=False),
                schema=schema,
                cache_input=_json.dumps({"v": "bullet_v2", "profile": compact_profile}, sort_keys=True),
            )
            if ai_res and isinstance(ai_res.data, dict) and ai_res.data.get("summary"):
                suggested_notes = ai_res.data["summary"].strip()
                engine_used = f"ai:{ai_res.provider}"
        except Exception as e:
            ai_error = str(e)

    return {
        "source_id": source.id,
        "source_name": source.name,
        "engine_used": engine_used,
        "ai_error": ai_error,
        "suggested_notes": suggested_notes,
        "deterministic_summary": deterministic_summary,
        "profile": {
            "total_files": total_files,
            "total_bytes": total_bytes,
            "photo_count": photo_count,
            "video_count": video_count,
            "raw_count": raw_count,
            "date_span": date_span,
            "top_years": top_years,
            "top_folders": top_folders,
            "top_cameras": top_cameras,
            "top_places": top_places,
        },
    }
