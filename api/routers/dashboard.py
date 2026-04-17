"""Dashboard aggregation endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.database import get_db
from api.models import DashboardResponse, DashboardStats, PipelineSummary

router = APIRouter()


@router.get("", response_model=DashboardResponse)
async def get_dashboard(db: Session = Depends(get_db)):
    """Aggregate dashboard stats from all workflows."""
    from automation_platform.workflows.linkedin.models import Job

    # Pipeline stage counts
    stage_counts = (
        db.query(Job.pipeline_stage, func.count(Job.id))
        .group_by(Job.pipeline_stage)
        .all()
    )
    stage_map = dict(stage_counts)

    total_applied = stage_map.get("applied", 0)
    total_interviewing = sum(
        stage_map.get(s, 0)
        for s in ("interview_scheduled", "interviewing")
    )
    total_offers = stage_map.get("offer", 0)
    total_jobs = sum(stage_map.values()) if stage_map else 0
    response_rate = (total_applied + total_interviewing + total_offers) / total_jobs * 100 if total_jobs > 0 else 0

    stats = DashboardStats(
        jobs_applied=total_applied,
        interviews_scheduled=total_interviewing,
        offers=total_offers,
        response_rate=round(response_rate, 1),
    )

    pipeline = PipelineSummary(
        saved=stage_map.get("saved", 0),
        shortlisted=stage_map.get("shortlisted", 0),
        applied=total_applied,
        interviewing=total_interviewing,
        offer=total_offers,
        rejected=stage_map.get("rejected", 0),
        archived=stage_map.get("archived", 0),
    )

    return DashboardResponse(stats=stats, pipeline=pipeline)
