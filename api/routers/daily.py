"""Daily synthesis endpoints."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.database import get_db
from api.models import DailySummaryResponse

router = APIRouter()


@router.get("/{target_date}", response_model=DailySummaryResponse)
async def get_daily_summary(target_date: str, db: Session = Depends(get_db)):
    """Get daily synthesis for a specific date."""
    # TODO: Query DailySummaryRun + NormalizedActivity tables
    return DailySummaryResponse(date=target_date)
