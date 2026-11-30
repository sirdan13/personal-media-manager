import json
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.models.entities import BackupPlan, BackupPlanItem, File, Media, Source
from app.services.media_service import INACTIVE_FILE_STATUSES, compute_protection_status, list_user_media
from app.services.source_service import backup_copy_to_source, resolve_backup_dest_rel


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _is_source_online(source: Optional[Source]) -> bool:
    return bool(source and source.root_path and os.path.exists(source.root_path))


def _chunked(items: List[str], size: int = 900) -> List[List[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def _resolve_media_ids_from_filters(
    db: Session,
    user_id: str,
    filter_params: Dict[str, Any],
) -> List[str]:
    media_list = list_user_media(
        db=db,
        user_id=user_id,
        limit=100000,
        include_total=False,
        media_type=filter_params.get("media_type"),
        source_id=filter_params.get("source_id"),
        exclude_source_id=filter_params.get("exclude_source_id"),
        folder=filter_params.get("folder"),
        search=filter_params.get("search"),
        album_id=filter_params.get("album_id"),
        tag_id=filter_params.get("tag_id"),
        month_key=filter_params.get("month_key"),
        is_favorite=filter_params.get("is_favorite"),
        protection_status=filter_params.get("protection_status"),
        camera_make=filter_params.get("camera_make"),
        camera_makes=filter_params.get("camera_makes"),
        exclude_camera_makes=filter_params.get("exclude_camera_makes"),
        camera_model=filter_params.get("camera_model"),
        lens_model=filter_params.get("lens_model"),
        extension=filter_params.get("extension"),
        min_size_mb=filter_params.get("min_size_mb"),
        max_size_mb=filter_params.get("max_size_mb"),
        date_from=filter_params.get("date_from"),
        date_to=filter_params.get("date_to"),
        has_gps=filter_params.get("has_gps"),
        is_live_photo=filter_params.get("is_live_photo"),
        lat_min=filter_params.get("lat_min"),
        lat_max=filter_params.get("lat_max"),
        lon_min=filter_params.get("lon_min"),
        lon_max=filter_params.get("lon_max"),
        sort_by=filter_params.get("sort_by") or "date_desc",
    )
    return [m.id for m in media_list]


def _load_active_files_by_media(
    db: Session,
    media_ids: List[str],
) -> Dict[str, List[File]]:
    result: Dict[str, List[File]] = defaultdict(list)
    if not media_ids:
        return result
    for chunk in _chunked(list(dict.fromkeys(media_ids))):
        rows = (
            db.query(File)
            .filter(
                File.media_id.in_(chunk),
                File.availability_status.notin_(INACTIVE_FILE_STATUSES),
            )
            .all()
        )
        for f in rows:
            result[f.media_id].append(f)
    return result


def _load_media_map(db: Session, user_id: str, media_ids: List[str]) -> Dict[str, Media]:
    result: Dict[str, Media] = {}
    if not media_ids:
        return result
    for chunk in _chunked(list(dict.fromkeys(media_ids))):
        rows = (
            db.query(Media)
            .filter(Media.user_id == user_id, Media.id.in_(chunk))
            .all()
        )
        for m in rows:
            result[m.id] = m
    return result


def _reconcile_and_summarize_plans(
    db: Session,
    user_id: str,
    plans: List[BackupPlan],
) -> Tuple[List[Dict[str, Any]], Dict[str, List[BackupPlanItem]], Dict[str, List[File]], Dict[str, Media], Dict[str, Source], Dict[str, bool]]:
    sources = db.query(Source).filter(Source.user_id == user_id).all()
    sources_by_id = {s.id: s for s in sources}
    online_by_source_id = {s.id: _is_source_online(s) for s in sources}

    plan_ids = [p.id for p in plans]
    items_by_plan: Dict[str, List[BackupPlanItem]] = defaultdict(list)
    all_media_ids: List[str] = []

    if plan_ids:
        all_items = (
            db.query(BackupPlanItem)
            .filter(BackupPlanItem.plan_id.in_(plan_ids))
            .order_by(BackupPlanItem.created_at.asc())
            .all()
        )
        for it in all_items:
            items_by_plan[it.plan_id].append(it)
            all_media_ids.append(it.media_id)

    files_by_media = _load_active_files_by_media(db, all_media_ids)
    media_by_id = _load_media_map(db, user_id, all_media_ids)

    reconciled_any = False
    summaries: List[Dict[str, Any]] = []

    for plan in plans:
        plan_items = items_by_plan.get(plan.id, [])
        target_src = sources_by_id.get(plan.target_source_id) if plan.target_source_id else None
        target_online = _is_source_online(target_src)

        total_items = len(plan_items)
        completed_items = 0
        pending_items = 0
        error_items = 0
        ready_now_count = 0
        total_bytes = 0
        pending_bytes = 0
        needed_source_counts: Dict[str, int] = defaultdict(int)

        for it in plan_items:
            active_files = files_by_media.get(it.media_id, [])
            size_bytes = active_files[0].size_bytes if active_files and active_files[0].size_bytes else 0
            total_bytes += size_bytes

            active_source_ids: Set[str] = {f.source_id for f in active_files if f.source_id}

            if (
                it.status != "completed"
                and plan.target_source_id
                and plan.target_source_id in active_source_ids
            ):
                it.status = "completed"
                it.copied_at = it.copied_at or _utc_now()
                it.error_message = None
                reconciled_any = True

            if it.status == "completed":
                completed_items += 1
            else:
                pending_bytes += size_bytes
                if it.status == "error":
                    error_items += 1
                else:
                    pending_items += 1

                other_sources = [sid for sid in active_source_ids if sid != plan.target_source_id]
                for sid in other_sources:
                    needed_source_counts[sid] += 1

                has_online_source = any(online_by_source_id.get(sid, False) for sid in other_sources)
                if target_online and has_online_source:
                    ready_now_count += 1

        needed_sources = []
        for sid, cnt in sorted(needed_source_counts.items(), key=lambda kv: (-kv[1], kv[0])):
            src = sources_by_id.get(sid)
            needed_sources.append({
                "id": sid,
                "name": src.name if src else sid,
                "online": online_by_source_id.get(sid, False),
                "pending_count": cnt,
            })

        filter_snapshot = None
        if plan.filter_snapshot_json:
            try:
                filter_snapshot = json.loads(plan.filter_snapshot_json)
            except Exception:
                filter_snapshot = None

        summaries.append({
            "id": plan.id,
            "name": plan.name,
            "description": plan.description,
            "target_source_id": plan.target_source_id,
            "target_source_name": target_src.name if target_src else None,
            "target_online": target_online,
            "target_subfolder": plan.target_subfolder or "",
            "path_strategy": getattr(plan, "path_strategy", None) or "mirror_source",
            "path_pattern": getattr(plan, "path_pattern", None) or "",
            "filter_snapshot": filter_snapshot,
            "total_items": total_items,
            "completed_items": completed_items,
            "pending_items": pending_items,
            "error_items": error_items,
            "ready_now_count": ready_now_count,
            "total_bytes": total_bytes,
            "pending_bytes": pending_bytes,
            "needed_sources": needed_sources,
            "created_at": plan.created_at.isoformat() if plan.created_at else None,
            "updated_at": plan.updated_at.isoformat() if plan.updated_at else None,
        })

    if reconciled_any:
        db.commit()

    return summaries, items_by_plan, files_by_media, media_by_id, sources_by_id, online_by_source_id


def create_backup_plan(
    db: Session,
    user_id: str,
    name: str,
    target_source_id: str,
    target_subfolder: str = "",
    path_strategy: str = "mirror_source",
    path_pattern: str = "",
    description: Optional[str] = None,
    media_ids: Optional[List[str]] = None,
    filter_params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Il nome del piano di backup è obbligatorio.")

    target_src = (
        db.query(Source)
        .filter(Source.id == target_source_id, Source.user_id == user_id)
        .first()
    )
    if not target_src:
        raise ValueError("Disco di destinazione non trovato.")

    resolved_ids: List[str] = []
    if media_ids:
        unique_req = list(dict.fromkeys([mid for mid in media_ids if mid]))
        valid_ids: Set[str] = set()
        for chunk in _chunked(unique_req):
            rows = (
                db.query(Media.id)
                .filter(Media.user_id == user_id, Media.id.in_(chunk))
                .all()
            )
            valid_ids.update(r[0] for r in rows)
        resolved_ids = [mid for mid in unique_req if mid in valid_ids]
    elif filter_params is not None:
        resolved_ids = _resolve_media_ids_from_filters(db, user_id, filter_params)

    if not resolved_ids:
        raise ValueError("Nessun media valido da aggiungere al piano di backup.")

    plan = BackupPlan(
        user_id=user_id,
        name=clean_name,
        description=(description or "").strip() or None,
        target_source_id=target_src.id,
        target_subfolder=(target_subfolder or "").strip(),
        path_strategy=(path_strategy or "mirror_source").strip() or "mirror_source",
        path_pattern=(path_pattern or "").strip(),
        filter_snapshot_json=json.dumps(filter_params) if filter_params is not None else None,
    )
    db.add(plan)
    db.flush()

    for chunk in _chunked(resolved_ids, size=500):
        db.bulk_save_objects([
            BackupPlanItem(plan_id=plan.id, media_id=mid, status="pending")
            for mid in chunk
        ])

    db.commit()
    db.refresh(plan)

    summaries, _, _, _, _, _ = _reconcile_and_summarize_plans(db, user_id, [plan])
    return summaries[0]


def list_backup_plans(db: Session, user_id: str) -> List[Dict[str, Any]]:
    plans = (
        db.query(BackupPlan)
        .filter(BackupPlan.user_id == user_id)
        .order_by(BackupPlan.created_at.desc())
        .all()
    )
    summaries, _, _, _, _, _ = _reconcile_and_summarize_plans(db, user_id, plans)
    return summaries


def get_backup_plan_detail(
    db: Session,
    user_id: str,
    plan_id: str,
    status_filter: Optional[str] = None,
    ready_only: bool = False,
    sort_by: str = "date_desc",
    search: Optional[str] = None,
    offset: int = 0,
    limit: int = 200,
) -> Dict[str, Any]:
    plan = (
        db.query(BackupPlan)
        .filter(BackupPlan.id == plan_id, BackupPlan.user_id == user_id)
        .first()
    )
    if not plan:
        raise ValueError("Piano di backup non trovato.")

    summaries, items_by_plan, files_by_media, media_by_id, sources_by_id, online_by_source_id = (
        _reconcile_and_summarize_plans(db, user_id, [plan])
    )
    summary = summaries[0]
    target_online = summary["target_online"]

    enriched_items: List[Dict[str, Any]] = []
    for it in items_by_plan.get(plan.id, []):
        if status_filter and it.status != status_filter:
            continue

        media_obj = media_by_id.get(it.media_id)
        active_files = files_by_media.get(it.media_id, [])
        active_source_ids = list(dict.fromkeys([f.source_id for f in active_files if f.source_id]))

        source_names = [
            sources_by_id[sid].name if sid in sources_by_id else sid
            for sid in active_source_ids
        ]
        other_online_source_names = [
            sources_by_id[sid].name if sid in sources_by_id else sid
            for sid in active_source_ids
            if sid != plan.target_source_id and online_by_source_id.get(sid, False)
        ]

        is_ready_now = (
            it.status in ("pending", "error")
            and target_online
            and len(other_online_source_names) > 0
        )
        if ready_only and not is_ready_now:
            continue

        protection_status = compute_protection_status(len(active_files), len(active_source_ids))
        first_file = active_files[0] if active_files else None
        camera_make = None
        camera_model = None
        if first_file and first_file.metadata_json:
            try:
                meta = json.loads(first_file.metadata_json)
                camera_make = meta.get("Make") or meta.get("make")
                camera_model = meta.get("Model") or meta.get("model")
            except Exception:
                pass
        dest_relative_path = None
        if media_obj and first_file:
            dest_relative_path = resolve_backup_dest_rel(
                media=media_obj,
                src_file=first_file,
                target_subfolder=plan.target_subfolder or "",
                path_strategy=getattr(plan, "path_strategy", None) or "mirror_source",
                path_pattern=getattr(plan, "path_pattern", None) or "",
            )

        search_q = (search or "").strip().lower()
        filename_val = first_file.filename if first_file else it.media_id
        if search_q:
            hay = f"{filename_val} {dest_relative_path or ''}".lower()
            if search_q not in hay:
                continue

        enriched_items.append({
            "id": it.id,
            "media_id": it.media_id,
            "filename": filename_val,
            "media_type": media_obj.media_type if media_obj else "image",
            "size_bytes": first_file.size_bytes if first_file and first_file.size_bytes else 0,
            "taken_at": media_obj.captured_at.isoformat() if media_obj and media_obj.captured_at else None,
            "camera_make": camera_make,
            "camera_model": camera_model,
            "protection_status": protection_status,
            "status": it.status,
            "error_message": it.error_message,
            "copied_at": it.copied_at.isoformat() if it.copied_at else None,
            "is_ready_now": is_ready_now,
            "source_names": source_names,
            "online_source_names": other_online_source_names,
            "has_thumbnail": bool(media_obj and media_obj.thumbnail),
            "dest_relative_path": dest_relative_path,
        })

    if sort_by == "size_desc":
        enriched_items.sort(key=lambda x: -(x["size_bytes"] or 0))
    elif sort_by == "size_asc":
        enriched_items.sort(key=lambda x: (x["size_bytes"] or 0))
    elif sort_by == "name_asc":
        enriched_items.sort(key=lambda x: (x["filename"] or "").lower())
    elif sort_by == "name_desc":
        enriched_items.sort(key=lambda x: (x["filename"] or "").lower(), reverse=True)
    elif sort_by == "date_asc":
        enriched_items.sort(key=lambda x: (x["taken_at"] is None, x["taken_at"] or ""))
    else:  # date_desc
        enriched_items.sort(key=lambda x: (x["taken_at"] is not None, x["taken_at"] or ""), reverse=True)

    total_filtered = len(enriched_items)
    sliced = enriched_items[max(0, offset) : max(0, offset) + max(1, limit)]

    return {
        "plan": summary,
        "items": sliced,
        "total_filtered_items": total_filtered,
    }


def add_items_to_backup_plan(
    db: Session,
    user_id: str,
    plan_id: str,
    media_ids: Optional[List[str]] = None,
    filter_params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    plan = (
        db.query(BackupPlan)
        .filter(BackupPlan.id == plan_id, BackupPlan.user_id == user_id)
        .first()
    )
    if not plan:
        raise ValueError("Piano di backup non trovato.")

    resolved_ids: List[str] = []
    if media_ids:
        unique_req = list(dict.fromkeys([mid for mid in media_ids if mid]))
        valid_ids: Set[str] = set()
        for chunk in _chunked(unique_req):
            rows = (
                db.query(Media.id)
                .filter(Media.user_id == user_id, Media.id.in_(chunk))
                .all()
            )
            valid_ids.update(r[0] for r in rows)
        resolved_ids = [mid for mid in unique_req if mid in valid_ids]
    elif filter_params is not None:
        resolved_ids = _resolve_media_ids_from_filters(db, user_id, filter_params)

    existing_ids: Set[str] = {
        r[0]
        for r in db.query(BackupPlanItem.media_id)
        .filter(BackupPlanItem.plan_id == plan.id)
        .all()
    }
    to_add = [mid for mid in resolved_ids if mid not in existing_ids]

    for chunk in _chunked(to_add, size=500):
        db.bulk_save_objects([
            BackupPlanItem(plan_id=plan.id, media_id=mid, status="pending")
            for mid in chunk
        ])

    plan.updated_at = _utc_now()
    db.commit()

    summaries, _, _, _, _, _ = _reconcile_and_summarize_plans(db, user_id, [plan])
    return {
        "added_count": len(to_add),
        "already_present_count": len(resolved_ids) - len(to_add),
        "plan": summaries[0],
    }


def remove_item_from_backup_plan(
    db: Session,
    user_id: str,
    plan_id: str,
    item_id: str,
) -> Dict[str, Any]:
    plan = (
        db.query(BackupPlan)
        .filter(BackupPlan.id == plan_id, BackupPlan.user_id == user_id)
        .first()
    )
    if not plan:
        raise ValueError("Piano di backup non trovato.")

    item = (
        db.query(BackupPlanItem)
        .filter(BackupPlanItem.id == item_id, BackupPlanItem.plan_id == plan.id)
        .first()
    )
    if not item:
        raise ValueError("Elemento del piano non trovato.")

    db.delete(item)
    plan.updated_at = _utc_now()
    db.commit()
    return {"deleted": True, "item_id": item_id}


def delete_backup_plan(db: Session, user_id: str, plan_id: str) -> Dict[str, Any]:
    plan = (
        db.query(BackupPlan)
        .filter(BackupPlan.id == plan_id, BackupPlan.user_id == user_id)
        .first()
    )
    if not plan:
        raise ValueError("Piano di backup non trovato.")

    db.delete(plan)
    db.commit()
    return {"deleted": True, "plan_id": plan_id}


def execute_backup_plan(
    db: Session,
    user_id: str,
    plan_id: str,
    item_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    plan = (
        db.query(BackupPlan)
        .filter(BackupPlan.id == plan_id, BackupPlan.user_id == user_id)
        .first()
    )
    if not plan:
        raise ValueError("Piano di backup non trovato.")
    if not plan.target_source_id:
        raise ValueError("Il disco di destinazione associato al piano non esiste più.")

    summaries, items_by_plan, files_by_media, _, _, online_by_source_id = (
        _reconcile_and_summarize_plans(db, user_id, [plan])
    )
    summary = summaries[0]
    if not summary["target_online"]:
        raise ValueError(
            f"Il disco di destinazione ({summary['target_source_name'] or plan.target_source_id}) è offline. Collegalo prima di avviare la copia."
        )

    plan_items = items_by_plan.get(plan.id, [])
    item_id_filter = set(item_ids) if item_ids else None

    candidate_items = [
        it
        for it in plan_items
        if it.status != "completed"
        and (item_id_filter is None or it.id in item_id_filter)
    ]

    ready_items: List[BackupPlanItem] = []
    skipped_offline_count = 0
    for it in candidate_items:
        active_files = files_by_media.get(it.media_id, [])
        has_online_source = any(
            f.source_id != plan.target_source_id and online_by_source_id.get(f.source_id, False)
            for f in active_files
            if f.source_id
        )
        if has_online_source:
            ready_items.append(it)
        else:
            skipped_offline_count += 1

    if not ready_items:
        return {
            "copied_count": 0,
            "skipped_count": 0,
            "skipped_offline_count": skipped_offline_count,
            "copied_bytes": 0,
            "errors": [],
            "plan": summary,
        }

    ready_media_ids = [it.media_id for it in ready_items]
    copy_result = backup_copy_to_source(
        db=db,
        user_id=user_id,
        media_ids=ready_media_ids,
        target_source_id=plan.target_source_id,
        target_subfolder=plan.target_subfolder or "",
        path_strategy=getattr(plan, "path_strategy", None) or "mirror_source",
        path_pattern=getattr(plan, "path_pattern", None) or "",
    )

    copied_media_ids = {
        c.get("media_id") for c in copy_result.get("copied_items", []) if c.get("media_id")
    }
    errors_by_media_id: Dict[str, str] = {}
    for err in copy_result.get("errors", []):
        if isinstance(err, dict) and err.get("media_id"):
            errors_by_media_id[err["media_id"]] = err.get("error") or "Errore durante la copia"

    # Re-check active files for copied/skipped items
    refreshed_files = _load_active_files_by_media(db, ready_media_ids)
    now = _utc_now()
    for it in ready_items:
        on_target = any(
            f.source_id == plan.target_source_id for f in refreshed_files.get(it.media_id, [])
        )
        if it.media_id in copied_media_ids or on_target:
            it.status = "completed"
            it.copied_at = now
            it.error_message = None
        elif it.media_id in errors_by_media_id:
            it.status = "error"
            it.error_message = errors_by_media_id[it.media_id]

    plan.updated_at = now
    db.commit()

    updated_summaries, _, _, _, _, _ = _reconcile_and_summarize_plans(db, user_id, [plan])
    return {
        "copied_count": copy_result.get("copied_count", 0),
        "skipped_count": copy_result.get("skipped_count", 0),
        "skipped_offline_count": skipped_offline_count,
        "copied_bytes": copy_result.get("copied_bytes", 0),
        "errors": copy_result.get("errors", []),
        "plan": updated_summaries[0],
    }


def update_backup_plan(
    db: Session,
    user_id: str,
    plan_id: str,
    name: Optional[str] = None,
    target_source_id: Optional[str] = None,
    target_subfolder: Optional[str] = None,
    path_strategy: Optional[str] = None,
    path_pattern: Optional[str] = None,
) -> Dict[str, Any]:
    plan = (
        db.query(BackupPlan)
        .filter(BackupPlan.id == plan_id, BackupPlan.user_id == user_id)
        .first()
    )
    if not plan:
        raise ValueError("Piano di backup non trovato.")

    if name is not None and name.strip():
        plan.name = name.strip()
    if target_source_id is not None and target_source_id != plan.target_source_id:
        new_src = (
            db.query(Source)
            .filter(Source.id == target_source_id, Source.user_id == user_id)
            .first()
        )
        if not new_src:
            raise ValueError("Disco di destinazione non trovato.")
        plan.target_source_id = new_src.id
        # Reset item statuses so reconciliation re-evaluates against the new target disk
        db.query(BackupPlanItem).filter(BackupPlanItem.plan_id == plan.id).update(
            {"status": "pending", "copied_at": None, "error_message": None},
            synchronize_session=False,
        )
    if target_subfolder is not None:
        plan.target_subfolder = target_subfolder.strip()
    if path_strategy is not None and path_strategy in ("mirror_source", "pattern"):
        plan.path_strategy = path_strategy
    if path_pattern is not None:
        plan.path_pattern = path_pattern.strip()

    plan.updated_at = _utc_now()
    db.commit()
    db.refresh(plan)
    summaries, _, _, _, _, _ = _reconcile_and_summarize_plans(db, user_id, [plan])
    return summaries[0]


def remove_items_from_backup_plan(
    db: Session,
    user_id: str,
    plan_id: str,
    item_ids: List[str],
) -> Dict[str, Any]:
    plan = (
        db.query(BackupPlan)
        .filter(BackupPlan.id == plan_id, BackupPlan.user_id == user_id)
        .first()
    )
    if not plan:
        raise ValueError("Piano di backup non trovato.")
    clean_ids = [i for i in dict.fromkeys(item_ids or []) if i]
    if not clean_ids:
        return {"deleted_count": 0}
    deleted = 0
    for chunk in _chunked(clean_ids):
        deleted += (
            db.query(BackupPlanItem)
            .filter(BackupPlanItem.plan_id == plan.id, BackupPlanItem.id.in_(chunk))
            .delete(synchronize_session=False)
        )
    plan.updated_at = _utc_now()
    db.commit()
    return {"deleted_count": deleted}


_RE_YYYY_MM = re.compile(r"^((?:19|20)\d{2})-(0[1-9]|1[0-2])$")
_RE_YYYY = re.compile(r"^((?:19|20)\d{2})$")
_RE_MM = re.compile(r"^(0[1-9]|1[0-2])$")
_RE_YYYY_MM_DD = re.compile(r"^((?:19|20)\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")


def suggest_destination_convention(
    db: Session,
    user_id: str,
    target_source_id: str,
    media_ids: Optional[List[str]] = None,
    filter_params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Analyzes existing indexed paths on target_source_id using heuristics to detect
    folder naming conventions (e.g. 'DL iPhone/YYYY-MM/file') and builds live
    destination path previews for sample media.
    """
    target_src = (
        db.query(Source)
        .filter(Source.id == target_source_id, Source.user_id == user_id)
        .first()
    )
    if not target_src:
        raise ValueError("Disco di destinazione non trovato.")

    rows = (
        db.query(File.relative_path)
        .filter(
            File.source_id == target_source_id,
            File.availability_status.notin_(INACTIVE_FILE_STATUSES),
        )
        .limit(50000)
        .all()
    )

    total_files = len(rows)
    combo_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    combo_samples: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    max_year = 0

    for (rel_path,) in rows:
        norm = (rel_path or "").replace("\\", "/").strip("/")
        parts = norm.split("/")
        if len(parts) < 2:
            continue
        dirs = parts[:-1]

        matched_key: Optional[Tuple[str, str]] = None
        for idx, seg in enumerate(dirs):
            m_ym = _RE_YYYY_MM.match(seg)
            if m_ym:
                yr = int(m_ym.group(1))
                max_year = max(max_year, yr)
                # Check if previous dir is YYYY (e.g. 2024/2024-03)
                if idx > 0 and _RE_YYYY.match(dirs[idx - 1]):
                    prefix = "/".join(dirs[: idx - 1])
                    matched_key = (prefix, "{yyyy}/{yyyy-mm}/{filename}")
                else:
                    prefix = "/".join(dirs[:idx])
                    matched_key = (prefix, "{yyyy-mm}/{filename}")
                break

            m_ymd = _RE_YYYY_MM_DD.match(seg)
            if m_ymd:
                yr = int(m_ymd.group(1))
                max_year = max(max_year, yr)
                prefix = "/".join(dirs[:idx])
                matched_key = (prefix, "{yyyy}-{mm}-{dd}/{filename}")
                break

            m_y = _RE_YYYY.match(seg)
            if m_y:
                yr = int(m_y.group(1))
                max_year = max(max_year, yr)
                if idx + 1 < len(dirs) and _RE_MM.match(dirs[idx + 1]):
                    prefix = "/".join(dirs[:idx])
                    matched_key = (prefix, "{yyyy}/{mm}/{filename}")
                elif idx + 1 < len(dirs) and _RE_YYYY_MM.match(dirs[idx + 1]):
                    prefix = "/".join(dirs[:idx])
                    matched_key = (prefix, "{yyyy}/{yyyy-mm}/{filename}")
                else:
                    prefix = "/".join(dirs[:idx])
                    matched_key = (prefix, "{yyyy}/{filename}")
                break

        if matched_key:
            combo_counts[matched_key] += 1
            if len(combo_samples[matched_key]) < 3:
                combo_samples[matched_key].append(norm)

    if combo_counts:
        sorted_combos = sorted(combo_counts.items(), key=lambda kv: (-kv[1], kv[0][0]))
        (top_prefix, top_pattern), top_count = sorted_combos[0]
        confidence = round(top_count / max(1, total_files), 2)
        recommended_strategy = "pattern"
        recommended_subfolder = top_prefix
        recommended_pattern = top_pattern
        prefix_label = f"{top_prefix}/" if top_prefix else ""
        pattern_label = top_pattern.replace("/{filename}", "").replace("{filename}", "")
        year_note = f" (fino al {max_year})" if max_year else ""
        reason = (
            f"Su {target_src.name}, {top_count:,} file su {total_files:,} seguono la struttura "
            f"'{prefix_label}{pattern_label}'{year_note}."
        )
        sample_existing_paths = combo_samples[(top_prefix, top_pattern)]
        detected_patterns = [
            {
                "subfolder": pref,
                "pattern": pat,
                "count": cnt,
            }
            for (pref, pat), cnt in sorted_combos[:5]
        ]
    else:
        recommended_strategy = "mirror_source"
        recommended_subfolder = ""
        recommended_pattern = "{yyyy-mm}/{filename}"
        confidence = 0.0
        reason = (
            f"Nessuna convenzione per data rilevata su {target_src.name} ({total_files:,} file indicizzati). "
            "Puoi mantenere la struttura originale o scegliere un modello (es. {yyyy-mm})."
        )
        sample_existing_paths = [r[0] for r in rows[:3]]
        detected_patterns = []

    # Build live preview examples for up to 3 media items
    preview_ids: List[str] = []
    if media_ids:
        preview_ids = media_ids[:3]
    elif filter_params is not None:
        # Take a tiny slice using list_user_media
        sample_media = list_user_media(
            db=db,
            user_id=user_id,
            limit=3,
            include_total=False,
            media_type=filter_params.get("media_type"),
            source_id=filter_params.get("source_id"),
            exclude_source_id=filter_params.get("exclude_source_id"),
            folder=filter_params.get("folder"),
            search=filter_params.get("search"),
            album_id=filter_params.get("album_id"),
            tag_id=filter_params.get("tag_id"),
            month_key=filter_params.get("month_key"),
            is_favorite=filter_params.get("is_favorite"),
            protection_status=filter_params.get("protection_status"),
            camera_make=filter_params.get("camera_make"),
            camera_makes=filter_params.get("camera_makes"),
            exclude_camera_makes=filter_params.get("exclude_camera_makes"),
            camera_model=filter_params.get("camera_model"),
            lens_model=filter_params.get("lens_model"),
            extension=filter_params.get("extension"),
            min_size_mb=filter_params.get("min_size_mb"),
            max_size_mb=filter_params.get("max_size_mb"),
            date_from=filter_params.get("date_from"),
            date_to=filter_params.get("date_to"),
            has_gps=filter_params.get("has_gps"),
            is_live_photo=filter_params.get("is_live_photo"),
        )
        preview_ids = [m.id for m in sample_media]

    preview_examples: List[Dict[str, Any]] = []
    if preview_ids:
        media_map = _load_media_map(db, user_id, preview_ids)
        files_map = _load_active_files_by_media(db, preview_ids)
        for mid in preview_ids:
            m_obj = media_map.get(mid)
            f_list = files_map.get(mid, [])
            if m_obj and f_list:
                f0 = f_list[0]
                dest_rel = resolve_backup_dest_rel(
                    media=m_obj,
                    src_file=f0,
                    target_subfolder=recommended_subfolder,
                    path_strategy=recommended_strategy,
                    path_pattern=recommended_pattern,
                )
                preview_examples.append({
                    "filename": f0.filename,
                    "src_path": f0.relative_path,
                    "dest_path": dest_rel,
                    "taken_at": m_obj.captured_at.isoformat() if m_obj.captured_at else None,
                })

    return {
        "target_source_id": target_src.id,
        "target_source_name": target_src.name,
        "recommended_strategy": recommended_strategy,
        "recommended_subfolder": recommended_subfolder,
        "recommended_pattern": recommended_pattern,
        "confidence": confidence,
        "reason": reason,
        "sample_existing_paths": sample_existing_paths,
        "detected_patterns": detected_patterns,
        "preview_examples": preview_examples,
    }
