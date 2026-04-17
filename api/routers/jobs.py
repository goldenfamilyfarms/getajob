"""Job pipeline CRUD endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.database import get_db
from api.models import JobListResponse, JobResponse, JobStatsResponse

router = APIRouter()


@router.get("", response_model=JobListResponse)
async def list_jobs(
    stage: str | None = None,
    source: str | None = None,
    limit: int = Query(default=50, le=200),
    offset: int = 0,
    db: Session = Depends(get_db),
):
    """List jobs with optional filtering by stage and source."""
    from automation_platform.workflows.linkedin.models import Job

    query = db.query(Job)
    if stage:
        query = query.filter(Job.pipeline_stage == stage)
    if source:
        query = query.filter(Job.source == source)

    total = query.count()
    jobs = query.order_by(Job.discovery_date.desc()).offset(offset).limit(limit).all()

    return JobListResponse(
        jobs=[JobResponse.model_validate(j) for j in jobs],
        total=total,
    )


@router.get("/stats", response_model=JobStatsResponse)
async def get_job_stats(db: Session = Depends(get_db)):
    """Get job statistics grouped by stage and source."""
    from automation_platform.workflows.linkedin.models import Job

    total = db.query(func.count(Job.id)).scalar() or 0

    by_stage = dict(
        db.query(Job.pipeline_stage, func.count(Job.id))
        .group_by(Job.pipeline_stage)
        .all()
    )

    by_source = dict(
        db.query(Job.source, func.count(Job.id))
        .group_by(Job.source)
        .all()
    )

    return JobStatsResponse(total=total, by_stage=by_stage, by_source=by_source)


@router.get("/{job_id}", response_model=JobResponse)
async def get_job(job_id: int, db: Session = Depends(get_db)):
    """Get a single job by ID."""
    from automation_platform.workflows.linkedin.models import Job

    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return JobResponse.model_validate(job)


@router.patch("/{job_id}/stage")
async def update_job_stage(job_id: int, stage: str, db: Session = Depends(get_db)):
    """Update a job's pipeline stage (for kanban drag-and-drop)."""
    from automation_platform.workflows.linkedin.models import Job

    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    valid_stages = {"saved", "shortlisted", "applied", "recruiter_contact",
                    "interview_scheduled", "interviewing", "rejected",
                    "offer", "declined", "archived"}
    if stage not in valid_stages:
        raise HTTPException(status_code=400, detail=f"Invalid stage: {stage}")

    job.pipeline_stage = stage
    db.commit()
    return {"id": job.id, "pipeline_stage": stage}
