import os
import io
import sqlite3
import tempfile
from datetime import datetime
from PIL import Image, ImageOps
from pydantic import BaseModel, field_validator
from fastapi import APIRouter, Depends, File as FastAPIFile, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.core.database import get_db, engine
from app.core.config import settings
from app.core.path_security import is_admin_or_owner, require_loopback_client, resolve_safe_thumbnail_path_existing
from app.api.deps import get_current_user
from app.models.entities import User, Media, Thumbnail
from app.services.geo_service import backfill_all_media_places
from app.services.scan_service import recover_stale_scans

router = APIRouter(prefix="/settings", tags=["Impostazioni Sistema"])

class StorageSettingsUpdate(BaseModel):
    thumbnail_profile: str

    @field_validator("thumbnail_profile")
    @classmethod
    def validate_profile(cls, v: str) -> str:
        v_clean = v.lower()
        if v_clean not in settings.THUMBNAIL_PROFILES:
            raise ValueError(f"Profilo non valido. Scegli tra: {', '.join(settings.THUMBNAIL_PROFILES.keys())}")
        return v_clean

@router.get("/storage")
def get_storage_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    profile = getattr(current_user, "thumbnail_profile", "balanced") or "balanced"

    stats = (
        db.query(
            func.count(Thumbnail.id),
            func.coalesce(func.sum(Thumbnail.size_bytes), 0)
        )
        .join(Media, Thumbnail.media_id == Media.id)
        .filter(Media.user_id == current_user.id)
        .first()
    )

    count = stats[0] if stats else 0
    total_bytes = stats[1] if stats else 0
    avg_kb = round(total_bytes / count / 1024, 1) if count > 0 else 0.0

    return {
        "thumbnail_profile": profile,
        "thumbnails_count": count,
        "total_bytes": total_bytes,
        "avg_kb": avg_kb,
        "available_profiles": settings.THUMBNAIL_PROFILES
    }

