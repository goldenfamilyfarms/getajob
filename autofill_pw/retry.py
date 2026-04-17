"""Re-exports from the shared retry module. Backward-compatible."""

import time  # noqa: F401 — kept so existing patches against autofill_pw.retry.time.sleep still resolve

from automation_platform.core.retry import ElementNotFoundError, with_retry

__all__ = ["ElementNotFoundError", "with_retry"]
