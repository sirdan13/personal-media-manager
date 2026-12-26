import json
import threading
import time
from datetime import datetime
from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import func, desc, asc, and_, or_, exists
from fastapi import HTTPException, status
from app.core.config import settings
from app.models.entities import Media, File, Source, Thumbnail, ScanJob, Album, AlbumMedia, Tag, MediaTag
from app.schemas.media import (
    MediaOut, MediaDetailOut, FileOut, DuplicateGroupOut,
    TimelineBucketOut, MapMediaOut, MediaAlbumTagItem
)
from app.services.source_service import get_source_by_id

RAW_EXTENSIONS = {
    "dng", "cr2", "cr3", "crw", "nef", "nrw", "arw", "srf", "sr2",
    "raf", "orf", "rw2", "raw", "pef", "srw", "3fr", "fff", "iiq",
    "x3f", "rwl", "erf", "kdc", "dcr", "mos"
}

INACTIVE_FILE_STATUSES = ("missing", "trashed")

def compute_protection_status(copies_count: int, distinct_sources_count: int) -> str:
    if copies_count <= 0:
        return "missing"
    if copies_count > distinct_sources_count:
        return "intra_source_duplicate"
    if distinct_sources_count >= 2:
        return "protected"
    return "unprotected"

def _extract_exif_summary(meta_str: Optional[str]) -> Dict[str, Any]:
    if not meta_str:
        return {}
    try:
        m = json.loads(meta_str)
        if not isinstance(m, dict):
            return {}
        iso_raw = m.get("iso") if m.get("iso") is not None else m.get("ISOSpeedRatings")
        iso_val = int(float(iso_raw)) if iso_raw is not None else None
        f_raw = m.get("fNumber") if m.get("fNumber") is not None else m.get("FNumber")
        f_val = float(f_raw) if f_raw is not None else None
        exp_raw = m.get("exposureTime") if m.get("exposureTime") is not None else m.get("ExposureTime")
        exp_val = float(exp_raw) if exp_raw is not None else None
        return {
            "camera_make": (m.get("make") or m.get("Make") or None),
            "camera_model": (m.get("model") or m.get("Model") or None),
            "lens_model": (m.get("lensModel") or m.get("LensModel") or None),
            "iso": iso_val,
            "f_number": f_val,
            "exposure_time": exp_val,
        }
    except Exception:
        return {}


