import os
import mimetypes
import threading
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from typing import Dict, List, Optional, Set, Tuple
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from app.core.database import SessionLocal
from app.models.entities import Media, ScanJob, Thumbnail
from app.schemas.scan import ScanBatchItem, ScanBatchRequest
from app.services.source_service import (
    get_source_by_id,
    get_source_file_fingerprints,
    reconcile_source_files,
    is_path_excluded
)
from app.services.scan_service import start_scan_job, complete_scan_job, get_scan_job
from app.services.ingestion_service import link_live_photos_for_user, process_scan_batch
from app.services.media_preview_service import (
    IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, IGNORED_EXTENSIONS, IGNORED_DIR_NAMES,
    generate_image_preview_bytes, generate_video_thumbnail_bytes
)

_ACTIVE_SCANS: Dict[str, threading.Event] = {}
_LOCK = threading.Lock()


def compute_file_sha256(filepath: str, cancel_event: threading.Event, chunk_size: int = 2097152) -> Optional[str]:
    import hashlib
    h = hashlib.sha256()
    try:
        with open(filepath, "rb") as f:
            while chunk := f.read(chunk_size):
                if cancel_event.is_set():
                    return None
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def start_server_scan(
    db: Session,
    user_id: str,
    source_id: str,
    backfill_thumbnails_only: bool = False,
    target_subfolder: Optional[str] = None,
    session_factory=None,
    run_sync: bool = False
) -> ScanJob:
    source = get_source_by_id(db, user_id, source_id)
    if not source.root_path or not os.path.isdir(source.root_path):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Percorso fonte non accessibile sul server o disco offline"
        )

    clean_sub = (target_subfolder or "").replace("\\", "/").strip("/")
    if clean_sub:
        real_root = os.path.realpath(source.root_path)
        walk_root = os.path.realpath(os.path.join(real_root, clean_sub))
        if os.path.commonpath([real_root, walk_root]) != real_root or not os.path.isdir(walk_root):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Sottocartella non trovata o non valida: '{clean_sub}'"
            )

    # Check for active running scan
    existing_running = db.query(ScanJob).filter(
        ScanJob.source_id == source_id,
        ScanJob.status == "running"
    ).first()
    if existing_running:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Una scansione è già in corso per questa fonte"
        )

    job = start_scan_job(db, user_id, source_id, 0)
    cancel_event = threading.Event()
    with _LOCK:
        _ACTIVE_SCANS[job.id] = cancel_event

    if run_sync:
        _run_server_scan_worker(
            job.id, user_id, source_id, source.root_path,
            backfill_thumbnails_only, cancel_event,
            target_subfolder=clean_sub or None,
            session_factory=session_factory or (lambda: db),
        )
    else:
        t = threading.Thread(
            target=_run_server_scan_worker,
            args=(job.id, user_id, source_id, source.root_path, backfill_thumbnails_only, cancel_event),
            kwargs={"target_subfolder": clean_sub or None, "session_factory": session_factory},
            daemon=True,
        )
        t.start()
    return job


def cancel_server_scan(db: Session, user_id: str, scan_id: str) -> ScanJob:
    job = get_scan_job(db, user_id, scan_id)
    with _LOCK:
        event = _ACTIVE_SCANS.get(scan_id)
        if event:
            event.set()
        elif job.status == "running":
            job.status = "failed"
            job.error_message = "Scansione annullata"
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
    db.refresh(job)
    return job


def _prepare_scan_item(
    full_path: str,
    rel_path: str,
    size_bytes: int,
    mtime: datetime,
    fp: Optional[dict],
    known_thumb_hashes: Set[str],
    thumb_lock: threading.Lock,
    cancel_event: threading.Event,
) -> Tuple[Optional[ScanBatchItem], Optional[bytes], bool]:
    """
    Runs in worker thread: computes SHA-256 (if needed) and generates thumbnail bytes
    only if no thumbnail already exists for this SHA-256.
    Returns (ScanBatchItem | None, raw_thumb_bytes | None, failed: bool).
    """
    if cancel_event.is_set():
        return None, None, False

    fname = os.path.basename(full_path)
    ext = os.path.splitext(fname)[1].lower().lstrip(".")
    mime_type = mimetypes.guess_type(full_path)[0] or (
        "video/mp4" if ext in VIDEO_EXTENSIONS else "image/jpeg"
    )

    if fp and fp.get("size_bytes") == size_bytes and fp.get("sha256"):
        sha256 = fp["sha256"]
    else:
        sha256 = compute_file_sha256(full_path, cancel_event)
        if not sha256:
            return None, None, not cancel_event.is_set()

    with thumb_lock:
        has_existing_thumb = sha256 in known_thumb_hashes

    thumb_bytes: Optional[bytes] = None
    meta_json = None
    w, h = None, None
    duration = None
    captured_at = None

    if not has_existing_thumb:
        if ext in IMAGE_EXTENSIONS:
            thumb_bytes, w, h, meta_json, captured_at = generate_image_preview_bytes(
                full_path, max_edge=512, quality=75, fmt="WEBP"
            )
        elif ext in VIDEO_EXTENSIONS:
            thumb_bytes, w, h, duration = generate_video_thumbnail_bytes(
                full_path, max_edge=384, quality=70
            )

    item = ScanBatchItem(
        filename=fname,
        relative_path=rel_path,
        extension=ext,
        mime_type=mime_type,
        size_bytes=size_bytes,
        sha256=sha256,
        filesystem_modified_at=mtime,
        captured_at=captured_at,
        width=w,
        height=h,
        duration_seconds=duration,
        metadata_json=meta_json,
        thumbnail_base64=None,
    )
    return item, thumb_bytes, False


