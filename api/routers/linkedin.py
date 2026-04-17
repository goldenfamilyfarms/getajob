"""LinkedIn workflow trigger and status endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.database import get_db
from api.models import (
    LinkedInRunStatus,
    LinkedInTriggerRequest,
    LinkedInTriggerResponse,
    ManualEntryRequest,
)

router = APIRouter()

# In-memory run tracking (will be replaced with Redis/DB in production)
_active_runs: dict[str, LinkedInRunStatus] = {}


@router.post("/trigger", response_model=LinkedInTriggerResponse)
async def trigger_linkedin_workflow(request: LinkedInTriggerRequest):
    """Trigger a LinkedIn discovery/apply workflow run."""
    run_id = str(uuid.uuid4())[:8]

    _active_runs[run_id] = LinkedInRunStatus(
        run_id=run_id,
        status="queued",
        jobs_total=0,
    )

    # TODO: Dispatch to actual workflow runner (Celery task or asyncio.create_task)
    # For now, just queue it
    return LinkedInTriggerResponse(
        run_id=run_id,
        status="queued",
        message=f"LinkedIn workflow queued (mode={request.mode}, applicant={request.applicant})",
    )


@router.get("/status", response_model=LinkedInRunStatus | None)
async def get_linkedin_status(run_id: str | None = None):
    """Get the status of a LinkedIn workflow run."""
    if run_id and run_id in _active_runs:
        return _active_runs[run_id]
    # Return the most recent run if no run_id specified
    if _active_runs:
        return list(_active_runs.values())[-1]
    return None


@router.get("/runs")
async def list_linkedin_runs(db: Session = Depends(get_db)):
    """List recent LinkedIn workflow runs from the database."""
    from automation_platform.core.models import WorkflowRun

    runs = (
        db.query(WorkflowRun)
        .filter(WorkflowRun.workflow_name == "linkedin")
        .order_by(WorkflowRun.start_time.desc())
        .limit(20)
        .all()
    )
    return [
        {
            "id": r.id,
            "status": r.status,
            "start_time": r.start_time.isoformat() if r.start_time else None,
            "end_time": r.end_time.isoformat() if r.end_time else None,
        }
        for r in runs
    ]


@router.post("/manual-entry")
async def submit_manual_entry(request: ManualEntryRequest):
    """Submit a manual field answer for an active workflow run."""
    if request.run_id not in _active_runs:
        return {"error": "Run not found"}

    # TODO: Push answer to the running workflow via queue/event
    run = _active_runs[request.run_id]
    run.needs_manual_entry = False
    run.manual_entry_field = None

    return {"status": "accepted", "field": request.field_name, "answer": request.answer}
