"""Bootstrap workflow DB models.

SQLAlchemy model for BootstrapRun.  Tracks bootstrap execution runs
with profile name, target environment, step counts, and report path.

All models use SQLAlchemy 2.0 ``Mapped`` / ``mapped_column`` style,
inheriting from the shared ``Base`` in ``automation_platform.core.models``.

Validates: Requirements 34.3
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Index, String
from sqlalchemy.orm import Mapped, mapped_column

from automation_platform.core.models import Base


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# BootstrapRun — Req 34.3
# ---------------------------------------------------------------------------


class BootstrapRun(Base):
    """Record of a bootstrap workflow execution.

    Tracks the setup profile used, target environment, step completion
    counts, and path to the generated report.
    """

    __tablename__ = "bootstrap_run"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    profile_name: Mapped[str] = mapped_column(String(128), nullable=False)
    target_env: Mapped[str] = mapped_column(String(64), nullable=False)
    run_timestamp: Mapped[datetime] = mapped_column(
        nullable=False, default=_utcnow
    )
    steps_completed: Mapped[int] = mapped_column(nullable=False, default=0)
    steps_failed: Mapped[int] = mapped_column(nullable=False, default=0)
    report_path: Mapped[str | None] = mapped_column(
        String(1024), nullable=True, default=None
    )

    __table_args__ = (
        Index("ix_bootstrap_run_profile", "profile_name"),
        Index("ix_bootstrap_run_timestamp", "run_timestamp"),
    )