def list_user_media(
    db: Session,
    user_id: str,
    media_type: Optional[str] = None,
    source_id: Optional[str] = None,
    exclude_source_id: Optional[str] = None,
    folder: Optional[str] = None,
    search: Optional[str] = None,
    album_id: Optional[str] = None,
    tag_id: Optional[str] = None,
    month_key: Optional[str] = None,
    lat_min: Optional[float] = None,
    lat_max: Optional[float] = None,
    lon_min: Optional[float] = None,
    lon_max: Optional[float] = None,
    is_favorite: Optional[bool] = None,
    protection_status: Optional[str] = None,
    camera_make: Optional[str] = None,
    camera_makes: Optional[List[str]] = None,
    exclude_camera_makes: Optional[List[str]] = None,
    camera_model: Optional[str] = None,
    lens_model: Optional[str] = None,
    extension: Optional[str] = None,
    min_size_mb: Optional[float] = None,
    max_size_mb: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    has_gps: Optional[bool] = None,
    is_live_photo: Optional[bool] = None,
    sort_by: str = "date_desc",
    offset: int = 0,
    limit: int = 50,
    include_total: bool = False
):
    prot_global = (
        db.query(
            File.media_id.label("m_id"),
            func.count(func.distinct(File.id)).label("c_files"),
            func.count(func.distinct(File.source_id)).label("c_sources")
        )
        .join(Media, File.media_id == Media.id)
        .filter(Media.user_id == user_id, File.availability_status.notin_(INACTIVE_FILE_STATUSES))
        .group_by(File.media_id)
        .subquery()
    )

    query = db.query(
        Media,
        func.coalesce(prot_global.c.c_files, 0).label("copies_count"),
        func.coalesce(prot_global.c.c_sources, 0).label("distinct_sources_count"),
        func.min(File.filename).label("primary_filename"),
        func.min(File.extension).label("primary_extension"),
        func.max(File.size_bytes).label("primary_size"),
        func.min(File.relative_path).label("primary_relative_path"),
        func.min(File.metadata_json).label("primary_metadata_json")
    ).outerjoin(prot_global, Media.id == prot_global.c.m_id)\
     .outerjoin(File, Media.id == File.media_id)\
     .filter(Media.user_id == user_id)

    if media_type:
        if media_type.lower() == "raw":
            query = query.filter(func.lower(File.extension).in_(RAW_EXTENSIONS))
        else:
            query = query.filter(Media.media_type == media_type)
    else:
        # Hide secondary live photo MOV videos from main gallery
        live_video_subq = db.query(Media.live_video_media_id).filter(
            Media.user_id == user_id,
            Media.live_video_media_id.isnot(None)
        )
        query = query.filter(~Media.id.in_(live_video_subq))
    
    if is_favorite is not None:
        query = query.filter(Media.is_favorite == (1 if is_favorite else 0))

    if source_id:
        query = query.filter(File.source_id == source_id)

    if exclude_source_id:
        excl_subq = db.query(File.media_id).filter(
            File.source_id == exclude_source_id,
            File.media_id.isnot(None),
            File.availability_status.notin_(INACTIVE_FILE_STATUSES)
        )
        query = query.filter(~Media.id.in_(excl_subq))

    if folder:
        from app.core.path_security import escape_like
        if folder == "(Radice)":
            query = query.filter(~File.relative_path.contains("/"))
        else:
            clean_folder = folder.replace("\\", "/").strip("/")
            query = query.filter(File.relative_path.ilike(f"{escape_like(clean_folder)}/%", escape="\\"))
        
    if search:
        import re
        from sqlalchemy import text
        from app.core.path_security import escape_like
        raw_search = search.strip()
        s = f"%{escape_like(raw_search)}%"
        tag_match_subq = exists().where(
            MediaTag.media_id == Media.id,
            MediaTag.tag_id == Tag.id,
            Tag.name.ilike(s, escape="\\")
        )
        # Fast path: SQLite FTS5 prefix search on tokenized metadata (fallback to ILIKE for punctuation/short strings)
        fts_tokens = [tok for tok in re.findall(r"[^\W_]+", raw_search, flags=re.UNICODE) if len(tok) >= 2]
        use_fts = False
        if fts_tokens and settings.DATABASE_URL.startswith("sqlite"):
            fts_match = " AND ".join(f'"{tok}"*' for tok in fts_tokens)
            try:
                fts_subq = text(
                    "SELECT media_id FROM files_fts WHERE files_fts MATCH :fts_q AND user_id = :fts_uid"
                ).bindparams(fts_q=fts_match, fts_uid=user_id)
                # Ensure table exists & avoid empty-index false negatives during unit tests using raw inserts
                fts_probe = db.execute(text("SELECT 1 FROM files_fts LIMIT 1")).fetchone()
                if fts_probe is not None:
                    query = query.filter(or_(Media.id.in_(fts_subq), tag_match_subq))
                    use_fts = True
            except Exception:
                use_fts = False

        if not use_fts:
            query = query.filter(
                or_(
                    File.filename.ilike(s, escape="\\"),
                    File.relative_path.ilike(s, escape="\\"),
                    File.extension.ilike(s, escape="\\"),
                    File.metadata_json.ilike(s, escape="\\"),
                    Media.place_name.ilike(s, escape="\\"),
                    tag_match_subq,
                    func.strftime('%Y', func.coalesce(Media.captured_at, Media.created_at)).ilike(s, escape="\\"),
                    func.strftime('%Y-%m', func.coalesce(Media.captured_at, Media.created_at)).ilike(s, escape="\\")
                )
            )

    if album_id:
        query = query.join(AlbumMedia, Media.id == AlbumMedia.media_id)\
                     .filter(AlbumMedia.album_id == album_id)

    if tag_id:
        query = query.join(MediaTag, Media.id == MediaTag.media_id)\
                     .filter(MediaTag.tag_id == tag_id)

    if month_key:
        query = query.filter(
            func.strftime('%Y-%m', func.coalesce(Media.captured_at, Media.created_at)) == month_key
        )

    # GPS bounding box filter (e.g. from clicking a cluster or location on map)
    if lat_min is not None and lat_max is not None:
        query = query.filter(Media.latitude >= lat_min, Media.latitude <= lat_max)
    if lon_min is not None and lon_max is not None:
        query = query.filter(Media.longitude >= lon_min, Media.longitude <= lon_max)

    if camera_make or camera_makes or exclude_camera_makes:
        make_expr = func.lower(func.coalesce(
            func.json_extract(File.metadata_json, "$.make"),
            func.json_extract(File.metadata_json, "$.Make")
        ))
        if camera_makes:
            lowered = [m.strip().lower() for m in camera_makes if m and m.strip()]
            if lowered:
                query = query.filter(make_expr.in_(lowered))
        elif camera_make:
            query = query.filter(make_expr == camera_make.strip().lower())

        if exclude_camera_makes:
            excl = [m.strip().lower() for m in exclude_camera_makes if m and m.strip()]
            if excl:
                query = query.filter(or_(make_expr.is_(None), make_expr.notin_(excl)))

    if camera_model:
        model_expr = func.lower(func.coalesce(
            func.json_extract(File.metadata_json, "$.model"),
            func.json_extract(File.metadata_json, "$.Model")
        ))
        query = query.filter(model_expr == camera_model.strip().lower())

    if lens_model:
        lens_expr = func.lower(func.coalesce(
            func.json_extract(File.metadata_json, "$.lensModel"),
            func.json_extract(File.metadata_json, "$.LensModel")
        ))
        query = query.filter(lens_expr == lens_model.strip().lower())

    if extension:
        clean_ext = extension.strip().lstrip(".").lower()
        query = query.filter(func.lower(func.ltrim(File.extension, ".")) == clean_ext)

    if min_size_mb is not None:
        query = query.filter(File.size_bytes >= int(min_size_mb * 1024 * 1024))
    if max_size_mb is not None:
        query = query.filter(File.size_bytes <= int(max_size_mb * 1024 * 1024))

    if date_from:
        try:
            dt_from = datetime.fromisoformat(date_from.strip())
            query = query.filter(func.coalesce(Media.captured_at, Media.created_at) >= dt_from)
        except ValueError:
            pass

    if date_to:
        try:
            dt_str = date_to.strip()
            if len(dt_str) == 10:
                dt_str += "T23:59:59"
            dt_to = datetime.fromisoformat(dt_str)
            query = query.filter(func.coalesce(Media.captured_at, Media.created_at) <= dt_to)
        except ValueError:
            pass

    if has_gps is True:
        query = query.filter(Media.latitude.isnot(None), Media.longitude.isnot(None))
    elif has_gps is False:
        query = query.filter(or_(Media.latitude.is_(None), Media.longitude.is_(None)))

    if is_live_photo is True:
        query = query.filter(Media.is_live_photo == 1)
    elif is_live_photo is False:
        query = query.filter(Media.is_live_photo == 0)

    if protection_status == "missing":
        from sqlalchemy.orm import aliased
        FileMissing = aliased(File)
        missing_file_exists = exists().where(
            FileMissing.media_id == Media.id,
            FileMissing.availability_status == "missing"
        )
        query = query.filter(
            func.coalesce(prot_global.c.c_files, 0) == 0,
            missing_file_exists
        )
    else:
        # Exclude completely missing/trashed orphan media from normal library views
        query = query.filter(func.coalesce(prot_global.c.c_files, 0) >= 1)
        if protection_status == "unprotected":
            query = query.filter(and_(prot_global.c.c_sources == 1, prot_global.c.c_files == 1))
        elif protection_status == "protected":
            query = query.filter(and_(prot_global.c.c_sources >= 2, prot_global.c.c_files == prot_global.c.c_sources))
        elif protection_status == "intra_source_duplicate":
            query = query.filter(prot_global.c.c_files > prot_global.c.c_sources)

    query = query.group_by(Media.id)

    if sort_by == "date_asc":
        query = query.order_by(asc(Media.captured_at), asc(Media.created_at))
    elif sort_by == "name_asc":
        query = query.order_by(asc(func.min(File.filename)))
    elif sort_by == "name_desc":
        query = query.order_by(desc(func.min(File.filename)))
    elif sort_by == "size_desc":
        query = query.order_by(desc(func.max(File.size_bytes)))
    elif sort_by == "size_asc":
        query = query.order_by(asc(func.max(File.size_bytes)))
    else: # date_desc
        query = query.order_by(desc(Media.captured_at), desc(Media.created_at))

    total_count = 0
    if include_total:
        count_subquery = query.statement.with_only_columns(Media.id).order_by(None).subquery()
        total_count = db.query(func.count()).select_from(count_subquery).scalar() or 0

    rows = query.offset(offset).limit(limit).all()

    # Batch fetch active source names & thumbnail presence per media_id for the current page
    page_media_ids = [r[0].id for r in rows]
    sources_by_media: Dict[str, List[str]] = {}
    thumb_media_set = set()
    if page_media_ids:
        src_rows = (
            db.query(File.media_id, Source.name)
            .join(Source, File.source_id == Source.id)
            .filter(
                File.media_id.in_(page_media_ids),
                File.availability_status.notin_(INACTIVE_FILE_STATUSES)
            )
            .distinct()
            .all()
        )
        for m_id, s_name in src_rows:
            if s_name:
                sources_by_media.setdefault(m_id, []).append(s_name)

        thumb_rows = db.query(Thumbnail.media_id).filter(Thumbnail.media_id.in_(page_media_ids)).all()
        thumb_media_set = {t[0] for t in thumb_rows}

    results = []
    for media, copies_count, distinct_sources_count, p_filename, p_extension, p_size, p_rel_path, p_meta_json in rows:
        c_count = int(copies_count or 0)
        s_count = int(distinct_sources_count or 0)
        prot_status = compute_protection_status(c_count, s_count)
        exif_info = _extract_exif_summary(p_meta_json)
        results.append(MediaOut(
            id=media.id,
            user_id=media.user_id,
            media_type=media.media_type,
            canonical_sha256=media.canonical_sha256,
            captured_at=media.captured_at,
            width=media.width,
            height=media.height,
            duration_seconds=media.duration_seconds,
            copies_count=c_count,
            distinct_sources_count=s_count,
            protection_status=prot_status,
            has_thumbnail=media.id in thumb_media_set,
            is_live_photo=bool(getattr(media, "is_live_photo", 0)),
            live_video_media_id=getattr(media, "live_video_media_id", None),
            dhash=getattr(media, "dhash", None),
            latitude=getattr(media, "latitude", None),
            longitude=getattr(media, "longitude", None),
            place_name=getattr(media, "place_name", None),
            is_favorite=bool(getattr(media, "is_favorite", 0)),
            primary_filename=p_filename,
            primary_extension=p_extension,
            primary_size_bytes=p_size,
            primary_relative_path=p_rel_path,
            source_names=sorted(sources_by_media.get(media.id, [])),
            camera_make=exif_info.get("camera_make"),
            camera_model=exif_info.get("camera_model"),
            lens_model=exif_info.get("lens_model"),
            iso=exif_info.get("iso"),
            f_number=exif_info.get("f_number"),
            exposure_time=exif_info.get("exposure_time"),
            created_at=media.created_at
        ))
    if include_total:
        return results, total_count
    return results