@router.put("/storage")
def update_storage_settings(
    payload: StorageSettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    current_user.thumbnail_profile = payload.thumbnail_profile
    db.commit()
    db.refresh(current_user)
    return {
        "message": "Profilo miniature aggiornato con successo",
        "thumbnail_profile": current_user.thumbnail_profile
    }

@router.post("/storage/compact")
def compact_user_thumbnails(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    profile_name = getattr(current_user, "thumbnail_profile", "balanced") or "balanced"
    prof = settings.THUMBNAIL_PROFILES.get(profile_name, settings.THUMBNAIL_PROFILES["balanced"])
    max_edge = prof["max_edge"]
    quality = prof["quality"]

    thumbs = (
        db.query(Thumbnail)
        .join(Media, Thumbnail.media_id == Media.id)
        .filter(Media.user_id == current_user.id)
        .all()
    )

    compacted_count = 0
    before_bytes = 0
    after_bytes = 0

    for thumb in thumbs:
        full_path = resolve_safe_thumbnail_path_existing(thumb.storage_path)
        if not full_path:
            continue

        try:
            curr_size = os.path.getsize(full_path)
            before_bytes += curr_size

            with Image.open(full_path) as img:
                img = ImageOps.exif_transpose(img)
                if img.mode != "RGB":
                    img = img.convert("RGB")
                img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                w, h = img.size

                buf = io.BytesIO()
                img.save(buf, format="WEBP", quality=quality, method=4)
                new_bytes = buf.getvalue()

            with open(full_path, "wb") as f:
                f.write(new_bytes)

            new_size = len(new_bytes)
            after_bytes += new_size

            thumb.width = w
            thumb.height = h
            thumb.size_bytes = new_size
            thumb.format = "webp"
            compacted_count += 1
        except Exception as e:
            print(f"Error compacting thumbnail {thumb.id}: {e}")

    db.commit()
    saved_bytes = max(0, before_bytes - after_bytes)

    return {
        "compacted_count": compacted_count,
        "before_bytes": before_bytes,
        "after_bytes": after_bytes,
        "saved_bytes": saved_bytes,
        "profile_applied": profile_name
    }

@router.get("/backup/db")
def backup_database(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    client_host = request.client.host if request.client else None
    require_loopback_client(client_host, "il backup completo del database")
    if not is_admin_or_owner(db, current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo il proprietario/amministratore del server può esportare il database completo."
        )
    if not settings.DATABASE_URL.startswith("sqlite:///"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Il backup consistente WAL è supportato solo per database SQLite locale"
        )

    db_path = settings.DATABASE_URL.replace("sqlite:///", "")
    fd, tmp_path = tempfile.mkstemp(prefix="pmm_backup_", suffix=".db")
    os.close(fd)

    try:
        if db_path != ":memory:" and os.path.isfile(db_path):
            src_conn = sqlite3.connect(db_path)
            dst_conn = sqlite3.connect(tmp_path)
            try:
                src_conn.backup(dst_conn)
            finally:
                src_conn.close()
                dst_conn.close()
        else:
            raw_conn = engine.raw_connection()
            dst_conn = sqlite3.connect(tmp_path)
            try:
                driver_conn = getattr(raw_conn, "driver_connection", raw_conn)
                if hasattr(driver_conn, "backup"):
                    driver_conn.backup(dst_conn)
                elif hasattr(raw_conn, "connection") and hasattr(raw_conn.connection, "backup"):
                    raw_conn.connection.backup(dst_conn)
                else:
                    raise RuntimeError("Connessione SQLite nativa non disponibile per il backup in memoria")
            finally:
                dst_conn.close()
                raw_conn.close()
    except Exception as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Errore durante la creazione del backup consistente del database: {e}"
        )

    date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    return FileResponse(
        path=tmp_path,
        filename=f"pmm_backup_{date_str}.db",
        media_type="application/x-sqlite3",
        background=BackgroundTask(os.remove, tmp_path)
    )

@router.post("/backup/db/restore")
def restore_database(
    request: Request,
    file: UploadFile = FastAPIFile(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    client_host = request.client.host if request.client else None
    require_loopback_client(client_host, "il ripristino del database")
    if not is_admin_or_owner(db, current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo il proprietario/amministratore del server può ripristinare il database.",
        )
    if not settings.DATABASE_URL.startswith("sqlite:///"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Il ripristino SQLite è supportato solo per database locale.",
        )

    db_path = settings.DATABASE_URL.replace("sqlite:///", "")
    if db_path == ":memory:":
        raise HTTPException(status_code=400, detail="Ripristino non disponibile su DB in memoria.")

    fd, tmp_path = tempfile.mkstemp(prefix="pmm_restore_", suffix=".db")
    os.close(fd)
    try:
        header = file.file.read(16)
        if header != b"SQLite format 3\x00":
            raise HTTPException(status_code=400, detail="Il file caricato non è un database SQLite valido.")
        with open(tmp_path, "wb") as out:
            out.write(header)
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)

        # Validate SQLite integrity and required schema tables before touching the live DB
        check_conn = sqlite3.connect(f"file:{tmp_path}?mode=ro", uri=True)
        try:
            integrity = check_conn.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise HTTPException(status_code=400, detail="Controllo integrità SQLite fallito sul backup.")
            tables = {r[0] for r in check_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            required = {"users", "sources", "media", "files"}
            if not required.issubset(tables):
                raise HTTPException(status_code=400, detail="Schema backup incompleto (tabelle core mancanti).")
        finally:
            check_conn.close()

        # Create safety backup of current live DB before overwriting
        backup_path = None
        if os.path.isfile(db_path):
            backup_path = f"{db_path}.pre_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}.bak"
            cur_conn = sqlite3.connect(db_path)
            bak_conn = sqlite3.connect(backup_path)
            try:
                cur_conn.backup(bak_conn)
            finally:
                bak_conn.close()
                cur_conn.close()

        # WAL-safe restore into active DB file
        src_conn = sqlite3.connect(tmp_path)
        dst_conn = sqlite3.connect(db_path)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        from app.services.media_service import invalidate_dashboard_cache
        invalidate_dashboard_cache()
        return {
            "status": "restored",
            "safety_backup": os.path.basename(backup_path) if backup_path else None,
            "message": "Database ripristinato con successo. Riavvia l'applicazione per ricaricare eventuali cache.",
        }
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@router.post("/maintenance/geotag-backfill")
def maintenance_geotag_backfill(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    updated_count = backfill_all_media_places(db, user_id=current_user.id)
    return {"updated_count": updated_count}

@router.post("/maintenance/cleanup-stale-scans")
def maintenance_cleanup_stale_scans(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    recovered_count = recover_stale_scans(db, user_id=current_user.id)
    return {"recovered_count": recovered_count}


@router.post("/storage/compact/async")
def compact_user_thumbnails_async(
    current_user: User = Depends(get_current_user),
):
    from app.core.database import SessionLocal
    from app.services.job_service import start_background_job

    user_id = current_user.id
    profile_name = getattr(current_user, "thumbnail_profile", "balanced") or "balanced"
    prof = settings.THUMBNAIL_PROFILES.get(profile_name, settings.THUMBNAIL_PROFILES["balanced"])
    max_edge = prof["max_edge"]
    quality = prof["quality"]

    def _compact_worker(ctx):
        db = SessionLocal()
        try:
            thumbs = (
                db.query(Thumbnail)
                .join(Media, Thumbnail.media_id == Media.id)
                .filter(Media.user_id == user_id)
                .all()
            )
            total = len(thumbs)
            ctx.update(0, total, f"Avvio ricompattazione di {total} miniature...")
            compacted = 0
            before_bytes = 0
            after_bytes = 0
            for idx, thumb in enumerate(thumbs, 1):
                if ctx.is_cancelled():
                    break
                full_path = resolve_safe_thumbnail_path_existing(thumb.storage_path)
                if full_path:
                    try:
                        before_bytes += os.path.getsize(full_path)
                        with Image.open(full_path) as img:
                            img = ImageOps.exif_transpose(img)
                            if img.mode != "RGB":
                                img = img.convert("RGB")
                            img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                            w, h = img.size
                            buf = io.BytesIO()
                            img.save(buf, format="WEBP", quality=quality, method=4)
                            new_bytes = buf.getvalue()
                        with open(full_path, "wb") as f:
                            f.write(new_bytes)
                        after_bytes += len(new_bytes)
                        thumb.width = w
                        thumb.height = h
                        thumb.size_bytes = len(new_bytes)
                        thumb.format = "webp"
                        compacted += 1
                    except Exception:
                        pass
                if idx % 50 == 0 or idx == total:
                    db.commit()
                    ctx.update(idx, total, f"Ricompattate {compacted}/{total} miniature...")
            db.commit()
            return {
                "compacted_count": compacted,
                "before_bytes": before_bytes,
                "after_bytes": after_bytes,
                "saved_bytes": max(0, before_bytes - after_bytes),
                "profile_applied": profile_name,
            }
        finally:
            db.close()

    return start_background_job(user_id, "compact_thumbnails", "Ricompattazione miniature", _compact_worker)


@router.post("/maintenance/geotag-backfill/async")
def maintenance_geotag_backfill_async(
    current_user: User = Depends(get_current_user),
):
    from app.core.database import SessionLocal
    from app.services.job_service import start_background_job

    user_id = current_user.id

    def _geotag_worker(ctx):
        db = SessionLocal()
        try:
            ctx.update(0, 1, "Risoluzione offline località GPS in corso...")
            updated = backfill_all_media_places(db, user_id=user_id)
            ctx.update(1, 1, f"Aggiornati {updated} media con località GPS.")
            return {"updated_count": updated}
        finally:
            db.close()

    return start_background_job(user_id, "geotag_backfill", "Backfill località GPS", _geotag_worker)
