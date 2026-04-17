"""Unit tests for automation_platform.core.retry.

Validates: Requirements 8.1–8.5
"""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock

import pytest

from automation_platform.core.retry import RetryHandler, StepResult, WorkflowStatus


# ---------------------------------------------------------------------------
# WorkflowStatus enum — Req 8.1
# ---------------------------------------------------------------------------


class TestWorkflowStatus:
    """Req 8.1 — standard status enum with all six members."""

    def test_all_members_present(self) -> None:
        names = {s.name for s in WorkflowStatus}
        assert names == {
            "SUCCESS",
            "FAILED",
            "RETRYABLE_FAILURE",
            "USER_INPUT_REQUIRED",
            "SKIPPED",
            "PARTIAL_SUCCESS",
        }

    def test_is_string_enum(self) -> None:
        """Values serialize cleanly to JSON (str subclass)."""
        assert isinstance(WorkflowStatus.SUCCESS, str)
        assert WorkflowStatus.SUCCESS == "SUCCESS"

    def test_json_serializable(self) -> None:
        import json

        payload = {"status": WorkflowStatus.FAILED}
        raw = json.dumps(payload)
        assert '"FAILED"' in raw


# ---------------------------------------------------------------------------
# StepResult dataclass
# ---------------------------------------------------------------------------


class TestStepResult:
    def test_defaults(self) -> None:
        r = StepResult(status=WorkflowStatus.SUCCESS)
        assert r.message == ""
        assert r.data is None
        assert r.attempts == 1
        assert r.error_details is None

    def test_full_construction(self) -> None:
        r = StepResult(
            status=WorkflowStatus.FAILED,
            message="boom",
            data={"key": "val"},
            attempts=3,
            error_details=["err1", "err2", "err3"],
        )
        assert r.status is WorkflowStatus.FAILED
        assert r.message == "boom"
        assert r.data == {"key": "val"}
        assert r.attempts == 3
        assert len(r.error_details) == 3


# ---------------------------------------------------------------------------
# RetryHandler construction
# ---------------------------------------------------------------------------


class TestRetryHandlerConstruction:
    def test_defaults(self) -> None:
        rh = RetryHandler()
        assert rh.max_retries == 3
        assert rh.backoff_base == 2.0

    def test_custom_values(self) -> None:
        rh = RetryHandler(max_retries=5, backoff_base=1.5)
        assert rh.max_retries == 5
        assert rh.backoff_base == 1.5

    def test_zero_retries_allowed(self) -> None:
        rh = RetryHandler(max_retries=0)
        assert rh.max_retries == 0

    def test_negative_retries_rejected(self) -> None:
        with pytest.raises(ValueError, match="max_retries"):
            RetryHandler(max_retries=-1)

    def test_zero_backoff_rejected(self) -> None:
        with pytest.raises(ValueError, match="backoff_base"):
            RetryHandler(backoff_base=0)

    def test_negative_backoff_rejected(self) -> None:
        with pytest.raises(ValueError, match="backoff_base"):
            RetryHandler(backoff_base=-1.0)


# ---------------------------------------------------------------------------
# RetryHandler.execute() — immediate return for non-retryable statuses
# ---------------------------------------------------------------------------


class TestExecuteImmediateReturn:
    """Non-RETRYABLE_FAILURE statuses should return on first call."""

    @pytest.mark.parametrize(
        "status",
        [
            WorkflowStatus.SUCCESS,
            WorkflowStatus.FAILED,
            WorkflowStatus.USER_INPUT_REQUIRED,
            WorkflowStatus.SKIPPED,
            WorkflowStatus.PARTIAL_SUCCESS,
        ],
    )
    async def test_returns_immediately(self, status: WorkflowStatus) -> None:
        op = AsyncMock(return_value=StepResult(status=status, message="done"))
        rh = RetryHandler(max_retries=3)

        result = await rh.execute(op, "test_step")

        op.assert_awaited_once()
        assert result.status is status
        assert result.attempts == 1


# ---------------------------------------------------------------------------
# RetryHandler.execute() — retry logic — Req 8.2, 8.4
# ---------------------------------------------------------------------------


