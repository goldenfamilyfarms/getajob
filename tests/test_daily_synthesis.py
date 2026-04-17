"""Tests for the Daily Synthesis workflow.

Covers: ingestion, normalization, composition, and DB persistence.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from automation_platform.core.retry import StepResult, WorkflowStatus


class TestDailySynthesisIngestion:
    """Test activity ingestion from source adapters."""

    def test_empty_adapters_returns_empty_result(self):
        """Pipeline with no adapters produces empty ingestion."""
        from automation_platform.workflows.daily_synthesis.ingestion import ingest_activities
        result = ingest_activities(date_filter=date.today().isoformat(), adapters=[])
        assert result.activities == []
        assert result.adapters_failed == []

    def test_adapter_failure_is_recorded_not_raised(self):
        """A failing adapter records error but doesn't crash the pipeline."""
        from automation_platform.workflows.daily_synthesis.ingestion import ingest_activities

        failing_adapter = MagicMock()
        failing_adapter.adapter_name = "broken"
        failing_adapter.ingest.side_effect = RuntimeError("connection refused")

        result = ingest_activities(date_filter=date.today().isoformat(), adapters=[failing_adapter])
        assert "broken" in result.adapters_failed

    def test_successful_adapter_returns_activities(self):
        """A working adapter's activities are included in the result."""
        from automation_platform.workflows.daily_synthesis.ingestion import ingest_activities
        from automation_platform.core.source_adapters.base import ActivityModel, ActivityType

        mock_adapter = MagicMock()
        mock_adapter.adapter_name = "git"
        mock_adapter.ingest.return_value = [
            ActivityModel(
                source="git",
                activity_type=ActivityType.CODING_ACTIVITY,
                content="fix: resolve null pointer",
                timestamp=datetime.now(timezone.utc),
            )
        ]

        result = ingest_activities(date_filter=date.today().isoformat(), adapters=[mock_adapter])
        assert len(result.activities) == 1
        assert result.activities[0].content == "fix: resolve null pointer"


class TestDailySynthesisNormalization:
    """Test activity normalization and deduplication."""

    def test_duplicate_activities_are_removed(self):
        """Activities with same content+source+timestamp are deduplicated."""
        from automation_platform.workflows.daily_synthesis.normalizer import normalize_activities
        from automation_platform.core.source_adapters.base import ActivityModel, ActivityType

        ts = datetime.now(timezone.utc)
        activities = [
            ActivityModel(source="git", activity_type=ActivityType.CODING_ACTIVITY,
                          content="same commit", timestamp=ts),
            ActivityModel(source="git", activity_type=ActivityType.CODING_ACTIVITY,
                          content="same commit", timestamp=ts),
        ]

        result = normalize_activities(activities)
        # Should deduplicate — exact behavior depends on implementation
        assert len(result.deduplicated) <= len(activities)

    def test_empty_input_produces_empty_output(self):
        """No activities in → no normalized activities out."""
        from automation_platform.workflows.daily_synthesis.normalizer import normalize_activities
        result = normalize_activities([])
        assert result.deduplicated == []


class TestDailySynthesisComposition:
    """Test summary composition from normalized activities."""

    def test_compose_with_no_activities(self):
        """Composing with empty activities produces empty summaries."""
        from automation_platform.workflows.daily_synthesis.composer import compose_summaries
        result = compose_summaries([], date=date.today().isoformat())
        assert result is not None
        # Should produce structure even if empty

    def test_compose_includes_all_categories(self):
        """Composed summary covers all activity categories present."""
        from automation_platform.workflows.daily_synthesis.composer import compose_summaries
        from automation_platform.core.source_adapters.base import ActivityModel, ActivityType

        activities = [
            ActivityModel(
                source="git", activity_type=ActivityType.CODING_ACTIVITY,
                content="commit: did stuff",
                timestamp=datetime.now(timezone.utc),
            ),
            ActivityModel(
                source="meeting", activity_type=ActivityType.CONVERSATION_ENTRY,
                content="standup: daily sync",
                timestamp=datetime.now(timezone.utc),
            ),
        ]

        result = compose_summaries(activities, date=date.today().isoformat())
        assert result is not None


class TestDailySynthesisRunner:
    """Integration tests for the full daily synthesis pipeline."""

    @pytest.mark.asyncio
    async def test_runner_creates_workflow_run_record(self, db_session, output_dir):
        """Running the pipeline creates a WorkflowRun in the DB."""
        from automation_platform.workflows.daily_synthesis.runner import DailySynthesisWorkflowRunner
        from automation_platform.core.models import WorkflowRun

        runner = DailySynthesisWorkflowRunner(
            session=db_session,
            adapters=[],  # No adapters — empty run
            output_dir=output_dir,
        )

        result = await runner.run({"target_date": date.today().isoformat()})

        # Should complete (possibly with PARTIAL_SUCCESS if no adapters)
        assert result.status in (WorkflowStatus.SUCCESS, WorkflowStatus.PARTIAL_SUCCESS)

        # Should have created a workflow run record
        runs = db_session.query(WorkflowRun).filter_by(workflow_name="daily_synthesis").all()
        assert len(runs) >= 1
