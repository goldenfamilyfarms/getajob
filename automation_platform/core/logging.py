"""Structured per-workflow logging.

Each workflow gets its own :class:`logging.Logger` (named
``autoplatform.<workflow_name>``) with a dedicated file handler writing to
``logs/{workflow_name}_{date}.log``.  Multiple workflows running in the same
process route to separate log files because each logger has its own handler
set.

Log format::

    {ISO-8601 timestamp} | {LEVEL} | {workflow_name} | {message}

Validates: Requirements 3.1–3.5
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

_LOGGER_NAMESPACE = "autoplatform"

_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(workflow_name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"


class _WorkflowFilter(logging.Filter):
    """Inject *workflow_name* into every log record."""

    def __init__(self, workflow_name: str) -> None:
        super().__init__()
        self._workflow_name = workflow_name

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        record.workflow_name = self._workflow_name  # type: ignore[attr-defined]
        return True


def setup_workflow_logger(
    workflow_name: str,
    log_dir: Path,
    level: str = "INFO",
    also_stdout: bool = True,
) -> logging.Logger:
    """Create (or retrieve) a per-workflow logger.

    Parameters
    ----------
    workflow_name:
        Short identifier for the workflow (e.g. ``"linkedin"``).
    log_dir:
        Directory where log files are written.  Created if it does not exist.
    level:
        Logging level name (``"DEBUG"``, ``"INFO"``, ``"WARNING"``, etc.).
    also_stdout:
        When *True* a :class:`logging.StreamHandler` is added so that log
        entries also appear on stdout for interactive use.

    Returns
    -------
    logging.Logger
        A logger named ``autoplatform.<workflow_name>`` with the appropriate
        handlers attached.
    """
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    logger_name = f"{_LOGGER_NAMESPACE}.{workflow_name}"
    logger = logging.getLogger(logger_name)

    # Avoid duplicate handlers when called more than once for the same
    # workflow (e.g. in tests or interactive sessions).
    if logger.handlers:
        return logger

    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)

    # Prevent propagation to the root logger so that multiple workflows
    # in the same process don't leak into each other's output.
    logger.propagate = False

    formatter = logging.Formatter(fmt=_LOG_FORMAT, datefmt=_DATE_FORMAT)
    wf_filter = _WorkflowFilter(workflow_name)

    # --- File handler: logs/{workflow_name}_{YYYY-MM-DD}.log ---
    today = date.today().isoformat()
    log_file = log_dir / f"{workflow_name}_{today}.log"
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)
    file_handler.addFilter(wf_filter)
    logger.addHandler(file_handler)

    # --- Stdout handler (optional) ---
    if also_stdout:
        stream_handler = logging.StreamHandler()
        stream_handler.setLevel(numeric_level)
        stream_handler.setFormatter(formatter)
        stream_handler.addFilter(wf_filter)
        logger.addHandler(stream_handler)

    return logger
