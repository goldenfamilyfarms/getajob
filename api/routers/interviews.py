"""Interview prep endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.database import get_db

router = APIRouter()


@router.get("")
async def list_interview_preps(db: Session = Depends(get_db)):
    """List interview prep materials."""
    # TODO: Query InterviewPrep table
    return []
