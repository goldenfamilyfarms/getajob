"""SQLAlchemy engine, session factory, and table management.

Provides :class:`DatabaseManager` — the single entry point for database
access across the platform.  Uses SQLite with WAL mode enabled for
concurrent read access from multiple workflow runs.

Validates: Requirements 9.1, 9.5, 9.6
"""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from automation_platform.core.models import Base

logger = logging.getLogger(__name__)


def _enable_wal(dbapi_conn: object, _connection_record: object) -> None:
    """Enable WAL journal mode on every new SQLite connection.

    WAL (Write-Ahead Logging) allows concurrent readers while a single
    writer holds the lock — exactly what we need for multiple workflow
    runs reading the DB simultaneously.
    """
    cursor = dbapi_conn.cursor()  # type: ignore[union-attr]
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


class DatabaseError(Exception):
    """Raised when a database operation fails.

    Attributes
    ----------
    operation : str
        The operation that failed (e.g. ``"create_tables"``, ``"get_session"``).
    table_name : str | None
        The table involved, if applicable.
    reason : str
        Human-readable failure description.
    """

    def __init__(
        self,
        operation: str,
        reason: str,
        table_name: str | None = None,
    ) -> None:
        self.operation = operation
        self.table_name = table_name
        self.reason = reason
        detail = f"table={table_name}, " if table_name else ""
        super().__init__(f"DatabaseError({operation}): {detail}{reason}")


class DatabaseManager:
    """SQLAlchemy engine + session factory for the platform.

    Parameters
    ----------
    db_path:
        Path to the SQLite database file.  Parent directories are created
        automatically if they don't exist.
    """

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)

        self._engine: Engine = create_engine(
            f"sqlite:///{db_path}",
            echo=False,
        )
        # Register WAL pragma on every new raw DBAPI connection.
        event.listen(self._engine, "connect", _enable_wal)

        self._session_factory: sessionmaker[Session] = sessionmaker(
            bind=self._engine,
            expire_on_commit=False,
        )

        logger.info("DatabaseManager initialised — %s", db_path)

    # -- public API ---------------------------------------------------------

    @property
    def engine(self) -> Engine:
        """The underlying SQLAlchemy engine."""
        return self._engine

    def create_tables(self) -> None:
        """Create all tables defined on :data:`Base.metadata`.

        Safe to call multiple times — existing tables are not recreated.
        """
        try:
            Base.metadata.create_all(self._engine)
            logger.info("Database tables created / verified.")
        except Exception as exc:
            raise DatabaseError(
                operation="create_tables",
                reason=str(exc),
            ) from exc

    def get_session(self) -> Session:
        """Return a new :class:`Session` bound to the platform engine.

        Callers are responsible for committing / closing the session,
        ideally via a context manager::

            with db.get_session() as session:
                session.add(record)
                session.commit()
        """
        try:
            return self._session_factory()
        except Exception as exc:
            raise DatabaseError(
                operation="get_session",
                reason=str(exc),
            ) from exc

    def migrate(self) -> None:
        """Placeholder for Alembic-based schema migrations (Task 1.14).

        Currently a no-op.  When Alembic is configured this method will
        invoke ``alembic upgrade head`` programmatically.
        """
        logger.info("migrate() called — no-op until Alembic is configured (Task 1.14).")

    def close(self) -> None:
        """Dispose of the engine and release all connections."""
        self._engine.dispose()
        logger.info("DatabaseManager closed.")
