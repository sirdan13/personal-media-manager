import os
import platform
import subprocess
import threading
import hashlib
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, HTTPException, Request, status, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.schemas.media import MediaOut, MediaDetailOut, TimelineBucketOut, MapMediaOut
from app.services.media_service import (
    list_user_media,
    get_media_detail,
    get_dashboard_stats,
    invalidate_dashboard_cache,
    get_timeline_buckets,
    get_map_media,
    toggle_media_favorite,
    batch_set_favorite,
    get_media_filter_options
)
from app.api.deps import get_current_user, get_current_user_from_header_or_query
from app.models.entities import User, Thumbnail, Media, File, Source
from app.core.config import settings
from app.services.source_service import resolve_safe_source_file

router = APIRouter(prefix="/media", tags=["Libreria Media"])

_PREVIEW_CACHE_MAX_BYTES = 250 * 1024 * 1024  # 250 MB bounded LRU disk cache
_MEDIA_LOCKS: dict = {}
_MEDIA_LOCKS_GUARD = threading.Lock()


def _get_preview_cache_dir() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(settings.THUMBNAILS_DIR)), "preview_cache")


def _get_media_lock(key: str) -> threading.Lock:
    with _MEDIA_LOCKS_GUARD:
        if len(_MEDIA_LOCKS) > 4096:
            _MEDIA_LOCKS.clear()
        lock = _MEDIA_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _MEDIA_LOCKS[key] = lock
        return lock


def _prune_preview_cache() -> None:
    cache_dir = _get_preview_cache_dir()
    try:
        if not os.path.isdir(cache_dir):
            return
        entries = []
        total = 0
        for name in os.listdir(cache_dir):
            path = os.path.join(cache_dir, name)
            try:
                st = os.stat(path)
                entries.append((st.st_mtime, st.st_size, path))
                total += st.st_size
            except OSError:
                continue
        if total <= _PREVIEW_CACHE_MAX_BYTES:
            return
        entries.sort(key=lambda x: x[0])  # oldest first
        for _, size, path in entries:
            try:
                os.remove(path)
                total -= size
            except OSError:
                pass
            if total <= int(_PREVIEW_CACHE_MAX_BYTES * 0.8):
                break
    except Exception:
        pass

