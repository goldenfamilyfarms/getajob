"""Alembic environment configuration for the automation platform.

Adds the project root to sys.path so that ``automation_platform.core.models``
is importable, then sets ``target_metadata`` to the shared Base.metadata for
autogenerate support.

Validates: Requirement 9.4
"""

from __future__ import annotations

import sys
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# ---------------------------------------------------------------------------
# Ensure the project root is on sys.path so our package is importable.
# ---------------------------------------------------------------------------
_project_root = str(Path(__file__).resolve().parents[1])
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from automation_platform.core.models import Base  # noqa: E402

# Import workflow models so their tables are registered on Base.metadata
# before autogenerate inspects it.
import automation_platform.workflows.linkedin.models  # noqa: E402, F401
import automation_platform.workflows.book_preparation.models  # noqa: E402, F401
import automation_platform.workflows.notebooklm.models  # noqa: E402, F401
import automation_platform.workflows.daily_synthesis.models  # noqa: E402, F401

# ---------------------------------------------------------------------------
# Alembic Config object — provides access to alembic.ini values.
# ---------------------------------------------------------------------------
config = context.config

# Set target metadata for autogenerate support.
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    Configures the context with just a URL and not an Engine.  Calls to
    ``context.execute()`` emit the given SQL string to the script output.
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    Creates an Engine and associates a connection with the context.
    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
