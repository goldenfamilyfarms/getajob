"""Weekly review endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.database import get_db
from api.models import WeeklyReviewResponse

router = APIRouter()


@router.get("/{week}", response_model=WeeklyReviewResponse)
async def get_weekly_review(week: str, db: Session = Depends(get_db)):
    """Get weekly review for a specific week (ISO format: 2026-W16)."""
    # TODO: Query WeeklyReviewRun table
    return WeeklyReviewResponse(week=week)
