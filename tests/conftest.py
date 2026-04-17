"""Shared test fixtures for automation platform workflow tests."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from automation_platform.core.models import Base


@pytest.fixture
def in_memory_db():
    """Create an in-memory SQLite database with all tables."""
    engine = create_engine("sqlite:///:memory:")

    # Enable WAL-like behavior for consistency with production
    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    # Import all models so their tables get created
    import automation_platform.core.models  # noqa: F401
    try:
        import automation_platform.workflows.linkedin.models  # noqa: F401
    except ImportError:
        pass
    try:
        import automation_platform.workflows.daily_synthesis.models  # noqa: F401
    except ImportError:
        pass

    Base.metadata.create_all(engine)
    return engine


@pytest.fixture
def db_session(in_memory_db):
    """Create a fresh database session for each test."""
    SessionLocal = sessionmaker(bind=in_memory_db, expire_on_commit=False)
    session = SessionLocal()
    yield session
    session.rollback()
    session.close()


@pytest.fixture
def sample_config_path(tmp_path):
    """Create a sample applicant config JSON file."""
    config = {
        "first_name": "Test",
        "last_name": "User",
        "email": "test@example.com",
        "phone": "5551234567",
        "resume_path": "./test_resume.pdf",
        "location": "Austin, TX",
        "country": "United States",
        "custom_answers": {
            "authorized.*work": "Yes",
            "visa.*sponsor": "No",
        },
    }
    config_file = tmp_path / "test_config.json"
    config_file.write_text(json.dumps(config, indent=2))
    # Create a dummy resume file
    (tmp_path / "test_resume.pdf").write_bytes(b"%PDF-1.4 dummy")
    return config_file


@pytest.fixture
def mock_notion_client():
    """Mock Notion API client."""
    client = MagicMock()
    client.create_page.return_value = {"id": "mock-page-id"}
    client.update_page.return_value = {"id": "mock-page-id"}
    client.query_database.return_value = {"results": []}
    return client


@pytest.fixture
def sample_activities():
    """Sample normalized activities for daily synthesis tests."""
    return [
        {
            "source": "git",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "category": "development",
            "title": "feat: add user authentication",
            "description": "Implemented JWT-based auth flow",
            "metadata": {"repo": "myapp", "branch": "main"},
        },
        {
            "source": "meeting",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "category": "collaboration",
            "title": "Sprint Planning",
            "description": "Planned sprint 12 tasks",
            "metadata": {"attendees": 5},
        },
    ]


@pytest.fixture
def output_dir(tmp_path):
    """Temporary output directory for workflow artifacts."""
    out = tmp_path / "output"
    out.mkdir()
    return out