class TestExecuteRetryLogic:
    async def test_retries_on_retryable_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Req 8.2 — retries RETRYABLE_FAILURE up to max_retries."""
        # Patch asyncio.sleep to avoid real delays.
        monkeypatch.setattr("automation_platform.core.retry.asyncio.sleep", AsyncMock())

        call_count = 0

        async def flaky_op() -> StepResult:
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                return StepResult(
                    status=WorkflowStatus.RETRYABLE_FAILURE,
                    message=f"fail #{call_count}",
                )
            return StepResult(status=WorkflowStatus.SUCCESS, message="ok")

        rh = RetryHandler(max_retries=3, backoff_base=2.0)
        result = await rh.execute(flaky_op, "flaky_step")

        assert result.status is WorkflowStatus.SUCCESS
        assert result.attempts == 3
        assert call_count == 3

    async def test_escalates_to_failed_after_max_retries(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Req 8.4 — escalate to FAILED after max retries exhausted."""
        monkeypatch.setattr("automation_platform.core.retry.asyncio.sleep", AsyncMock())

        op = AsyncMock(
            return_value=StepResult(
                status=WorkflowStatus.RETRYABLE_FAILURE,
                message="always fails",
            )
        )
        rh = RetryHandler(max_retries=2, backoff_base=2.0)
        result = await rh.execute(op, "doomed_step")

        assert result.status is WorkflowStatus.FAILED
        assert result.attempts == 3  # 1 initial + 2 retries
        assert op.await_count == 3
        assert "doomed_step" in result.message
        assert result.error_details is not None
        assert len(result.error_details) == 3

    async def test_zero_retries_no_retry(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """max_retries=0 means only the initial attempt, no retries."""
        monkeypatch.setattr("automation_platform.core.retry.asyncio.sleep", AsyncMock())

        op = AsyncMock(
            return_value=StepResult(
                status=WorkflowStatus.RETRYABLE_FAILURE,
                message="fail",
            )
        )
        rh = RetryHandler(max_retries=0)
        result = await rh.execute(op, "no_retry_step")

        assert result.status is WorkflowStatus.FAILED
        assert result.attempts == 1
        assert op.await_count == 1

    async def test_error_details_collected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """All per-attempt error messages are collected in error_details."""
        monkeypatch.setattr("automation_platform.core.retry.asyncio.sleep", AsyncMock())

        attempt = 0

        async def op() -> StepResult:
            nonlocal attempt
            attempt += 1
            return StepResult(
                status=WorkflowStatus.RETRYABLE_FAILURE,
                message=f"error-{attempt}",
            )

        rh = RetryHandler(max_retries=2)
        result = await rh.execute(op, "collect_step")

        assert result.error_details == ["error-1", "error-2", "error-3"]

    async def test_error_details_carried_on_eventual_success(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When operation eventually succeeds, prior error details are preserved."""
        monkeypatch.setattr("automation_platform.core.retry.asyncio.sleep", AsyncMock())

        call_count = 0

        async def op() -> StepResult:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return StepResult(
                    status=WorkflowStatus.RETRYABLE_FAILURE,
                    message="transient",
                )
            return StepResult(status=WorkflowStatus.SUCCESS, message="recovered")

        rh = RetryHandler(max_retries=3)
        result = await rh.execute(op, "recover_step")

        assert result.status is WorkflowStatus.SUCCESS
        assert result.attempts == 2
        assert result.error_details == ["transient"]


# ---------------------------------------------------------------------------
# Exponential backoff — Req 8.2
# ---------------------------------------------------------------------------


class TestExponentialBackoff:
    async def test_backoff_delays(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Delay before retry n is backoff_base ** n (1-indexed)."""
        sleep_mock = AsyncMock()
        monkeypatch.setattr("automation_platform.core.retry.asyncio.sleep", sleep_mock)

        op = AsyncMock(
            return_value=StepResult(
                status=WorkflowStatus.RETRYABLE_FAILURE,
                message="fail",
            )
        )
        rh = RetryHandler(max_retries=3, backoff_base=2.0)
        await rh.execute(op, "backoff_step")

        # 4 total attempts, 3 sleeps (between attempts 1→2, 2→3, 3→4).
        assert sleep_mock.await_count == 3
        delays = [call.args[0] for call in sleep_mock.await_args_list]
        # delay = 2.0 ** attempt: 2^1=2.0, 2^2=4.0, 2^3=8.0
        assert delays == [2.0, 4.0, 8.0]


# ---------------------------------------------------------------------------
# Logging — Req 8.5
# ---------------------------------------------------------------------------


class TestRetryLogging:
    async def test_logs_retry_attempts(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Req 8.5 — log each retry with attempt number, delay, and failure reason."""
        monkeypatch.setattr("automation_platform.core.retry.asyncio.sleep", AsyncMock())

        call_count = 0

        async def op() -> StepResult:
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                return StepResult(
                    status=WorkflowStatus.RETRYABLE_FAILURE,
                    message=f"timeout #{call_count}",
                )
            return StepResult(status=WorkflowStatus.SUCCESS, message="ok")

        rh = RetryHandler(max_retries=3, backoff_base=2.0)

        with caplog.at_level(logging.WARNING, logger="automation_platform.core.retry"):
            await rh.execute(op, "log_step")

        # Two retryable failures → two WARNING log entries.
        warning_records = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warning_records) == 2

        # First retry log should contain attempt number, delay, and reason.
        first = warning_records[0].message
        assert "1/3" in first or "Attempt 1" in first
        assert "2.0" in first  # delay
        assert "timeout #1" in first  # failure reason

    async def test_logs_exhaustion(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Logs an ERROR when all retries are exhausted."""
        monkeypatch.setattr("automation_platform.core.retry.asyncio.sleep", AsyncMock())

        op = AsyncMock(
            return_value=StepResult(
                status=WorkflowStatus.RETRYABLE_FAILURE,
                message="always bad",
            )
        )
        rh = RetryHandler(max_retries=1, backoff_base=2.0)

        with caplog.at_level(logging.ERROR, logger="automation_platform.core.retry"):
            await rh.execute(op, "exhaust_step")

        error_records = [r for r in caplog.records if r.levelno == logging.ERROR]
        assert len(error_records) == 1
        assert "exhaust_step" in error_records[0].message