def get_media_filter_options(db: Session, user_id: str) -> Dict[str, Any]:
    """
    Returns distinct camera makes, models, lenses, and file extensions present in the user's catalog.
    """
    make_col = func.coalesce(
        func.json_extract(File.metadata_json, "$.make"),
        func.json_extract(File.metadata_json, "$.Make")
    )
    model_col = func.coalesce(
        func.json_extract(File.metadata_json, "$.model"),
        func.json_extract(File.metadata_json, "$.Model")
    )
    lens_col = func.coalesce(
        func.json_extract(File.metadata_json, "$.lensModel"),
        func.json_extract(File.metadata_json, "$.LensModel")
    )

    exif_rows = (
        db.query(make_col, model_col, lens_col)
        .join(Media, File.media_id == Media.id)
        .filter(
            Media.user_id == user_id,
            File.availability_status.notin_(INACTIVE_FILE_STATUSES),
            File.metadata_json.isnot(None)
        )
        .distinct()
        .all()
    )

    makes_set = set()
    models_map: Dict[str, str] = {}
    lenses_set = set()

    for mk, md, ln in exif_rows:
        mk_s = str(mk).strip() if mk else ""
        md_s = str(md).strip() if md else ""
        ln_s = str(ln).strip() if ln else ""
        if mk_s:
            makes_set.add(mk_s)
        if md_s:
            if md_s not in models_map or (mk_s and not models_map[md_s]):
                models_map[md_s] = mk_s
        if ln_s:
            lenses_set.add(ln_s)

    ext_rows = (
        db.query(func.lower(func.ltrim(File.extension, ".")))
        .join(Media, File.media_id == Media.id)
        .filter(
            Media.user_id == user_id,
            File.availability_status.notin_(INACTIVE_FILE_STATUSES),
            File.extension.isnot(None)
        )
        .distinct()
        .all()
    )
    extensions = sorted({str(r[0]).lower() for r in ext_rows if r[0]})

    models = [
        {"make": mk, "model": md}
        for md, mk in sorted(models_map.items(), key=lambda x: (x[1].lower(), x[0].lower()))
    ]

    return {
        "makes": sorted(makes_set, key=lambda x: x.lower()),
        "models": models,
        "lenses": sorted(lenses_set, key=lambda x: x.lower()),
        "extensions": extensions
    }