def _run_server_scan_worker(
    scan_id: str,
    user_id: str,
    source_id: str,
    root_path: str,
    backfill_thumbnails_only: bool,
    cancel_event: threading.Event,
    target_subfolder: Optional[str] = None,
    session_factory=None
):
    close_db = False
    if session_factory:
        db: Session = session_factory()
    else:
        db: Session = SessionLocal()
        close_db = True
    try:
        job = db.query(ScanJob).filter(ScanJob.id == scan_id).first()
        if not job:
            return

        source = get_source_by_id(db, user_id, source_id)
        fingerprints = get_source_file_fingerprints(db, user_id, source_id)

        known_thumb_hashes: Set[str] = {
            r[0]
            for r in db.query(Media.canonical_sha256)
            .join(Thumbnail, Thumbnail.media_id == Media.id)
            .filter(Media.user_id == user_id)
            .all()
        }
        thumb_lock = threading.Lock()

        excluded_patterns = [
            p.strip() for p in (source.excluded_paths or "").split(",") if p.strip()
        ]

        walk_root = (
            os.path.join(root_path, target_subfolder)
            if target_subfolder
            else root_path
        )

        # 1. Discover files
        discovered: List[str] = []
        for dirpath, dirnames, filenames in os.walk(walk_root):
            if cancel_event.is_set():
                break

            rel_dir = os.path.relpath(dirpath, root_path).replace("\\", "/")
            if rel_dir == ".":
                rel_dir = ""

            dirnames[:] = [
                d for d in dirnames
                if not d.startswith(".")
                and d.lower() not in IGNORED_DIR_NAMES
                and not is_path_excluded(f"{rel_dir}/{d}" if rel_dir else d, excluded_patterns)
            ]

            for fname in filenames:
                if fname.startswith("."):
                    continue
                full_candidate = os.path.join(dirpath, fname)
                if os.path.islink(full_candidate):
                    continue
                ext = os.path.splitext(fname)[1].lower().lstrip(".")
                if ext in IGNORED_EXTENSIONS:
                    continue
                if ext in IMAGE_EXTENSIONS or ext in VIDEO_EXTENSIONS:
                    rel_file = f"{rel_dir}/{fname}" if rel_dir else fname
                    if is_path_excluded(rel_file, excluded_patterns):
                        continue
                    discovered.append(full_candidate)

        if cancel_event.is_set():
            complete_scan_job(db, user_id, scan_id, 0, 0, "Scansione annullata dall'utente")
            return

        job.total_files_discovered = len(discovered)
        db.commit()

        # 2. Fast pre-filter for already-indexed unchanged files, then parallel prepare
        seen_paths: List[str] = []
        to_process: List[Tuple[str, str, int, datetime, Optional[dict]]] = []
        processed_total = 0
        failed_total = 0

        for full_path in discovered:
            if cancel_event.is_set():
                break
            try:
                if os.path.islink(full_path):
                    continue
                from app.core.path_security import normalize_rel_path
                rel_path = normalize_rel_path(os.path.relpath(full_path, root_path))
                seen_paths.append(rel_path)
                stat = os.lstat(full_path)
                size_bytes = stat.st_size
                mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
                fp = fingerprints.get(rel_path)

                if not backfill_thumbnails_only and fp and fp.get("size_bytes") == size_bytes and fp.get("has_thumbnail"):
                    processed_total += 1
                    continue
                if backfill_thumbnails_only and fp and fp.get("has_thumbnail"):
                    processed_total += 1
                    continue

                to_process.append((full_path, rel_path, size_bytes, mtime, fp))
            except Exception as e:
                failed_total += 1
                print(f"Error stat local file {full_path}: {e}")

        BATCH_SIZE = 50
        batch_items: List[ScanBatchItem] = []
        raw_thumbs: Dict[str, bytes] = {}
        max_workers = min(4, max(1, (os.cpu_count() or 2)))

        if to_process and not cancel_event.is_set():
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                # Sliding window avoids head-of-line blocking when a single huge video takes longer
                max_in_flight = max_workers * 8
                item_iter = iter(to_process)
                in_flight = set()

                for _ in range(max_in_flight):
                    nxt = next(item_iter, None)
                    if nxt is None or cancel_event.is_set():
                        break
                    full_path, rel_path, size_bytes, mtime, fp = nxt
                    in_flight.add(
                        executor.submit(
                            _prepare_scan_item,
                            full_path,
                            rel_path,
                            size_bytes,
                            mtime,
                            fp,
                            known_thumb_hashes,
                            thumb_lock,
                            cancel_event,
                        )
                    )

                while in_flight and not cancel_event.is_set():
                    done, in_flight = wait(in_flight, return_when=FIRST_COMPLETED)
                    for fut in done:
                        if cancel_event.is_set():
                            break
                        try:
                            item, t_bytes, failed = fut.result()
                            if failed:
                                failed_total += 1
                            elif item is not None:
                                batch_items.append(item)
                                if t_bytes is not None:
                                    raw_thumbs[item.relative_path] = t_bytes

                                if len(batch_items) >= BATCH_SIZE:
                                    req = ScanBatchRequest(items=batch_items, checkpoint_path=item.relative_path)
                                    res = process_scan_batch(
                                        db, user_id, scan_id, req,
                                        run_live_photo_link=False,
                                        raw_thumbnails=raw_thumbs,
                                    )
                                    processed_total += res.processed
                                    failed_total += res.failed
                                    with thumb_lock:
                                        for bi in batch_items:
                                            if bi.relative_path in raw_thumbs:
                                                known_thumb_hashes.add(bi.sha256)
                                    batch_items = []
                                    raw_thumbs = {}
                        except Exception as e:
                            try:
                                db.rollback()
                            except Exception:
                                pass
                            failed_total += 1
                            batch_items = []
                            raw_thumbs = {}
                            print(f"Error processing prepared scan item: {e}")

                        nxt = next(item_iter, None)
                        if nxt is not None and not cancel_event.is_set():
                            fp_full, fp_rel, fp_size, fp_mtime, fp_old = nxt
                            in_flight.add(
                                executor.submit(
                                    _prepare_scan_item,
                                    fp_full,
                                    fp_rel,
                                    fp_size,
                                    fp_mtime,
                                    fp_old,
                                    known_thumb_hashes,
                                    thumb_lock,
                                    cancel_event,
                                )
                            )

        # Final batch
        if batch_items and not cancel_event.is_set():
            try:
                last_cp = batch_items[-1].relative_path
                req = ScanBatchRequest(items=batch_items, checkpoint_path=last_cp)
                res = process_scan_batch(
                    db, user_id, scan_id, req,
                    run_live_photo_link=False,
                    raw_thumbnails=raw_thumbs,
                )
                processed_total += res.processed
                failed_total += res.failed
            except Exception as e:
                try:
                    db.rollback()
                except Exception:
                    pass
                failed_total += len(batch_items)
                print(f"Error in final scan batch: {e}")
            batch_items = []
            raw_thumbs = {}

        if cancel_event.is_set():
            complete_scan_job(db, user_id, scan_id, processed_total, failed_total, "Scansione annullata dall'utente")
            return

        # Link Live Photos once at the end of the scan instead of per-batch
        try:
            link_live_photos_for_user(db, user_id, source_id=source_id)
        except Exception as e:
            print(f"Live photo linking warning at scan end: {e}")

        # Only reconcile missing files when scanning the full source root
        if not backfill_thumbnails_only and not target_subfolder:
            try:
                reconcile_source_files(db, user_id, source_id, seen_paths)
            except Exception as e:
                print(f"Reconciliation error on server scan: {e}")

        complete_scan_job(db, user_id, scan_id, processed_total, failed_total)

    except Exception as e:
        print(f"Server scan worker error: {e}")
        try:
            complete_scan_job(db, user_id, scan_id, 0, 0, str(e))
        except Exception:
            pass
    finally:
        with _LOCK:
            _ACTIVE_SCANS.pop(scan_id, None)
        if close_db:
            db.close()
