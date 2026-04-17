"""WorkflowRunner protocol and CheckpointManager for resume support.

Provides :class:`WorkflowRunner` — the structural-typing contract that
every workflow must satisfy — and :class:`CheckpointManager` — the
persistence layer for step-level progress checkpoints.

Validates: Requirements 36.1, 36.2, 36.3, 36.4, 37.1
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from sqlalchemy.orm import Session

from automation_platform.core.models import Checkpoint
from automation_platform.core.retry import StepResult

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# WorkflowRunner Protocol — Req 37.1
# ---------------------------------------------------------------------------


class WorkflowRunner(Protocol):
    """Contract that every workflow must implement.

    This is a *Protocol* (structural typing) — workflows satisfy it by
    providing the required attributes and methods.  No inheritance needed.
    """

    workflow_name: str

    async def run(self, config: Any) -> StepResult:
        """Execute the full workflow pipeline.

        Parameters
        ----------
        config:
            Workflow-specific configuration (typed per workflow).

        Returns
        -------
        StepResult
            Outcome of the workflow execution.
        """
        ...

    async def resume(self, run_id: str) -> StepResult:
        """Resume a previously interrupted workflow run.

        Parameters
        ----------
        run_id:
            The ID of the workflow run to resume from its last checkpoint.

        Returns
        -------
        StepResult
            Outcome of the resumed execution.
        """
        ...

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return the list of completed step names for a run.

        Parameters
        ----------
        run_id:
            The workflow run ID to query.

        Returns
        -------
        list[str]
            Step names that have been checkpointed as completed.
        """
        ...


# ---------------------------------------------------------------------------
# CheckpointManager — Req 36.1, 36.2, 36.3, 36.4
# ---------------------------------------------------------------------------


class CheckpointManager:
    """Manages step-level checkpoints for workflow resume support.

    Checkpoints are persisted in the database via the :class:`Checkpoint`
    model.  A workflow runner calls :meth:`record_checkpoint` after each
    significant step completes, and :meth:`should_skip` before each step
    to determine whether it was already completed in a prior run.

    Parameters
    ----------
    session:
        An active SQLAlchemy session for checkpoint persistence.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def record_checkpoint(
        self,
        run_id: int,
        step_name: str,
        status: str,
        data: dict[str, Any] | None = None,
    ) -> Checkpoint:
        """Persist a checkpoint for a completed step.

        Parameters
        ----------
        run_id:
            The workflow run this checkpoint belongs to.
        step_name:
            Identifier for the step (e.g. ``"split_pdf"``, ``"fill_fields"``).
        status:
            Outcome status string (typically a :class:`WorkflowStatus` value).
        data:
            Optional JSON-serializable payload (step output, metadata).

        Returns
        -------
        Checkpoint
            The persisted checkpoint record.
        """
        checkpoint = Checkpoint(
            run_id=run_id,
            step_name=step_name,
            status=status,
            data=data,
        )
        self._session.add(checkpoint)
        self._session.commit()
        logger.info(
            "Checkpoint recorded — run_id=%s, step=%s, status=%s",
            run_id,
            step_name,
            status,
        )
        return checkpoint

    def get_last_checkpoint(self, run_id: int) -> Checkpoint | None:
        """Return the most recent checkpoint for a workflow run.

        Parameters
        ----------
        run_id:
            The workflow run to query.

        Returns
        -------
        Checkpoint | None
            The latest checkpoint by timestamp, or ``None`` if no
            checkpoints exist for this run.
        """
        return (
            self._session.query(Checkpoint)
            .filter_by(run_id=run_id)
            .order_by(Checkpoint.timestamp.desc())
            .first()
        )

    def should_skip(self, run_id: int, step_name: str) -> bool:
        """Check whether a step was already completed successfully.

        Parameters
        ----------
        run_id:
            The workflow run to check.
        step_name:
            The step to look up.

        Returns
        -------
        bool
            ``True`` if a checkpoint with status ``"SUCCESS"`` exists for
            this run and step, meaning the step can be skipped on resume.
        """
        existing = (
            self._session.query(Checkpoint)
            .filter_by(run_id=run_id, step_name=step_name, status="SUCCESS")
            .first()
        )
        if existing is not None:
            logger.debug(
                "Skipping step '%s' for run_id=%s — already completed",
                step_name,
                run_id,
            )
            return True
        return False

    def get_completed_steps(self, run_id: int) -> list[str]:
        """Return all successfully completed step names for a run.

        Parameters
        ----------
        run_id:
            The workflow run to query.

        Returns
        -------
        list[str]
            Step names with ``"SUCCESS"`` status, ordered by timestamp.
        """
        checkpoints = (
            self._session.query(Checkpoint)
            .filter_by(run_id=run_id, status="SUCCESS")
            .order_by(Checkpoint.timestamp.asc())
            .all()
        )
        return [cp.step_name for cp in checkpoints]
