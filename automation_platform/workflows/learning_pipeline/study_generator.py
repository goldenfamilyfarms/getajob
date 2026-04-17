"""Study unit generator.

Creates StudyUnit records from processed books, chunks, NotebookLM
outputs, and manual notes.  Generates reading plans and study
material metadata.

Validates: Requirements 22.1, 22.2
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from automation_platform.workflows.learning_pipeline.models import StudyUnit

logger = logging.getLogger("autoplatform.learning_pipeline.study_generator")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class StudyMaterial:
    """Input descriptor for material to convert into study units."""

    source_type: str  # "book", "chunk", "notebooklm", "manual_note"
    source_id: str
    unit_type: str  # "chapter", "section", "quiz", "flashcard", "summary"
    content_summary: str = ""


@dataclass
class ReadingPlan:
    """Ordered reading plan generated from study units."""

    title: str
    unit_ids: list[int] = field(default_factory=list)
    estimated_hours: float = 0.0


# ---------------------------------------------------------------------------
# Generator functions
# ---------------------------------------------------------------------------


def generate_study_units(
    session: Session,
    materials: list[StudyMaterial],
) -> list[StudyUnit]:
    """Create StudyUnit records from a list of study materials.

    Skips materials that already have a matching StudyUnit (by
    source_type + source_id + unit_type) to support idempotent reruns.

    Parameters
    ----------
    session:
        Active SQLAlchemy session.
    materials:
        List of study material descriptors.

    Returns
    -------
    list[StudyUnit]
        Newly created study unit records.
    """
    created: list[StudyUnit] = []

    for mat in materials:
        existing = (
            session.query(StudyUnit)
            .filter_by(
                source_type=mat.source_type,
                source_id=mat.source_id,
                unit_type=mat.unit_type,
            )
            .first()
        )
        if existing:
            logger.debug(
                "StudyUnit already exists for %s/%s/%s — skipping",
                mat.source_type,
                mat.source_id,
                mat.unit_type,
            )
            continue

        unit = StudyUnit(
            source_type=mat.source_type,
            source_id=mat.source_id,
            unit_type=mat.unit_type,
            content_summary=mat.content_summary or None,
            progress_status="unread",
        )
        session.add(unit)
        created.append(unit)

    if created:
        session.flush()
        logger.info("Created %d new study units", len(created))

    return created


def generate_reading_plan(
    session: Session,
    title: str,
    source_type: str | None = None,
    source_id: str | None = None,
) -> ReadingPlan:
    """Generate an ordered reading plan from existing study units.

    Queries study units matching the optional filters and orders them
    by ID (creation order).  Estimates reading time at ~1 hour per
    5 units.

    Parameters
    ----------
    session:
        Active SQLAlchemy session.
    title:
        Title for the reading plan.
    source_type:
        Optional filter by source type.
    source_id:
        Optional filter by source ID.

    Returns
    -------
    ReadingPlan
        The generated reading plan with ordered unit IDs.
    """
    query = session.query(StudyUnit)

    if source_type:
        query = query.filter(StudyUnit.source_type == source_type)
    if source_id:
        query = query.filter(StudyUnit.source_id == source_id)

    units = query.order_by(StudyUnit.id).all()
    unit_ids = [u.id for u in units]
    estimated_hours = len(unit_ids) / 5.0

    logger.info(
        "Generated reading plan '%s': %d units, ~%.1f hours",
        title,
        len(unit_ids),
        estimated_hours,
    )

    return ReadingPlan(
        title=title,
        unit_ids=unit_ids,
        estimated_hours=estimated_hours,
    )
