import time
from fastapi.testclient import TestClient


def test_background_jobs_scoped_and_cancellable(client: TestClient, auth_headers, other_user_headers):
    from app.services.job_service import start_background_job

    def slow_worker(ctx):
        for i in range(10):
            if ctx.is_cancelled():
                return {"stopped_at": i}
            ctx.update(i + 1, 10, f"Step {i + 1}/10")
            time.sleep(0.05)
        return {"done": True}

    me = client.get("/api/v1/auth/me", headers=auth_headers).json()
    job = start_background_job(me["id"], "test_task", "Test", slow_worker)
    job_id = job["id"]

    # Another user must NOT see or cancel this job
    assert client.get(f"/api/v1/jobs/{job_id}", headers=other_user_headers).status_code == 404
    assert client.post(f"/api/v1/jobs/{job_id}/cancel", headers=other_user_headers).status_code == 404

    # Owner can see and cancel it
    assert client.get(f"/api/v1/jobs/{job_id}", headers=auth_headers).status_code == 200
    assert client.post(f"/api/v1/jobs/{job_id}/cancel", headers=auth_headers).status_code == 200

    for _ in range(20):
        st = client.get(f"/api/v1/jobs/{job_id}", headers=auth_headers).json()
        if st["status"] != "running":
            break
        time.sleep(0.05)
    assert st["status"] in ("cancelled", "completed")