def get_media_detail(db: Session, user_id: str, media_id: str) -> MediaDetailOut:
    media = db.query(Media).filter(Media.id == media_id, Media.user_id == user_id).first()
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media non trovato")

    files = db.query(File, Source).join(Source, File.source_id == Source.id)\
              .filter(File.media_id == media.id).all()

    # Auto-repair legacy low-res metadata (e.g. <= 200px from initial RAW thumbnail bug) when file is online
    if (media.width is None or media.width <= 200) and files:
        for f, s in files:
            if s.root_path and s.status == "online":
                try:
                    from app.services.source_service import resolve_safe_source_file
                    safe_path = resolve_safe_source_file(s.root_path, f.relative_path)
                    if safe_path:
                        from app.services.media_preview_service import generate_image_preview_bytes
                        _, true_w, true_h, meta, _ = generate_image_preview_bytes(safe_path)
                        if true_w and true_w > 200:
                            media.width = true_w
                            media.height = true_h
                            f.width = true_w
                            f.height = true_h
                            db.commit()
                            break
                except Exception:
                    db.rollback()

    file_outs = []
    for f, s in files:
        file_outs.append(FileOut(
            id=f.id,
            media_id=f.media_id,
            source_id=f.source_id,
            source_name=s.name,
            source_status=s.status,
            filename=f.filename,
            relative_path=f.relative_path,
            extension=f.extension,
            mime_type=f.mime_type,
            size_bytes=f.size_bytes,
            captured_at=f.captured_at,
            width=f.width,
            height=f.height,
            duration_seconds=f.duration_seconds,
            sha256=f.sha256,
            availability_status=f.availability_status,
            trash_relative_path=f.trash_relative_path,
            trashed_at=f.trashed_at,
            metadata_json=f.metadata_json,
            first_indexed_at=f.first_indexed_at,
            last_seen_at=f.last_seen_at
        ))

    has_thumb = db.query(Thumbnail).filter(Thumbnail.media_id == media.id).first() is not None

    # Fetch albums and tags for this media
    album_rows = db.query(Album.id, Album.name)\
                   .join(AlbumMedia, Album.id == AlbumMedia.album_id)\
                   .filter(AlbumMedia.media_id == media.id).all()
    media_albums = [MediaAlbumTagItem(id=a_id, name=a_name) for a_id, a_name in album_rows]

    tag_rows = db.query(Tag.id, Tag.name, Tag.color)\
                 .join(MediaTag, Tag.id == MediaTag.tag_id)\
                 .filter(MediaTag.media_id == media.id).all()
    media_tags = [MediaAlbumTagItem(id=t_id, name=t_name, color=t_color) for t_id, t_name, t_color in tag_rows]

    active_files = [f for f in file_outs if f.availability_status not in INACTIVE_FILE_STATUSES]
    c_count = len(active_files)
    s_count = len({f.source_id for f in active_files})
    prot_status = compute_protection_status(c_count, s_count)

    return MediaDetailOut(
        id=media.id,
        user_id=media.user_id,
        media_type=media.media_type,
        canonical_sha256=media.canonical_sha256,
        captured_at=media.captured_at,
        width=media.width,
        height=media.height,
        duration_seconds=media.duration_seconds,
        copies_count=c_count,
        distinct_sources_count=s_count,
        protection_status=prot_status,
        has_thumbnail=has_thumb,
        is_live_photo=bool(getattr(media, "is_live_photo", 0)),
        live_video_media_id=getattr(media, "live_video_media_id", None),
        dhash=getattr(media, "dhash", None),
        latitude=getattr(media, "latitude", None),
        longitude=getattr(media, "longitude", None),
        place_name=getattr(media, "place_name", None),
        is_favorite=bool(getattr(media, "is_favorite", 0)),
        primary_filename=file_outs[0].filename if file_outs else None,
        primary_extension=file_outs[0].extension if file_outs else None,
        primary_size_bytes=file_outs[0].size_bytes if file_outs else None,
        created_at=media.created_at,
        files=file_outs,
        albums=media_albums,
        tags=media_tags
    )

