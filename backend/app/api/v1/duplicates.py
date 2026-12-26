import csv
import io
import json
from typing import List, Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends, Query, Request, Response, Body
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.schemas.media import DuplicateGroupOut
from app.services.media_service import list_duplicate_groups, get_duplicates_summary, compute_backup_gap
from app.services.dhash_service import find_similar_media_groups
from app.services.trash_service import (
    trash_duplicate_files,
    trash_similar_media,
    list_trashed_files,
    restore_trashed_files,
    empty_trash
)
from app.api.deps import get_current_user
from app.models.entities import User, Media, File, Source

class TrashFilesRequest(BaseModel):
    file_ids: List[str]
    keep_file_ids: Optional[List[str]] = None

class TrashSimilarRequest(BaseModel):
    keep_media_id: str
    trash_media_ids: List[str]
    max_distance: int = 10

class RestoreFilesRequest(BaseModel):
    file_ids: List[str]

class EmptyTrashRequest(BaseModel):
    source_id: Optional[str] = None
    file_ids: Optional[List[str]] = None

router = APIRouter(prefix="/duplicates", tags=["Duplicati Esatti"])

@router.get("", response_model=List[DuplicateGroupOut])
def get_duplicates(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    mode: str = Query("all", pattern="^(all|intra_source|multi_source)$"),
    sort_by: str = Query("size_desc", pattern="^(size_desc|size_asc|wasted_desc|copies_desc|newest|oldest)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return list_duplicate_groups(db, current_user.id, offset, limit, mode=mode, sort_by=sort_by)

@router.get("/summary")
def get_duplicates_summary_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_duplicates_summary(db, current_user.id)

@router.get("/backup-gap")
def get_backup_gap_endpoint(
    primary_source_id: str = Query(..., description="ID della fonte principale / SSD"),
    backup_source_id: str = Query(..., description="ID della fonte di backup / HDD / NAS"),
    only_favorites: bool = Query(False, description="Considera solo foto e video preferiti"),
    export_format: Optional[str] = Query(None, pattern="^(csv|json|rsync_txt)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    gap = compute_backup_gap(
        db,
        current_user.id,
        primary_source_id=primary_source_id,
        backup_source_id=backup_source_id,
        only_favorites=only_favorites
    )

    if export_format == "rsync_txt":
        lines = "\n".join(item["relative_path"] for item in gap["missing_items"])
        if gap["missing_items"]:
            lines += "\n"
        return Response(
            content=lines,
            media_type="text/plain",
            headers={"Content-Disposition": 'attachment; filename="missing_on_backup_rsync.txt"'}
        )

    if export_format == "csv":
        output = io.StringIO()
        fieldnames = [
            "media_id", "canonical_sha256", "filename", "relative_path",
            "size_bytes", "captured_at", "is_favorite", "has_thumbnail", "media_type"
        ]
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        from app.core.path_security import sanitize_csv_row
        writer.writerows(sanitize_csv_row(r) for r in gap["missing_items"])
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="missing_on_backup.csv"'}
        )

    return gap

@router.get("/export")
def export_duplicate_report(
    format: str = Query("csv", pattern="^(csv|json)$"),
    mode: str = Query("all", pattern="^(all|intra_source|multi_source)$"),
    sort_by: str = Query("size_desc", pattern="^(size_desc|size_asc|wasted_desc|copies_desc|newest|oldest)$"),
    preferred_source_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    groups = list_duplicate_groups(db, current_user.id, offset=0, limit=10000, mode=mode, sort_by=sort_by)
    
    rows = []
    for g in groups:
        sorted_files = list(g.files)
        if preferred_source_id:
            sorted_files.sort(key=lambda x: 0 if x.source_id == preferred_source_id else 1)

        seen_sources = set()
        for idx, f in enumerate(sorted_files):
            if idx == 0:
                action = "KEEP"
                role = "PRIMARY_KEEP"
                seen_sources.add(f.source_id)
            elif f.source_id not in seen_sources:
                action = "KEEP"
                role = "BACKUP_REPLICA_KEEP"
                seen_sources.add(f.source_id)
            else:
                action = "REDUNDANT_COPY"
                role = "REDUNDANT_SAME_DISK"

            rows.append({
                "group_sha256": g.canonical_sha256,
                "media_id": g.media_id,
                "file_id": f.id,
                "source_name": f.source_name or "N/A",
                "source_status": f.source_status or "online",
                "relative_path": f.relative_path,
                "filename": f.filename,
                "size_bytes": f.size_bytes,
                "recommended_action": action,
                "redundancy_role": role
            })

    if format == "json":
        return rows

    from app.core.path_security import sanitize_csv_row
    fieldnames = [
        "group_sha256", "media_id", "file_id", "source_name", "source_status",
        "relative_path", "filename", "size_bytes", "recommended_action", "redundancy_role"
    ]

    def _iter_csv():
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        yield buf.getvalue()
        for r in rows:
            buf.seek(0)
            buf.truncate(0)
            writer.writerow(sanitize_csv_row(r))
            yield buf.getvalue()

    return StreamingResponse(
        _iter_csv(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="duplicates_report.csv"'}
    )

@router.get("/similar")
def get_similar_photos(
    max_distance: int = Query(6, ge=0, le=32),
    max_time_diff_hours: Optional[int] = Query(None, ge=1, le=8760),
    limit: int = Query(100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return find_similar_media_groups(
        db,
        current_user.id,
        max_distance=max_distance,
        max_time_diff_hours=max_time_diff_hours,
        limit=limit
    )

@router.post("/trash")
def trash_duplicates_endpoint(
    payload: TrashFilesRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    from app.services.media_service import invalidate_dashboard_cache
    res = trash_duplicate_files(
        db,
        current_user.id,
        payload.file_ids,
        payload.keep_file_ids
    )
    invalidate_dashboard_cache(current_user.id)
    return res

@router.post("/trash-similar")
def trash_similar_endpoint(
    payload: TrashSimilarRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    from app.services.media_service import invalidate_dashboard_cache
    res = trash_similar_media(
        db=db,
        user_id=current_user.id,
        keep_media_id=payload.keep_media_id,
        trash_media_ids=payload.trash_media_ids,
        max_distance=payload.max_distance
    )
    invalidate_dashboard_cache(current_user.id)
    return res


@router.get("/trash")
def get_trashed_files_endpoint(
    source_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return list_trashed_files(db, current_user.id, source_id=source_id)

@router.post("/trash/restore")
def restore_duplicates_endpoint(
    payload: RestoreFilesRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    from app.services.media_service import invalidate_dashboard_cache
    res = restore_trashed_files(db, current_user.id, payload.file_ids)
    invalidate_dashboard_cache(current_user.id)
    return res

@router.post("/trash/empty")
def empty_trash_endpoint(
    payload: Optional[EmptyTrashRequest] = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    from app.services.media_service import invalidate_dashboard_cache
    res = empty_trash(
        db,
        current_user.id,
        source_id=payload.source_id if payload else None,
        file_ids=payload.file_ids if payload else None
    )
    invalidate_dashboard_cache(current_user.id)
    return res

@router.post("/trash/reveal")
def reveal_trash_folder_endpoint(
    request: Request,
    source_id: str = Query(..., description="ID della fonte di cui aprire la cartella .pmm_trash"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    import os
    import platform
    import subprocess
    from fastapi import HTTPException, status
    from app.core.path_security import require_loopback_client
    from app.services.source_service import get_source_by_id

    require_loopback_client(request.client.host if request.client else None, "l'apertura della cartella sul server")

    src = get_source_by_id(db, current_user.id, source_id)
    if not src.root_path or not os.path.isdir(src.root_path):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Il disco '{src.name}' è offline o non raggiungibile."
        )
    trash_dir = os.path.join(src.root_path, ".pmm_trash")
    if not os.path.isdir(trash_dir):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Nessuna cartella .pmm_trash presente su '{src.name}'."
        )
    try:
        sys_name = platform.system()
        if sys_name == "Darwin":
            subprocess.Popen(["open", trash_dir])
        elif sys_name == "Windows":
            subprocess.Popen(["explorer", os.path.normpath(trash_dir)])
        else:
            subprocess.Popen(["xdg-open", trash_dir])
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Impossibile aprire la cartella nel file manager: {e}")

    return {"status": "ok", "path": trash_dir}
