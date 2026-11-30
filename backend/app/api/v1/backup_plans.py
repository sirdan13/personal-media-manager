from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.entities import User
from app.services import backup_plan_service

router = APIRouter(prefix="/backup-plans", tags=["Backup Plans"])


class BackupPlanCreateRequest(BaseModel):
    name: str
    target_source_id: str
    target_subfolder: str = ""
    path_strategy: str = "mirror_source"
    path_pattern: str = ""
    description: Optional[str] = None
    media_ids: Optional[List[str]] = None
    filter_params: Optional[Dict[str, Any]] = None


class BackupPlanUpdateRequest(BaseModel):
    name: Optional[str] = None
    target_source_id: Optional[str] = None
    target_subfolder: Optional[str] = None
    path_strategy: Optional[str] = None
    path_pattern: Optional[str] = None


class BackupPlanRemoveBatchRequest(BaseModel):
    item_ids: List[str]


class BackupPlanSuggestPathRequest(BaseModel):
    target_source_id: str
    media_ids: Optional[List[str]] = None
    filter_params: Optional[Dict[str, Any]] = None


class BackupPlanAddItemsRequest(BaseModel):
    media_ids: Optional[List[str]] = None
    filter_params: Optional[Dict[str, Any]] = None


class BackupPlanExecuteRequest(BaseModel):
    item_ids: Optional[List[str]] = None


@router.get("")
def list_plans(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"plans": backup_plan_service.list_backup_plans(db, current_user.id)}


@router.post("")
def create_plan(
    payload: BackupPlanCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        plan = backup_plan_service.create_backup_plan(
            db=db,
            user_id=current_user.id,
            name=payload.name,
            target_source_id=payload.target_source_id,
            target_subfolder=payload.target_subfolder,
            path_strategy=payload.path_strategy,
            path_pattern=payload.path_pattern,
            description=payload.description,
            media_ids=payload.media_ids,
            filter_params=payload.filter_params,
        )
        return plan
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/suggest-path")
def suggest_path_convention(
    payload: BackupPlanSuggestPathRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return backup_plan_service.suggest_destination_convention(
            db=db,
            user_id=current_user.id,
            target_source_id=payload.target_source_id,
            media_ids=payload.media_ids,
            filter_params=payload.filter_params,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/{plan_id}")
def update_plan(
    plan_id: str,
    payload: BackupPlanUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return backup_plan_service.update_backup_plan(
            db=db,
            user_id=current_user.id,
            plan_id=plan_id,
            name=payload.name,
            target_source_id=payload.target_source_id,
            target_subfolder=payload.target_subfolder,
            path_strategy=payload.path_strategy,
            path_pattern=payload.path_pattern,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{plan_id}/items/remove-batch")
def remove_plan_items_batch(
    plan_id: str,
    payload: BackupPlanRemoveBatchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return backup_plan_service.remove_items_from_backup_plan(
            db=db,
            user_id=current_user.id,
            plan_id=plan_id,
            item_ids=payload.item_ids,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{plan_id}")
def get_plan_detail(
    plan_id: str,
    status_filter: Optional[str] = Query(None),
    ready_only: bool = Query(False),
    sort_by: str = Query("date_desc"),
    search: Optional[str] = Query(None),
    offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return backup_plan_service.get_backup_plan_detail(
            db=db,
            user_id=current_user.id,
            plan_id=plan_id,
            status_filter=status_filter,
            ready_only=ready_only,
            sort_by=sort_by,
            search=search,
            offset=offset,
            limit=limit,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{plan_id}/execute")
def execute_plan(
    plan_id: str,
    payload: Optional[BackupPlanExecuteRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return backup_plan_service.execute_backup_plan(
            db=db,
            user_id=current_user.id,
            plan_id=plan_id,
            item_ids=payload.item_ids if payload else None,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{plan_id}/items")
def add_plan_items(
    plan_id: str,
    payload: BackupPlanAddItemsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return backup_plan_service.add_items_to_backup_plan(
            db=db,
            user_id=current_user.id,
            plan_id=plan_id,
            media_ids=payload.media_ids,
            filter_params=payload.filter_params,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{plan_id}/items/{item_id}")
def delete_plan_item(
    plan_id: str,
    item_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return backup_plan_service.remove_item_from_backup_plan(
            db=db,
            user_id=current_user.id,
            plan_id=plan_id,
            item_id=item_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/{plan_id}")
def delete_plan(
    plan_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return backup_plan_service.delete_backup_plan(
            db=db,
            user_id=current_user.id,
            plan_id=plan_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
