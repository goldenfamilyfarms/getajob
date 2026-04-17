"""Job Search OS workflow DB models.

Re-exports Job and ApplicationAttempt from the LinkedIn workflow models
(the canonical source) and defines any additional models specific to the
Job Search OS pipeline.

The Job and ApplicationAttempt models are defined in the LinkedIn workflow
(Phase 2) and shared via the database.  This module imports them for
convenience so that Job Search OS code can reference them locally.

Validates: Requirements 31.1, 31.2
"""

from __future__ import annotations

# Re-export LinkedIn models that Job Search OS consumes via the DB.
# No direct workflow coupling — these are shared ORM models.
from automation_platform.workflows.linkedin.models import (
    ApplicationAttempt,
    Job,
)

__all__ = ["ApplicationAttempt", "Job"]