@router.get("", response_model=List[MediaOut])
def get_media_list(
    media_type: Optional[str] = Query(None, description="Filtro per image o video"),
    source_id: Optional[str] = Query(None, description="Filtro per fonte specifica"),
    exclude_source_id: Optional[str] = Query(None, description="Escludi media già presenti su questa fonte"),
    folder: Optional[str] = Query(None, description="Filtro per cartella specifica"),
    search: Optional[str] = Query(None, description="Ricerca stile Apple (nome, fotocamera, modello, lente, cartella, tag, anno)"),
    album_id: Optional[str] = Query(None, description="Filtro per album"),
    tag_id: Optional[str] = Query(None, description="Filtro per tag"),
    month_key: Optional[str] = Query(None, description="Filtro per mese (YYYY-MM)"),
    is_favorite: Optional[bool] = Query(None, description="Filtro solo preferiti"),
    protection_status: Optional[str] = Query(None, description="Filtro per stato protezione (unprotected, protected, intra_source_duplicate, missing)"),
    camera_make: Optional[str] = Query(None, description="Filtro per produttore fotocamera (es. Apple, NIKON CORPORATION)"),
    camera_makes: Optional[List[str]] = Query(None, description="Filtro multi-produttore (include)"),
    exclude_camera_makes: Optional[List[str]] = Query(None, description="Filtro multi-produttore (esclude)"),
    camera_model: Optional[str] = Query(None, description="Filtro per modello fotocamera (es. iPhone 15 Pro Max)"),
    lens_model: Optional[str] = Query(None, description="Filtro per obiettivo"),
    extension: Optional[str] = Query(None, description="Filtro per estensione file (es. heic, nef, jpg)"),
    min_size_mb: Optional[float] = Query(None, ge=0, description="Dimensione minima in MB"),
    max_size_mb: Optional[float] = Query(None, ge=0, description="Dimensione massima in MB"),
    date_from: Optional[str] = Query(None, description="Data inizio (YYYY-MM-DD)"),
    date_to: Optional[str] = Query(None, description="Data fine (YYYY-MM-DD)"),
    has_gps: Optional[bool] = Query(None, description="Filtro presenza coordinate GPS"),
    is_live_photo: Optional[bool] = Query(None, description="Filtro solo Live Photos"),
    lat_min: Optional[float] = Query(None, description="Latitudine minima per filtro geografico"),
    lat_max: Optional[float] = Query(None, description="Latitudine massima per filtro geografico"),
    lon_min: Optional[float] = Query(None, description="Longitudine minima per filtro geografico"),
    lon_max: Optional[float] = Query(None, description="Longitudine massima per filtro geografico"),
    sort_by: str = Query("date_desc", description="Ordinamento: date_desc, date_asc, name_asc, name_desc, size_desc, size_asc"),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    response: Response = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    items, total_count = list_user_media(
        db, current_user.id,
        media_type=media_type,
        source_id=source_id,
        exclude_source_id=exclude_source_id,
        folder=folder,
        search=search,
        album_id=album_id,
        tag_id=tag_id,
        month_key=month_key,
        is_favorite=is_favorite,
        protection_status=protection_status,
        camera_make=camera_make,
        camera_makes=camera_makes,
        exclude_camera_makes=exclude_camera_makes,
        camera_model=camera_model,
        lens_model=lens_model,
        extension=extension,
        min_size_mb=min_size_mb,
        max_size_mb=max_size_mb,
        date_from=date_from,
        date_to=date_to,
        has_gps=has_gps,
        is_live_photo=is_live_photo,
        lat_min=lat_min,
        lat_max=lat_max,
        lon_min=lon_min,
        lon_max=lon_max,
        sort_by=sort_by,
        offset=offset,
        limit=limit,
        include_total=True
    )
    if response is not None:
        response.headers["X-Total-Count"] = str(total_count)
    return items

@router.get("/filters/options")
def get_filter_options(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_media_filter_options(db, current_user.id)

@router.post("/{media_id}/favorite")
def toggle_favorite(
    media_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    is_fav = toggle_media_favorite(db, current_user.id, media_id)
    invalidate_dashboard_cache(current_user.id)
    return {"id": media_id, "is_favorite": is_fav}

@router.post("/batch/favorite")
def batch_favorite(
    payload: dict,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    media_ids = payload.get("media_ids", [])
    is_fav = bool(payload.get("is_favorite", True))
    updated_count = batch_set_favorite(db, current_user.id, media_ids, is_fav)
    invalidate_dashboard_cache(current_user.id)
    return {"updated_count": updated_count, "is_favorite": is_fav}

@router.post("/batch/trash")
def batch_trash_media(
    payload: dict,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    from app.services.trash_service import trash_media_items
    media_ids = payload.get("media_ids", [])
    source_id = payload.get("source_id")
    res = trash_media_items(db, current_user.id, media_ids, source_id=source_id)
    invalidate_dashboard_cache(current_user.id)
    return res

@router.get("/dashboard/stats")
def get_stats(
    refresh: bool = Query(False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_dashboard_stats(db, current_user.id, force_refresh=refresh)

@router.get("/timeline", response_model=List[TimelineBucketOut])
def get_timeline(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_timeline_buckets(db, current_user.id)

@router.get("/map", response_model=List[MapMediaOut])
def get_map(
    lat_min: Optional[float] = Query(None, ge=-90, le=90),
    lat_max: Optional[float] = Query(None, ge=-90, le=90),
    lon_min: Optional[float] = Query(None, ge=-180, le=180),
    lon_max: Optional[float] = Query(None, ge=-180, le=180),
    limit: Optional[int] = Query(None, ge=1, le=50000),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_map_media(
        db,
        current_user.id,
        lat_min=lat_min,
        lat_max=lat_max,
        lon_min=lon_min,
        lon_max=lon_max,
        limit=limit,
    )

@router.get("/{media_id}", response_model=MediaDetailOut)
def get_media(
    media_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_media_detail(db, current_user.id, media_id)

@router.get("/{media_id}/thumbnail")
def get_thumbnail(
    media_id: str,
    request: Request,
    current_user: User = Depends(get_current_user_from_header_or_query),
    db: Session = Depends(get_db)
):
    media = db.query(Media).filter(Media.id == media_id, Media.user_id == current_user.id).first()
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media non trovato")

    thumb = db.query(Thumbnail).filter(Thumbnail.media_id == media_id).first()
    if not thumb:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Miniatura non presente")

    from app.core.path_security import resolve_safe_thumbnail_path_existing
    full_path = resolve_safe_thumbnail_path_existing(thumb.storage_path)
    if not full_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File miniatura non presente su disco")

    etag = f'"{hashlib.md5(f"{thumb.storage_path}:{thumb.size_bytes}:{thumb.width}:{thumb.height}".encode()).hexdigest()}"'
    if request.headers.get("if-none-match") == etag:
        return Response(
            status_code=status.HTTP_304_NOT_MODIFIED,
            headers={"ETag": etag, "Cache-Control": "private, max-age=86400"},
        )

    # Seamless upgrade for low-res legacy thumbnails (<= 200px) with per-media lock to avoid stampedes
    if thumb.width <= 200 or thumb.height <= 200:
        lock = _get_media_lock(f"thumb:{media_id}")
        if lock.acquire(blocking=False):
            try:
                files = db.query(File, Source).join(Source, File.source_id == Source.id)\
                          .filter(File.media_id == media_id, Source.user_id == current_user.id).all()
                for f, s in files:
                    if s.root_path:
                        safe_path = resolve_safe_source_file(s.root_path, f.relative_path)
                        if safe_path:
                            from app.services.media_preview_service import generate_image_preview_bytes
                            new_bytes, new_w, new_h, _, _ = generate_image_preview_bytes(
                                safe_path, max_edge=512, quality=75, fmt="WEBP"
                            )
                            if new_bytes and new_w and new_h and (new_w > thumb.width or new_h > thumb.height):
                                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                                with open(full_path, "wb") as f_out:
                                    f_out.write(new_bytes)
                                thumb.width = new_w
                                thumb.height = new_h
                                thumb.size_bytes = len(new_bytes)
                                thumb.format = "webp"
                                db.commit()
                                etag = f'"{hashlib.md5(f"{thumb.storage_path}:{thumb.size_bytes}:{thumb.width}:{thumb.height}".encode()).hexdigest()}"'
                                break
            except Exception:
                db.rollback()
            finally:
                lock.release()

    return FileResponse(
        path=full_path,
        media_type=f"image/{thumb.format}",
        filename=f"{thumb.media_id[:12]}.{thumb.format}",
        headers={"ETag": etag, "Cache-Control": "private, max-age=86400"},
    )

@router.get("/{media_id}/stream")
def stream_media(
    media_id: str,
    download: bool = Query(False, description="Se true forza il download come attachment"),
    current_user: User = Depends(get_current_user_from_header_or_query),
    db: Session = Depends(get_db)
):
    media = db.query(Media).filter(Media.id == media_id, Media.user_id == current_user.id).first()
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media non trovato")

    files = db.query(File, Source).join(Source, File.source_id == Source.id)\
              .filter(File.media_id == media_id, Source.user_id == current_user.id).all()
    if not files:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File non trovato")

    for f, s in files:
        if s.root_path:
            safe_path = resolve_safe_source_file(s.root_path, f.relative_path)
            if safe_path:
                return FileResponse(
                    path=safe_path,
                    media_type=f.mime_type or "application/octet-stream",
                    filename=f.filename,
                    content_disposition_type="attachment" if download else "inline"
                )

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Disco offline o file non accessibile direttamente dal server"
    )

@router.get("/{media_id}/preview")
def get_media_preview(
    media_id: str,
    request: Request,
    max_edge: int = Query(1920, ge=400, le=3840),
    current_user: User = Depends(get_current_user_from_header_or_query),
    db: Session = Depends(get_db)
):
    media = db.query(Media).filter(Media.id == media_id, Media.user_id == current_user.id).first()
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media non trovato")

    # Bounded LRU disk cache keyed by content hash + requested edge size
    cache_key = hashlib.sha256(f"{media.canonical_sha256 or media.id}:{max_edge}".encode()).hexdigest()
    etag = f'"{cache_key[:24]}"'
    if request.headers.get("if-none-match") == etag:
        return Response(
            status_code=status.HTTP_304_NOT_MODIFIED,
            headers={"ETag": etag, "Cache-Control": "private, max-age=86400"},
        )

    cache_dir = _get_preview_cache_dir()
    cache_path = os.path.join(cache_dir, f"{cache_key}.jpg")
    if os.path.isfile(cache_path):
        try:
            os.utime(cache_path, None)
        except OSError:
            pass
        return FileResponse(
            path=cache_path,
            media_type="image/jpeg",
            headers={"ETag": etag, "Cache-Control": "private, max-age=86400"},
        )

    files = db.query(File, Source).join(Source, File.source_id == Source.id)\
              .filter(File.media_id == media_id, Source.user_id == current_user.id).all()
    if not files:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File non trovato")

    lock = _get_media_lock(f"preview:{cache_key}")
    with lock:
        if os.path.isfile(cache_path):
            return FileResponse(
                path=cache_path,
                media_type="image/jpeg",
                headers={"ETag": etag, "Cache-Control": "private, max-age=86400"},
            )
        for f, s in files:
            if s.root_path:
                safe_path = resolve_safe_source_file(s.root_path, f.relative_path)
                if safe_path:
                    from app.services.media_preview_service import generate_image_preview_bytes
                    preview_bytes, w, h, _, _ = generate_image_preview_bytes(
                        safe_path, max_edge=max_edge, quality=88, fmt="JPEG"
                    )
                    if preview_bytes:
                        try:
                            os.makedirs(cache_dir, mode=0o700, exist_ok=True)
                            tmp_path = f"{cache_path}.{os.getpid()}.tmp"
                            with open(tmp_path, "wb") as f_out:
                                f_out.write(preview_bytes)
                            os.replace(tmp_path, cache_path)
                            _prune_preview_cache()
                        except OSError:
                            pass
                        return Response(
                            content=preview_bytes,
                            media_type="image/jpeg",
                            headers={"ETag": etag, "Cache-Control": "private, max-age=86400"},
                        )
                    # Fallback: if web native image <= 8MB
                    ext = (f.extension or "").lower()
                    if ext in {"jpg", "jpeg", "png", "webp", "gif"} and f.size_bytes <= 8 * 1024 * 1024:
                        return FileResponse(
                            path=safe_path,
                            media_type=f.mime_type or "image/jpeg",
                            filename=f.filename,
                            headers={"ETag": etag, "Cache-Control": "private, max-age=3600"},
                        )

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Disco offline o anteprima non generabile per questo media"
    )


def reveal_path_in_file_manager(abs_path: str) -> None:
    system = platform.system()
    if system == "Darwin":
        subprocess.Popen(["open", "-R", abs_path])
    elif system == "Windows":
        subprocess.Popen(["explorer", f"/select,{os.path.normpath(abs_path)}"])
    else:
        parent = os.path.dirname(abs_path) if os.path.isfile(abs_path) else abs_path
        subprocess.Popen(["xdg-open", parent])


@router.post("/files/{file_id}/reveal")
def reveal_file_endpoint(
    file_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    from app.core.path_security import require_loopback_client
    require_loopback_client(request.client.host if request.client else None, "l'apertura del file sul server")

    f_obj = db.query(File).join(Media, File.media_id == Media.id)\
              .filter(File.id == file_id, Media.user_id == current_user.id).first()
    if not f_obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File non trovato")

    source = db.query(Source).filter(Source.id == f_obj.source_id, Source.user_id == current_user.id).first()
    if not source or not source.root_path or not os.path.isdir(source.root_path):
        source_name = source.name if source else "sconosciuto"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Il disco '{source_name}' non è raggiungibile o è scollegato."
        )

    rel_path = f_obj.trash_relative_path if f_obj.availability_status == "trashed" else f_obj.relative_path
    safe_path = resolve_safe_source_file(source.root_path, rel_path)
    if not safe_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File non trovato fisicamente sul disco: {rel_path}"
        )

    try:
        reveal_path_in_file_manager(safe_path)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Impossibile aprire il gestore file: {str(e)}"
        )

    return {
        "status": "success",
        "file_id": f_obj.id,
        "filename": f_obj.filename,
        "source_name": source.name,
        "path": safe_path
    }


@router.post("/{media_id}/reveal")
def reveal_media_endpoint(
    media_id: str,
    request: Request,
    file_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    from app.core.path_security import require_loopback_client
    require_loopback_client(request.client.host if request.client else None, "l'apertura del file sul server")

    media = db.query(Media).filter(Media.id == media_id, Media.user_id == current_user.id).first()
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media non trovato")

    query = db.query(File, Source).join(Source, File.source_id == Source.id)\
              .filter(File.media_id == media_id, Source.user_id == current_user.id)
    if file_id:
        query = query.filter(File.id == file_id)

    files = query.all()
    if not files:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nessun file associato a questo media")

    for f, s in files:
        if s.root_path and os.path.isdir(s.root_path):
            rel_path = f.trash_relative_path if f.availability_status == "trashed" else f.relative_path
            safe_path = resolve_safe_source_file(s.root_path, rel_path)
            if safe_path:
                try:
                    reveal_path_in_file_manager(safe_path)
                    return {
                        "status": "success",
                        "file_id": f.id,
                        "filename": f.filename,
                        "source_name": s.name,
                        "path": safe_path
                    }
                except Exception as e:
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail=f"Impossibile aprire il gestore file: {str(e)}"
                    )

    source_names = ", ".join({s.name for _, s in files})
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Tutti i dischi contenenti copie di questo media sono scollegati ({source_names})."
    )