def toggle_media_favorite(db: Session, user_id: str, media_id: str) -> bool:
    media = db.query(Media).filter(Media.id == media_id, Media.user_id == user_id).first()
    if not media:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media non trovato")
    curr = getattr(media, "is_favorite", 0) or 0
    new_fav = 0 if curr == 1 else 1
    media.is_favorite = new_fav
    db.commit()
    return bool(new_fav)


def batch_set_favorite(db: Session, user_id: str, media_ids: List[str], is_favorite: bool) -> int:
    fav_val = 1 if is_favorite else 0
    updated = db.query(Media).filter(
        Media.user_id == user_id,
        Media.id.in_(media_ids)
    ).update({Media.is_favorite: fav_val}, synchronize_session=False)
    db.commit()
    return updated


def get_timeline_buckets(db: Session, user_id: str) -> List[TimelineBucketOut]:
    live_video_subq = db.query(Media.live_video_media_id).filter(
        Media.user_id == user_id,
        Media.live_video_media_id.isnot(None)
    )
    month_expr = func.strftime('%Y-%m', func.coalesce(Media.captured_at, Media.created_at)).label("month_key")
    rows = db.query(
        month_expr,
        func.count(Media.id).label("c")
    ).filter(
        Media.user_id == user_id,
        ~Media.id.in_(live_video_subq)
    )\
     .group_by("month_key")\
     .order_by(desc("month_key")).all()

    buckets = []
    for m_key, count in rows:
        if not m_key:
            continue
        try:
            parts = m_key.split("-")
            year = int(parts[0])
            month = int(parts[1])
        except (ValueError, IndexError):
            continue
        buckets.append(TimelineBucketOut(
            month_key=m_key,
            year=year,
            month=month,
            count=count
        ))
    return buckets

def get_map_media(
    db: Session,
    user_id: str,
    lat_min: Optional[float] = None,
    lat_max: Optional[float] = None,
    lon_min: Optional[float] = None,
    lon_max: Optional[float] = None,
    limit: Optional[int] = None,
) -> List[MapMediaOut]:
    q = db.query(
        Media,
        func.count(Thumbnail.id).label("thumb_count"),
        func.min(File.filename).label("primary_filename")
    ).outerjoin(Thumbnail, Media.id == Thumbnail.media_id)\
     .outerjoin(File, Media.id == File.media_id)\
     .filter(
         Media.user_id == user_id,
         Media.latitude.isnot(None),
         Media.longitude.isnot(None)
     )
    if lat_min is not None:
        q = q.filter(Media.latitude >= lat_min)
    if lat_max is not None:
        q = q.filter(Media.latitude <= lat_max)
    if lon_min is not None:
        q = q.filter(Media.longitude >= lon_min)
    if lon_max is not None:
        q = q.filter(Media.longitude <= lon_max)

    q = q.group_by(Media.id).order_by(desc(Media.captured_at))
    if limit is not None and limit > 0:
        q = q.limit(limit)
    rows = q.all()

    results = []
    for media, thumb_count, p_filename in rows:
        results.append(MapMediaOut(
            id=media.id,
            latitude=float(media.latitude),
            longitude=float(media.longitude),
            primary_filename=p_filename,
            captured_at=media.captured_at,
            has_thumbnail=thumb_count > 0,
            media_type=media.media_type,
            place_name=getattr(media, "place_name", None)
        ))
    return results

