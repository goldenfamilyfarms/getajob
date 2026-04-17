"""Meeting records and action items endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.database import get_db
from api.models import MeetingResponse

router = APIRouter()


@router.get("", response_model=list[MeetingResponse])
async def list_meetings(limit: int = 20, db: Session = Depends(get_db)):
    """List recent meetings with action items."""
    # TODO: Query MeetingRecord table when available
    return []
