"""Tests for automation_platform.core.workflow_runner and the Checkpoint model.

Covers:
- Checkpoint model CRUD and DB persistence
- CheckpointManager.record_checkpoint() persists checkpoints
- CheckpointManager.get_last_checkpoint() returns most recent
- CheckpointManager.should_skip() detects completed steps
- CheckpointManager.get_completed_steps() returns ordered step names
- WorkflowRunner protocol structural typing verification

Validates: Requirements 36.1, 36.2, 36.3, 36.4, 37.1
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from automation_platform.core.database import DatabaseManager
from automation_platform.core.models import Checkpoint, WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.core.workflow_runner import CheckpointManager, WorkflowRunner


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def db(tmp_path: Path) -> DatabaseManager:
    """Create a DatabaseManager with a temp SQLite file and tables."""
    db_path = tmp_path / "test_wfr.db"
    mgr = DatabaseManager(db_path)
    mgr.create_tables()
    yield mgr
    mgr.close()


@pytest.fixture()
def workflow_run(db: DatabaseManager) -> int:
    """Create a WorkflowRun and return its ID."""
    with db.get_session() as session:
        run = WorkflowRun(
            workflow_name="test_workflow",
            start_time=datetime.now(timezone.utc),
            status="RUNNING",
        )
        session.add(run)
        session.commit()
        return run.id


@pytest.fixture()
def checkpoint_mgr(db: DatabaseManager) -> CheckpointManager:
    """Return a CheckpointManager backed by a fresh session."""
    session = db.get_session()
    yield CheckpointManager(session)
    session.close()


# ---------------------------------------------------------------------------
# Checkpoint model basics
# ---------------------------------------------------------------------------


class TestCheckpointModel:
    def test_create_and_read(self, db: DatabaseManager, workflow_run: int) -> None:
        with db.get_session() as session:
            cp = Checkpoint(
                run_id=workflow_run,
                step_name="step_one",
                status="SUCCESS",
                data={"items_processed": 42},
            )
            session.add(cp)
            session.commit()
            cp_id = cp.id

        with db.get_session() as session:
            loaded = session.get(Checkpoint, cp_id)
            assert loaded is not None
            assert loaded.run_id == workflow_run
            assert loaded.step_name == "step_one"
            assert loaded.status == "SUCCESS"
            assert loaded.data == {"items_processed": 42}
            assert loaded.timestamp is not None

    def test_checkpoint_without_data(self, db: DatabaseManager, workflow_run: int) -> None:
        with db.get_session() as session:
            cp = Checkpoint(
                run_id=workflow_run,
                step_name="simple_step",
                status="SUCCESS",
            )
            session.add(cp)
            session.commit()
            cp_id = cp.id

        with db.get_session() as session:
            loaded = session.get(Checkpoint, cp_id)
            assert loaded.data is None

    def test_checkpoint_relationship_to_run(
        self, db: DatabaseManager, workflow_run: int
    ) -> None:
        with db.get_session() as session:
            session.add(
                Checkpoint(run_id=workflow_run, step_name="a", status="SUCCESS")
            )
            session.add(
                Checkpoint(run_id=workflow_run, step_name="b", status="FAILED")
            )
            session.commit()

        with db.get_session() as session:
            run = session.get(WorkflowRun, workflow_run)
            assert len(run.checkpoints) == 2

    def test_cascade_delete(self, db: DatabaseManager) -> None:
        """Deleting a WorkflowRun cascades to its checkpoints."""
        with db.get_session() as session:
            run = WorkflowRun(
                workflow_name="cascade_test",
                start_time=datetime.now(timezone.utc),
                status="RUNNING",
            )
            session.add(run)
            session.commit()
            run_id = run.id

        with db.get_session() as session:
            session.add(
                Checkpoint(run_id=run_id, step_name="x", status="SUCCESS")
            )
            session.commit()

        with db.get_session() as session:
            run = session.get(WorkflowRun, run_id)
            session.delete(run)
            session.commit()

        with db.get_session() as session:
            remaining = (
                session.query(Checkpoint).filter_by(run_id=run_id).all()
            )
            assert remaining == []


# ---------------------------------------------------------------------------
# CheckpointManager.record_checkpoint
# ---------------------------------------------------------------------------


class TestRecordCheckpoint:
    def test_persists_checkpoint(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        cp = checkpoint_mgr.record_checkpoint(
            run_id=workflow_run,
            step_name="ingest_data",
            status="SUCCESS",
            data={"records": 10},
        )
        assert cp.id is not None
        assert cp.run_id == workflow_run
        assert cp.step_name == "ingest_data"
        assert cp.status == "SUCCESS"
        assert cp.data == {"records": 10}

    def test_multiple_checkpoints_same_run(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        checkpoint_mgr.record_checkpoint(workflow_run, "step_1", "SUCCESS")
        checkpoint_mgr.record_checkpoint(workflow_run, "step_2", "SUCCESS")
        checkpoint_mgr.record_checkpoint(workflow_run, "step_3", "FAILED")

        steps = checkpoint_mgr.get_completed_steps(workflow_run)
        assert steps == ["step_1", "step_2"]

    def test_records_failed_status(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        cp = checkpoint_mgr.record_checkpoint(
            workflow_run, "broken_step", "FAILED", data={"error": "timeout"}
        )
        assert cp.status == "FAILED"
        assert cp.data == {"error": "timeout"}


# ---------------------------------------------------------------------------
# CheckpointManager.get_last_checkpoint
# ---------------------------------------------------------------------------


class TestGetLastCheckpoint:
    def test_returns_none_when_empty(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        result = checkpoint_mgr.get_last_checkpoint(workflow_run)
        assert result is None

    def test_returns_most_recent(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        checkpoint_mgr.record_checkpoint(workflow_run, "first", "SUCCESS")
        # Small sleep to ensure distinct timestamps in SQLite
        time.sleep(0.05)
        checkpoint_mgr.record_checkpoint(workflow_run, "second", "SUCCESS")
        time.sleep(0.05)
        checkpoint_mgr.record_checkpoint(workflow_run, "third", "FAILED")

        last = checkpoint_mgr.get_last_checkpoint(workflow_run)
        assert last is not None
        assert last.step_name == "third"

    def test_returns_none_for_nonexistent_run(
        self, checkpoint_mgr: CheckpointManager
    ) -> None:
        result = checkpoint_mgr.get_last_checkpoint(99999)
        assert result is None


# ---------------------------------------------------------------------------
# CheckpointManager.should_skip
# ---------------------------------------------------------------------------


class TestShouldSkip:
    def test_skip_completed_step(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        checkpoint_mgr.record_checkpoint(workflow_run, "done_step", "SUCCESS")
        assert checkpoint_mgr.should_skip(workflow_run, "done_step") is True

    def test_do_not_skip_failed_step(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        checkpoint_mgr.record_checkpoint(workflow_run, "bad_step", "FAILED")
        assert checkpoint_mgr.should_skip(workflow_run, "bad_step") is False

    def test_do_not_skip_unknown_step(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        assert checkpoint_mgr.should_skip(workflow_run, "never_ran") is False

    def test_skip_only_checks_success(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        """A step with PARTIAL_SUCCESS should not be skipped."""
        checkpoint_mgr.record_checkpoint(
            workflow_run, "partial", "PARTIAL_SUCCESS"
        )
        assert checkpoint_mgr.should_skip(workflow_run, "partial") is False


# ---------------------------------------------------------------------------
# CheckpointManager.get_completed_steps
# ---------------------------------------------------------------------------


class TestGetCompletedSteps:
    def test_empty_run(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        assert checkpoint_mgr.get_completed_steps(workflow_run) == []

    def test_filters_to_success_only(
        self, checkpoint_mgr: CheckpointManager, workflow_run: int
    ) -> None:
        checkpoint_mgr.record_checkpoint(workflow_run, "a", "SUCCESS")
        checkpoint_mgr.record_checkpoint(workflow_run, "b", "FAILED")
        checkpoint_mgr.record_checkpoint(workflow_run, "c", "SUCCESS")

        completed = checkpoint_mgr.get_completed_steps(workflow_run)
        assert completed == ["a", "c"]


# ---------------------------------------------------------------------------
# WorkflowRunner protocol — structural typing
# ---------------------------------------------------------------------------


class _FakeRunner:
    """Concrete class satisfying the WorkflowRunner protocol."""

    workflow_name: str = "fake_workflow"

    async def run(self, config: Any) -> StepResult:
        return StepResult(status=WorkflowStatus.SUCCESS, message="done")

    async def resume(self, run_id: str) -> StepResult:
        return StepResult(status=WorkflowStatus.SUCCESS, message="resumed")

    def get_checkpoints(self, run_id: str) -> list[str]:
        return ["step_1", "step_2"]


class TestWorkflowRunnerProtocol:
    def test_fake_runner_satisfies_protocol(self) -> None:
        """A class with the right shape satisfies WorkflowRunner."""
        runner: WorkflowRunner = _FakeRunner()
        assert runner.workflow_name == "fake_workflow"
        assert runner.get_checkpoints("run-1") == ["step_1", "step_2"]

    def test_run_returns_step_result(self) -> None:
        runner = _FakeRunner()
        result = asyncio.run(runner.run({}))
        assert result.status == WorkflowStatus.SUCCESS

    def test_resume_returns_step_result(self) -> None:
        runner = _FakeRunner()
        result = asyncio.run(runner.resume("run-1"))
        assert result.status == WorkflowStatus.SUCCESS
        assert result.message == "resumed"