def list_duplicate_groups(
    db: Session,
    user_id: str,
    offset: int = 0,
    limit: int = 50,
    mode: str = "all",
    sort_by: str = "size_desc"
) -> List[DuplicateGroupOut]:
    subq_builder = db.query(
        File.media_id,
        func.count(File.id).label("c"),
        func.count(func.distinct(File.source_id)).label("s"),
        func.max(File.size_bytes).label("file_size"),
        (func.max(File.size_bytes) * (func.count(File.id) - func.count(func.distinct(File.source_id)))).label("wasted_size")
    ).filter(File.availability_status.notin_(INACTIVE_FILE_STATUSES))\
     .group_by(File.media_id)

    if mode == "intra_source":
        subquery = subq_builder.having(func.count(File.id) > func.count(func.distinct(File.source_id))).subquery()
    elif mode == "multi_source":
        subquery = subq_builder.having(and_(
            func.count(func.distinct(File.source_id)) >= 2,
            func.count(File.id) == func.count(func.distinct(File.source_id))
        )).subquery()
    else:  # "all"
        subquery = subq_builder.having(func.count(File.id) > 1).subquery()

    query = db.query(Media).join(subquery, Media.id == subquery.c.media_id)\
             .filter(Media.user_id == user_id)

    if sort_by == "size_desc":
        query = query.order_by(desc(subquery.c.file_size), desc(Media.created_at))
    elif sort_by == "size_asc":
        query = query.order_by(asc(subquery.c.file_size), desc(Media.created_at))
    elif sort_by == "wasted_desc":
        query = query.order_by(desc(subquery.c.wasted_size), desc(subquery.c.file_size), desc(Media.created_at))
    elif sort_by == "copies_desc":
        query = query.order_by(desc(subquery.c.c), desc(subquery.c.file_size), desc(Media.created_at))
    elif sort_by == "oldest":
        query = query.order_by(asc(Media.created_at))
    elif sort_by == "newest":
        query = query.order_by(desc(Media.created_at))
    else:
        query = query.order_by(desc(subquery.c.file_size), desc(Media.created_at))

    rows = query.offset(offset).limit(limit).all()

    if not rows:
        return []

    page_media_ids = [m.id for m in rows]

    # Bulk query 1: All files for these media
    files_with_sources = db.query(File, Source).join(Source, File.source_id == Source.id)\
                           .filter(File.media_id.in_(page_media_ids), File.availability_status.notin_(INACTIVE_FILE_STATUSES)).all()

    files_by_media: Dict[str, List[FileOut]] = {mid: [] for mid in page_media_ids}
    total_sizes_by_media: Dict[str, int] = {mid: 0 for mid in page_media_ids}

    for f, s in files_with_sources:
        files_by_media[f.media_id].append(FileOut(
            id=f.id,
            media_id=f.media_id,
            source_id=f.source_id,
            source_name=s.name,
            source_status=s.status,
            filename=f.filename,
            relative_path=f.relative_path,
            extension=f.extension,
            mime_type=f.mime_type,
            size_bytes=f.size_bytes,
            captured_at=f.captured_at,
            width=f.width,
            height=f.height,
            duration_seconds=f.duration_seconds,
            sha256=f.sha256,
            availability_status=f.availability_status,
            trash_relative_path=f.trash_relative_path,
            trashed_at=f.trashed_at,
            metadata_json=f.metadata_json,
            first_indexed_at=f.first_indexed_at,
            last_seen_at=f.last_seen_at
        ))
        total_sizes_by_media[f.media_id] += f.size_bytes

    # Bulk query 2: Thumbnail presence
    thumbs = db.query(Thumbnail.media_id).filter(Thumbnail.media_id.in_(page_media_ids)).all()
    thumb_media_ids = {t[0] for t in thumbs}

    results = []
    for media in rows:
        file_outs = files_by_media.get(media.id, [])
        total_size = total_sizes_by_media.get(media.id, 0)
        c_count = len(file_outs)
        s_count = len({f.source_id for f in file_outs})
        single_size = max((f.size_bytes for f in file_outs), default=0)
        intra_wasted = single_size * max(0, c_count - s_count)
        multi_backup = single_size * max(0, s_count - 1)

        if s_count >= 2 and c_count == s_count:
            red_type = "healthy_multi_source"
        elif s_count == 1 and c_count > 1:
            red_type = "intra_source_duplicate"
        else:
            red_type = "mixed"

        results.append(DuplicateGroupOut(
            media_id=media.id,
            canonical_sha256=media.canonical_sha256,
            copies_count=c_count,
            distinct_sources_count=s_count,
            redundancy_type=red_type,
            intra_source_wasted_bytes=intra_wasted,
            multi_source_backup_bytes=multi_backup,
            total_size_bytes=total_size,
            media_type=media.media_type,
            has_thumbnail=media.id in thumb_media_ids,
            files=file_outs
        ))

    return results

def get_duplicates_summary(db: Session, user_id: str) -> Dict[str, Any]:
    from sqlalchemy import case
    subq = db.query(
        Media.id.label("media_id"),
        Media.is_favorite.label("is_favorite"),
        func.count(File.id).label("copies"),
        func.count(func.distinct(File.source_id)).label("sources"),
        func.coalesce(func.max(File.size_bytes), 0).label("max_size")
    ).join(File, Media.id == File.media_id)\
     .filter(Media.user_id == user_id, File.availability_status.notin_(INACTIVE_FILE_STATUSES))\
     .group_by(Media.id, Media.is_favorite).subquery()

    agg = db.query(
        func.count(subq.c.media_id).label("total_active"),
        func.coalesce(func.sum(case((subq.c.copies > 1, 1), else_=0)), 0).label("total_groups"),
        func.coalesce(func.sum(case((subq.c.copies > 1, subq.c.copies - 1), else_=0)), 0).label("total_redundant_copies"),
        func.coalesce(func.sum(case((subq.c.copies > 1, subq.c.max_size * (subq.c.copies - 1)), else_=0)), 0).label("total_recoverable_bytes"),
        func.coalesce(func.sum(case((subq.c.copies > subq.c.sources, 1), else_=0)), 0).label("intra_source_groups"),
        func.coalesce(func.sum(case((subq.c.copies > subq.c.sources, subq.c.max_size * (subq.c.copies - subq.c.sources)), else_=0)), 0).label("intra_wasted_bytes"),
        func.coalesce(func.sum(case((subq.c.sources >= 2, 1), else_=0)), 0).label("protected_count"),
        func.coalesce(func.sum(case((subq.c.sources >= 2, subq.c.max_size * (subq.c.sources - 1)), else_=0)), 0).label("multi_backup_bytes"),
        func.coalesce(func.sum(case(((subq.c.sources >= 2) & (subq.c.copies == subq.c.sources), 1), else_=0)), 0).label("healthy_multi_source_groups"),
        func.coalesce(func.sum(case(((subq.c.sources < 2) & (subq.c.copies <= 1), 1), else_=0)), 0).label("unprotected_count"),
        func.coalesce(func.sum(case(((subq.c.sources < 2) & (subq.c.copies <= 1) & (subq.c.is_favorite == 1), 1), else_=0)), 0).label("unprotected_fav_count"),
    ).one()

    total_active = int(agg.total_active or 0)
    protected_count = int(agg.protected_count or 0)
    coverage_pct = round((protected_count / total_active * 100), 1) if total_active > 0 else 0.0

    return {
        "total_groups": int(agg.total_groups or 0),
        "intra_source_groups": int(agg.intra_source_groups or 0),
        "healthy_multi_source_groups": int(agg.healthy_multi_source_groups or 0),
        "unprotected_media_count": int(agg.unprotected_count or 0),
        "unprotected_favorites_count": int(agg.unprotected_fav_count or 0),
        "protected_media_count": protected_count,
        "protection_coverage_pct": coverage_pct,
        "intra_source_wasted_bytes": int(agg.intra_wasted_bytes or 0),
        "multi_source_backup_bytes": int(agg.multi_backup_bytes or 0),
        "total_redundant_copies": int(agg.total_redundant_copies or 0),
        "total_recoverable_bytes": int(agg.total_recoverable_bytes or 0),
    }

