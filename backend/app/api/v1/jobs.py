from fastapi import APIRouter, Depends
from app.api.deps import get_current_user
from app.models.entities import User
from app.services.job_service import cancel_user_job, get_user_job, list_user_jobs

router = APIRouter(prefix="/jobs", tags=["Background Jobs"])


@router.get("")
def list_jobs(current_user: User = Depends(get_current_user)):
    return list_user_jobs(current_user.id)


@router.get("/{job_id}")
def get_job(job_id: str, current_user: User = Depends(get_current_user)):
    return get_user_job(current_user.id, job_id)


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str, current_user: User = Depends(get_current_user)):
    return cancel_user_job(current_user.id, job_id)
