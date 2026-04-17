"""Tests for the autofill_pw DB bridge.

Covers no-DB mode, upsert idempotence, and attempt recording.
"""

from __future__ import annotations

import pytest

from autofill_pw.db_bridge import DBBridge


class TestDBBridgeNoDB:
    """Test DB bridge behavior when no database is available."""

    def test_no_db_url_sets_unavailable(self):
        bridge = DBBridge()
        assert not bridge.available

    def test_upsert_returns_none_without_db(self):
        bridge = DBBridge()
        result = bridge.upsert_job("Acme", "SWE", "https://example.com/1")
        assert result is None

    def test_record_attempt_noop_without_db(self):
        bridge = DBBridge()
        # Should not raise
        bridge.record_attempt(1, "derrick", "external_ats", "pending")

    def test_close_noop_without_db(self):
        bridge = DBBridge()
        bridge.close()  # Should not raise


class TestDBBridgeWithDB:
    """Test DB bridge with an in-memory SQLite database."""

    @pytest.fixture
    def bridge(self, in_memory_db):
        """Create a DB bridge connected to the in-memory test database."""
        # Create tables
        from automation_platform.core.models import Base
        from automation_platform.workflows.linkedin.models import Job, ApplicationAttempt  # noqa: F401
        Base.metadata.create_all(in_memory_db)

        b = DBBridge()
        # Override the session to use our test engine
        from sqlalchemy.orm import Session
        b._session = Session(in_memory_db)
        b._available = True
        yield b
        b.close()

    def test_upsert_creates_job(self, bridge):
        job_id = bridge.upsert_job("Acme", "SWE", "https://example.com/job/1")
        assert job_id is not None
        assert isinstance(job_id, int)

    def test_upsert_idempotent(self, bridge):
        id1 = bridge.upsert_job("Acme", "SWE", "https://example.com/job/2")
        id2 = bridge.upsert_job("Acme Corp", "Software Engineer", "https://example.com/job/2")
        assert id1 == id2

    def test_record_attempt_creates_record(self, bridge):
        job_id = bridge.upsert_job("Beta", "SRE", "https://example.com/job/3")
        # Should not raise
        bridge.record_attempt(job_id, "derrick", "external_ats", "direct_apply_completed")