def compute_backup_gap(
    db: Session,
    user_id: str,
    primary_source_id: str,
    backup_source_id: str,
    only_favorites: bool = False
) -> Dict[str, Any]:
    # 1. Ownership check
    get_source_by_id(db, user_id, primary_source_id)
    get_source_by_id(db, user_id, backup_source_id)

    # 2. Get active media on primary source
    prim_query = db.query(
        Media,
        File
    ).join(File, Media.id == File.media_id)\
     .filter(
         Media.user_id == user_id,
         File.source_id == primary_source_id,
         File.availability_status.notin_(INACTIVE_FILE_STATUSES)
     )

    if only_favorites:
        prim_query = prim_query.filter(Media.is_favorite == 1)

    primary_records = prim_query.order_by(desc(Media.captured_at), desc(Media.created_at)).all()

    # Deduplicate primary media by media.id (keep first physical file found on primary)
    primary_media_map: Dict[str, tuple] = {}
    for media, f in primary_records:
        if media.id not in primary_media_map:
            primary_media_map[media.id] = (media, f)

    total_primary = len(primary_media_map)

    # 3. Get all active media ids on backup source
    backup_rows = db.query(File.media_id)\
                    .join(Media, File.media_id == Media.id)\
                    .filter(
                        Media.user_id == user_id,
                        File.source_id == backup_source_id,
                        File.availability_status.notin_(INACTIVE_FILE_STATUSES)
                    ).distinct().all()
    backed_up_media_ids = {r[0] for r in backup_rows}

    # Thumbnail presence lookup for primary media (chunked to stay below SQLite bind limit)
    from app.core.path_security import chunked
    primary_ids = list(primary_media_map.keys())
    thumb_set = set()
    for id_chunk in chunked(primary_ids, 900):
        for (mid,) in db.query(Thumbnail.media_id).filter(Thumbnail.media_id.in_(id_chunk)).all():
            thumb_set.add(mid)

    # 4. Construct missing items list
    missing_items = []
    backed_up_count = 0

    for m_id, (media, primary_file) in primary_media_map.items():
        if m_id in backed_up_media_ids:
            backed_up_count += 1
        else:
            missing_items.append({
                "media_id": media.id,
                "canonical_sha256": media.canonical_sha256,
                "filename": primary_file.filename,
                "relative_path": primary_file.relative_path,
                "size_bytes": primary_file.size_bytes,
                "captured_at": media.captured_at.isoformat() if media.captured_at else None,
                "is_favorite": bool(media.is_favorite),
                "has_thumbnail": media.id in thumb_set,
                "media_type": media.media_type
            })

    coverage_pct = round(backed_up_count / total_primary * 100, 1) if total_primary > 0 else 100.0

    return {
        "primary_source_id": primary_source_id,
        "backup_source_id": backup_source_id,
        "total_primary_media": total_primary,
        "backed_up_media": backed_up_count,
        "missing_on_backup_count": len(missing_items),
        "missing_on_backup_bytes": sum(x["size_bytes"] for x in missing_items),
        "coverage_pct": coverage_pct,
        "missing_items": missing_items
    }

_DASHBOARD_CACHE: Dict[str, tuple] = {}
_DASHBOARD_CACHE_LOCK = threading.Lock()
_DASHBOARD_CACHE_TTL_SEC = 60.0


def invalidate_dashboard_cache(user_id: Optional[str] = None) -> None:
    with _DASHBOARD_CACHE_LOCK:
        if user_id:
            _DASHBOARD_CACHE.pop(user_id, None)
        else:
            _DASHBOARD_CACHE.clear()


