"""Learning progress endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.database import get_db
from api.models import LearningProgressResponse

router = APIRouter()


@router.get("/progress", response_model=LearningProgressResponse)
async def get_learning_progress(db: Session = Depends(get_db)):
    """Get learning progress stats."""
    # TODO: Query StudyUnit table when available
    return LearningProgressResponse()
