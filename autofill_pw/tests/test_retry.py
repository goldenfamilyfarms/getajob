"""Unit tests for autofill_pw.retry module.

Tests cover:
- ElementNotFoundError custom exception
- with_retry: success on first attempt, success after transient failures,
  all attempts exhausted, non-retryable exceptions, exponential backoff delays,
  logging of retry attempts, default parameters

Note: autofill_pw.retry is a re-export shim. The canonical implementation
lives in automation_platform.core.retry, so patches target that module.
"""

from __future__ import annotations

import logging
from unittest.mock import patch

import pytest

from autofill_pw.retry import ElementNotFoundError, with_retry

# The canonical module where time.sleep and the logger live.
_CORE_RETRY = "automation_platform.core.retry"
_SLEEP_TARGET = f"{_CORE_RETRY}.time.sleep"
_LOGGER_NAME = _CORE_RETRY


# ---------------------------------------------------------------------------
# ElementNotFoundError
# ---------------------------------------------------------------------------

class TestElementNotFoundError:
    def test_is_exception(self):
        assert issubclass(ElementNotFoundError, Exception)

    def test_message(self):
        err = ElementNotFoundError("button not found")
        assert str(err) == "button not found"


# ---------------------------------------------------------------------------
# with_retry — success paths
# ---------------------------------------------------------------------------

class TestWithRetrySuccess:
    def test_returns_on_first_attempt(self):
        """Function succeeds immediately — no retries needed."""
        result = with_retry(lambda: 42, max_attempts=3)
        assert result == 42

    def test_succeeds_after_transient_timeout(self):
        """Function fails once with TimeoutError then succeeds."""
        calls = {"count": 0}

        def flaky():
            calls["count"] += 1
            if calls["count"] < 2:
                raise TimeoutError("timed out")
            return "ok"

        with patch(_SLEEP_TARGET):
            result = with_retry(flaky, max_attempts=3)

        assert result == "ok"
        assert calls["count"] == 2

    def test_succeeds_after_element_not_found(self):
        """Function fails once with ElementNotFoundError then succeeds."""
        calls = {"count": 0}

        def flaky():
            calls["count"] += 1
            if calls["count"] < 2:
                raise ElementNotFoundError("missing element")
            return "found"

        with patch(_SLEEP_TARGET):
            result = with_retry(flaky, max_attempts=3)

        assert result == "found"
        assert calls["count"] == 2

    def test_succeeds_on_last_attempt(self):
        """Function fails max_attempts-1 times then succeeds on the last try."""
        calls = {"count": 0}

        def flaky():
            calls["count"] += 1
            if calls["count"] < 3:
                raise TimeoutError("timed out")
            return "finally"

        with patch(_SLEEP_TARGET):
            result = with_retry(flaky, max_attempts=3)

        assert result == "finally"
        assert calls["count"] == 3


# ---------------------------------------------------------------------------
# with_retry — failure paths
# ---------------------------------------------------------------------------

class TestWithRetryFailure:
    def test_raises_after_all_attempts_exhausted(self):
        """All attempts fail — raises the last exception."""
        with patch(_SLEEP_TARGET):
            with pytest.raises(TimeoutError, match="always fails"):
                with_retry(
                    lambda: (_ for _ in ()).throw(TimeoutError("always fails")),
                    max_attempts=3,
                )

    def test_calls_fn_exactly_max_attempts_times(self):
        """Function is called exactly max_attempts times before giving up."""
        calls = {"count": 0}

        def always_fail():
            calls["count"] += 1
            raise ElementNotFoundError("nope")

        with patch(_SLEEP_TARGET):
            with pytest.raises(ElementNotFoundError):
                with_retry(always_fail, max_attempts=5)

        assert calls["count"] == 5

    def test_non_retryable_exception_propagates_immediately(self):
        """A non-retryable exception is not caught — propagates on first call."""
        calls = {"count": 0}

        def bad():
            calls["count"] += 1
            raise ValueError("not retryable")

        with pytest.raises(ValueError, match="not retryable"):
            with_retry(bad, max_attempts=3)

        assert calls["count"] == 1

    def test_single_attempt_raises_immediately(self):
        """max_attempts=1 means one try, no retries."""
        calls = {"count": 0}

        def fail():
            calls["count"] += 1
            raise TimeoutError("once")

        with pytest.raises(TimeoutError):
            with_retry(fail, max_attempts=1)

        assert calls["count"] == 1