def get_dashboard_stats(db: Session, user_id: str, force_refresh: bool = False) -> Dict[str, Any]:
    now_ts = time.monotonic()
    if not force_refresh:
        with _DASHBOARD_CACHE_LOCK:
            cached = _DASHBOARD_CACHE.get(user_id)
            if cached and (now_ts - cached[0]) < _DASHBOARD_CACHE_TTL_SEC:
                return cached[1]

    # 1. Active media aggregate in one pass using uncorrelated IN subquery
    active_media_sq = (
        db.query(File.media_id.label("media_id"))
        .join(Media, File.media_id == Media.id)
        .filter(Media.user_id == user_id, File.availability_status.notin_(INACTIVE_FILE_STATUSES))
        .distinct()
        .subquery()
    )

    from sqlalchemy import case
    media_agg = (
        db.query(
            func.coalesce(func.sum(case((Media.media_type == "image", 1), else_=0)), 0).label("photos"),
            func.coalesce(func.sum(case((Media.media_type == "video", 1), else_=0)), 0).label("videos"),
            func.coalesce(func.sum(case((Media.latitude.isnot(None), 1), else_=0)), 0).label("geotagged"),
            func.coalesce(func.sum(case((Media.is_favorite == True, 1), else_=0)), 0).label("favorites"),
            func.coalesce(func.sum(case((Media.is_live_photo == True, 1), else_=0)), 0).label("live_photos"),
            func.coalesce(func.sum(case((Thumbnail.id.is_(None), 1), else_=0)), 0).label("missing_thumbs"),
        )
        .join(active_media_sq, Media.id == active_media_sq.c.media_id)
        .outerjoin(Thumbnail, Thumbnail.media_id == Media.id)
        .first()
    )

    total_photos = int(media_agg.photos or 0) if media_agg else 0
    total_videos = int(media_agg.videos or 0) if media_agg else 0
    geotagged_count = int(media_agg.geotagged or 0) if media_agg else 0
    favorites_count = int(media_agg.favorites or 0) if media_agg else 0
    live_photos_count = int(media_agg.live_photos or 0) if media_agg else 0
    missing_thumbnails_count = int(media_agg.missing_thumbs or 0) if media_agg else 0

    # 2. Storage & file totals grouped by source in a single pass
    raw_exts = RAW_EXTENSIONS | {f".{ext}" for ext in RAW_EXTENSIONS}
    user_sources = db.query(Source).filter(Source.user_id == user_id).all()
    total_sources = len(user_sources)

    file_agg_rows = (
        db.query(
            File.source_id.label("source_id"),
            func.count(File.id).label("file_count"),
            func.coalesce(func.sum(File.size_bytes), 0).label("total_bytes"),
        )
        .join(Media, File.media_id == Media.id)
        .filter(Media.user_id == user_id, File.availability_status.notin_(INACTIVE_FILE_STATUSES))
        .group_by(File.source_id)
        .all()
    )
    file_agg_map = {r.source_id: (int(r.file_count or 0), int(r.total_bytes or 0)) for r in file_agg_rows}

    total_physical_copies = sum(v[0] for v in file_agg_map.values())
    total_bytes = sum(v[1] for v in file_agg_map.values())
    total_unique_media = total_photos + total_videos
    duplicate_copies = max(0, total_physical_copies - total_unique_media)

    storage_by_source = []
    for src in user_sources:
        fc, tb = file_agg_map.get(src.id, (0, 0))
        storage_by_source.append({
            "source_id": src.id,
            "source_name": src.name,
            "status": src.status,
            "file_count": fc,
            "total_bytes": tb,
        })
    storage_by_source.sort(key=lambda s: s["total_bytes"], reverse=True)

    # 3. RAW & missing counts
    raw_count = (
        db.query(func.count(func.distinct(File.media_id)))
        .join(Media, File.media_id == Media.id)
        .filter(
            Media.user_id == user_id,
            File.availability_status.notin_(INACTIVE_FILE_STATUSES),
            func.lower(File.extension).in_(raw_exts),
        )
        .scalar()
        or 0
    )

    missing_files_count = (
        db.query(func.count(File.id))
        .join(Media, File.media_id == Media.id)
        .filter(Media.user_id == user_id, File.availability_status == "missing")
        .scalar()
        or 0
    )
    missing_media_count = (
        db.query(func.count(func.distinct(File.media_id)))
        .join(Media, File.media_id == Media.id)
        .filter(
            Media.user_id == user_id,
            File.availability_status == "missing",
            ~File.media_id.in_(db.query(active_media_sq.c.media_id)),
        )
        .scalar()
        or 0
    )

    dup_summary = get_duplicates_summary(db, user_id)
    recoverable_duplicate_bytes = dup_summary.get("total_recoverable_bytes", 0)

    result = {
        "total_photos": total_photos,
        "total_videos": total_videos,
        "total_sources": total_sources,
        "total_physical_copies": total_physical_copies,
        "duplicate_copies": duplicate_copies,
        "total_bytes_indexed": total_bytes,
        "missing_thumbnails_count": missing_thumbnails_count,
        "missing_media_count": missing_media_count,
        "missing_files_count": missing_files_count,
        "geotagged_count": geotagged_count,
        "favorites_count": favorites_count,
        "raw_count": raw_count,
        "live_photos_count": live_photos_count,
        "recoverable_duplicate_bytes": recoverable_duplicate_bytes,
        "protection_coverage_pct": dup_summary.get("protection_coverage_pct", 0.0),
        "protected_media_count": dup_summary.get("protected_media_count", 0),
        "unprotected_media_count": dup_summary.get("unprotected_media_count", 0),
        "intra_source_wasted_bytes": dup_summary.get("intra_source_wasted_bytes", 0),
        "multi_source_backup_bytes": dup_summary.get("multi_source_backup_bytes", 0),
        "storage_by_source": storage_by_source,
    }
    with _DASHBOARD_CACHE_LOCK:
        _DASHBOARD_CACHE[user_id] = (time.monotonic(), result)
    return result
