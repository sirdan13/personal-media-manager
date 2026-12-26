import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from fastapi import HTTPException, status

_JOBS: Dict[str, "BackgroundJob"] = {}
_JOBS_LOCK = threading.Lock()
_MAX_JOBS_PER_USER = 30


@dataclass
class JobContext:
    job_id: str
    cancel_event: threading.Event

    def is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def update(self, current: int = 0, total: int = 0, message: str = "") -> None:
        with _JOBS_LOCK:
            job = _JOBS.get(self.job_id)
            if not job:
                return
            job.progress_current = current
            job.progress_total = total
            if message:
                job.message = message


@dataclass
class BackgroundJob:
    id: str
    user_id: str
    kind: str
    label: str
    status: str = "running"
    progress_current: int = 0
    progress_total: int = 0
    message: str = "Avvio in corso..."
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: Optional[str] = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self) -> Dict[str, Any]:
        pct = (
            round(min(100.0, (self.progress_current / self.progress_total) * 100.0), 1)
            if self.progress_total > 0
            else (100.0 if self.status == "completed" else 0.0)
        )
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "status": self.status,
            "progress_current": self.progress_current,
            "progress_total": self.progress_total,
            "progress_pct": pct,
            "message": self.message,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
        }


def _prune_old_jobs(user_id: str) -> None:
    user_jobs = [j for j in _JOBS.values() if j.user_id == user_id]
    if len(user_jobs) <= _MAX_JOBS_PER_USER:
        return
    finished = sorted(
        [j for j in user_jobs if j.status != "running"],
        key=lambda j: j.created_at,
    )
    to_drop = len(user_jobs) - _MAX_JOBS_PER_USER
    for j in finished[:to_drop]:
        _JOBS.pop(j.id, None)


def start_background_job(
    user_id: str,
    kind: str,
    label: str,
    worker_fn: Callable[[JobContext], Dict[str, Any]],
) -> Dict[str, Any]:
    job_id = str(uuid.uuid4())
    cancel_event = threading.Event()
    job = BackgroundJob(
        id=job_id,
        user_id=user_id,
        kind=kind,
        label=label,
        cancel_event=cancel_event,
    )
    with _JOBS_LOCK:
        _JOBS[job_id] = job
        _prune_old_jobs(user_id)

    ctx = JobContext(job_id=job_id, cancel_event=cancel_event)

    def _runner():
        try:
            res = worker_fn(ctx)
            with _JOBS_LOCK:
                if cancel_event.is_set():
                    job.status = "cancelled"
                    job.message = "Operazione annullata dall'utente."
                else:
                    job.status = "completed"
                    job.progress_current = max(job.progress_current, job.progress_total)
                    job.message = "Operazione completata."
                job.result = res
                job.completed_at = datetime.now(timezone.utc).isoformat()
        except Exception as exc:
            with _JOBS_LOCK:
                job.status = "failed"
                job.error = str(exc)
                job.message = f"Errore: {exc}"
                job.completed_at = datetime.now(timezone.utc).isoformat()

    thread = threading.Thread(target=_runner, name=f"pmm-job-{kind}-{job_id[:8]}", daemon=True)
    thread.start()
    return job.to_dict()


def list_user_jobs(user_id: str) -> List[Dict[str, Any]]:
    with _JOBS_LOCK:
        items = [j.to_dict() for j in _JOBS.values() if j.user_id == user_id]
    items.sort(key=lambda x: x["created_at"], reverse=True)
    return items


def get_user_job(user_id: str, job_id: str) -> Dict[str, Any]:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job or job.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job non trovato")
        return job.to_dict()


def cancel_user_job(user_id: str, job_id: str) -> Dict[str, Any]:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job or job.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job non trovato")
        if job.status == "running":
            job.cancel_event.set()
            job.message = "Annullamento in corso..."
        return job.to_dict()