# ---------------------------------------------------------------------------
# Exponential backoff
# ---------------------------------------------------------------------------

class TestExponentialBackoff:
    def test_backoff_delays_are_exponential(self):
        """Delays follow backoff * 2^(attempt-1) pattern."""
        calls = {"count": 0}
        recorded_delays: list[float] = []

        def always_fail():
            calls["count"] += 1
            raise TimeoutError("fail")

        with patch(_SLEEP_TARGET, side_effect=lambda d: recorded_delays.append(d)):
            with pytest.raises(TimeoutError):
                with_retry(always_fail, max_attempts=4, backoff=1.0)

        # 3 sleeps for 4 attempts (no sleep after last failure)
        assert len(recorded_delays) == 3
        # delay = 1.0 * 2^0, 1.0 * 2^1, 1.0 * 2^2
        assert recorded_delays == [1.0, 2.0, 4.0]

    def test_custom_backoff_value(self):
        """Custom backoff base value is respected."""
        recorded_delays: list[float] = []

        def always_fail():
            raise ElementNotFoundError("nope")

        with patch(_SLEEP_TARGET, side_effect=lambda d: recorded_delays.append(d)):
            with pytest.raises(ElementNotFoundError):
                with_retry(always_fail, max_attempts=3, backoff=0.5)

        # delay = 0.5 * 2^0, 0.5 * 2^1
        assert recorded_delays == [0.5, 1.0]


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

class TestRetryLogging:
    def test_logs_each_retry_attempt(self, caplog):
        """Each retry attempt is logged with attempt number and error."""
        calls = {"count": 0}

        def flaky():
            calls["count"] += 1
            if calls["count"] < 3:
                raise TimeoutError("timed out")
            return "ok"

        with patch(_SLEEP_TARGET):
            with caplog.at_level(logging.WARNING, logger=_LOGGER_NAME):
                with_retry(flaky, max_attempts=3)

        assert "Attempt 1/3 failed" in caplog.text
        assert "Attempt 2/3 failed" in caplog.text
        assert "TimeoutError" in caplog.text
        assert "timed out" in caplog.text

    def test_logs_exhaustion_error(self, caplog):
        """Final exhaustion is logged at ERROR level."""
        with patch(_SLEEP_TARGET):
            with caplog.at_level(logging.ERROR, logger=_LOGGER_NAME):
                with pytest.raises(ElementNotFoundError):
                    with_retry(
                        lambda: (_ for _ in ()).throw(ElementNotFoundError("gone")),
                        max_attempts=2,
                    )

        assert "All 2 attempts exhausted" in caplog.text
        assert "ElementNotFoundError" in caplog.text


# ---------------------------------------------------------------------------
# Default parameters
# ---------------------------------------------------------------------------

class TestDefaults:
    def test_default_max_attempts(self):
        """Default max_attempts is 3."""
        calls = {"count": 0}

        def always_fail():
            calls["count"] += 1
            raise TimeoutError("fail")

        with patch(_SLEEP_TARGET):
            with pytest.raises(TimeoutError):
                with_retry(always_fail)

        assert calls["count"] == 3

    def test_default_retryable_includes_timeout_and_element_not_found(self):
        """Default retryable tuple includes TimeoutError and ElementNotFoundError."""
        # TimeoutError is retried
        calls_t = {"count": 0}

        def fail_timeout():
            calls_t["count"] += 1
            raise TimeoutError("t")

        with patch(_SLEEP_TARGET):
            with pytest.raises(TimeoutError):
                with_retry(fail_timeout, max_attempts=2)
        assert calls_t["count"] == 2

        # ElementNotFoundError is retried
        calls_e = {"count": 0}

        def fail_enf():
            calls_e["count"] += 1
            raise ElementNotFoundError("e")

        with patch(_SLEEP_TARGET):
            with pytest.raises(ElementNotFoundError):
                with_retry(fail_enf, max_attempts=2)
        assert calls_e["count"] == 2

    def test_custom_retryable_tuple(self):
        """Custom retryable tuple is respected."""
        calls = {"count": 0}

        def fail_runtime():
            calls["count"] += 1
            raise RuntimeError("custom")

        with patch(_SLEEP_TARGET):
            with pytest.raises(RuntimeError):
                with_retry(fail_runtime, max_attempts=3, retryable=(RuntimeError,))

        assert calls["count"] == 3
