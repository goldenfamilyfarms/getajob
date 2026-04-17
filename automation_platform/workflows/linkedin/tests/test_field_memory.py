"""Tests for LearnedFieldMemory.

Unit tests covering lookup, store, all_entries, label normalization,
per-applicant isolation, upsert behavior, and encryption of sensitive fields.

Validates: Requirements 16.1, 16.2, 16.3, 16.4, 16.5
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from automation_platform.core.models import Base
from automation_platform.core.safety import SafetyController
from automation_platform.workflows.linkedin.field_memory import (
    LearnedFieldMemory,
    normalize_label,
    _is_sensitive,
)
from automation_platform.workflows.linkedin.models import LearnedFieldAnswer


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def session() -> Session:
    """In-memory SQLite session with all tables created."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    sess = factory()
    yield sess
    sess.close()
    engine.dispose()


@pytest.fixture()
def safety() -> SafetyController:
    """SafetyController with a stable encryption key for testing."""
    from cryptography.fernet import Fernet

    key = Fernet.generate_key().decode("ascii")
    return SafetyController(encryption_key=key, confirm_bypass=True)


@pytest.fixture()
def memory(session: Session) -> LearnedFieldMemory:
    """LearnedFieldMemory for applicant 'derrick' without encryption."""
    return LearnedFieldMemory(session, "derrick")


@pytest.fixture()
def encrypted_memory(session: Session, safety: SafetyController) -> LearnedFieldMemory:
    """LearnedFieldMemory for applicant 'derrick' with encryption enabled."""
    return LearnedFieldMemory(session, "derrick", safety=safety)


# ---------------------------------------------------------------------------
# normalize_label — Req 16.1
# ---------------------------------------------------------------------------


class TestNormalizeLabel:
    def test_lowercase(self) -> None:
        assert normalize_label("Work Authorization") == "work authorization"

    def test_strip_whitespace(self) -> None:
        assert normalize_label("  salary  ") == "salary"

    def test_collapse_multiple_spaces(self) -> None:
        assert normalize_label("years  of   experience") == "years of experience"

    def test_remove_trailing_punctuation(self) -> None:
        assert normalize_label("Are you a veteran?") == "are you a veteran"
        assert normalize_label("Salary:") == "salary"
        assert normalize_label("Required*") == "required"
        assert normalize_label("Notice period...") == "notice period"

    def test_combined_normalization(self) -> None:
        assert (
            normalize_label("  Do You  Require  Sponsorship? ")
            == "do you require sponsorship"
        )

    def test_empty_string(self) -> None:
        assert normalize_label("") == ""

    def test_only_punctuation(self) -> None:
        assert normalize_label("???") == ""

    def test_tabs_and_newlines(self) -> None:
        assert normalize_label("work\tauthorization\n") == "work authorization"


# ---------------------------------------------------------------------------
# _is_sensitive
# ---------------------------------------------------------------------------


class TestIsSensitive:
    def test_veteran_is_sensitive(self) -> None:
        assert _is_sensitive("are you a veteran") is True

    def test_disability_is_sensitive(self) -> None:
        assert _is_sensitive("disability status") is True

    def test_protected_veteran_is_sensitive(self) -> None:
        assert _is_sensitive("protected veteran status") is True

    def test_self_identification_is_sensitive(self) -> None:
        assert _is_sensitive("self-identification") is True
        assert _is_sensitive("self identification") is True

    def test_salary_is_not_sensitive(self) -> None:
        assert _is_sensitive("salary") is False

    def test_work_authorization_is_not_sensitive(self) -> None:
        assert _is_sensitive("work authorization") is False


# ---------------------------------------------------------------------------
# LearnedFieldMemory.store + lookup — Req 16.1, 16.2, 16.3
# ---------------------------------------------------------------------------


class TestStoreAndLookup:
    def test_store_and_lookup_basic(self, memory: LearnedFieldMemory, session: Session) -> None:
        memory.store("Work Authorization", "Yes")
        session.commit()

        result = memory.lookup("Work Authorization")
        assert result == "Yes"

    def test_lookup_normalizes_label(self, memory: LearnedFieldMemory, session: Session) -> None:
        memory.store("  Salary? ", "120000")
        session.commit()

        # Different formatting, same normalized key
        assert memory.lookup("salary") == "120000"
        assert memory.lookup("SALARY") == "120000"
        assert memory.lookup("  salary?  ") == "120000"

    def test_lookup_returns_none_for_missing(self, memory: LearnedFieldMemory) -> None:
        assert memory.lookup("nonexistent field") is None

    def test_lookup_returns_none_for_empty_label(self, memory: LearnedFieldMemory) -> None:
        assert memory.lookup("") is None

    def test_store_skips_empty_label(self, memory: LearnedFieldMemory, session: Session) -> None:
        memory.store("", "some value")
        session.commit()
        assert session.query(LearnedFieldAnswer).count() == 0

    def test_upsert_updates_existing(self, memory: LearnedFieldMemory, session: Session) -> None:
        memory.store("Salary", "100000")
        session.commit()

        memory.store("Salary", "120000", confidence="medium")
        session.commit()

        assert memory.lookup("Salary") == "120000"
        assert session.query(LearnedFieldAnswer).count() == 1

        entry = session.query(LearnedFieldAnswer).first()
        assert entry.confidence == "medium"

    def test_store_all_field_types(self, memory: LearnedFieldMemory, session: Session) -> None:
        """Req 16.2 — store answers for all specified field types."""
        fields = {
            "Work Authorization": "Yes",
            "Do you require sponsorship?": "No",
            "Desired Salary": "130000",
            "Years of Experience": "8",
            "Preferred Name": "Derrick",
            "Notice Period": "2 weeks",
            "Current Location": "New York, NY",
            "Willing to Relocate?": "Yes",
        }
        for label, answer in fields.items():
            memory.store(label, answer)
        session.commit()

        for label, expected in fields.items():
            assert memory.lookup(label) == expected


# ---------------------------------------------------------------------------
# Per-applicant isolation — Req 16.4
# ---------------------------------------------------------------------------


class TestApplicantIsolation:
    def test_different_applicants_see_own_answers(self, session: Session) -> None:
        mem_derrick = LearnedFieldMemory(session, "derrick")
        mem_andre = LearnedFieldMemory(session, "andre")

        mem_derrick.store("Salary", "120000")
        mem_andre.store("Salary", "130000")
        session.commit()

        assert mem_derrick.lookup("Salary") == "120000"
        assert mem_andre.lookup("Salary") == "130000"

    def test_applicant_cannot_see_other_entries(self, session: Session) -> None:
        mem_derrick = LearnedFieldMemory(session, "derrick")
        mem_andre = LearnedFieldMemory(session, "andre")

        mem_derrick.store("Notice Period", "2 weeks")
        session.commit()

        assert mem_andre.lookup("Notice Period") is None


# ---------------------------------------------------------------------------
# Encryption of sensitive fields — Req 16.5
# ---------------------------------------------------------------------------


class TestEncryption:
    def test_sensitive_field_encrypted_at_rest(
        self, encrypted_memory: LearnedFieldMemory, session: Session, safety: SafetyController
    ) -> None:
        encrypted_memory.store("Are you a veteran?", "Yes")
        session.commit()

        # Raw DB value should be encrypted (not plaintext "Yes")
        entry = session.query(LearnedFieldAnswer).first()
        assert entry.answer_value != "Yes"

        # But lookup decrypts it
        assert encrypted_memory.lookup("Are you a veteran?") == "Yes"

    def test_disability_field_encrypted(
        self, encrypted_memory: LearnedFieldMemory, session: Session
    ) -> None:
        encrypted_memory.store("Disability Status", "No")
        session.commit()

        entry = session.query(LearnedFieldAnswer).first()
        assert entry.answer_value != "No"
        assert encrypted_memory.lookup("Disability Status") == "No"

    def test_non_sensitive_field_not_encrypted(
        self, encrypted_memory: LearnedFieldMemory, session: Session
    ) -> None:
        encrypted_memory.store("Salary", "120000")
        session.commit()

        entry = session.query(LearnedFieldAnswer).first()
        assert entry.answer_value == "120000"

    def test_no_safety_controller_stores_plaintext(
        self, memory: LearnedFieldMemory, session: Session
    ) -> None:
        """Without SafetyController, even sensitive fields are stored as plaintext."""
        memory.store("Veteran Status", "Yes")
        session.commit()

        entry = session.query(LearnedFieldAnswer).first()
        assert entry.answer_value == "Yes"
        assert memory.lookup("Veteran Status") == "Yes"

    def test_encrypted_upsert_preserves_encryption(
        self, encrypted_memory: LearnedFieldMemory, session: Session
    ) -> None:
        encrypted_memory.store("Are you a veteran?", "No")
        session.commit()

        encrypted_memory.store("Are you a veteran?", "Yes")
        session.commit()

        entry = session.query(LearnedFieldAnswer).first()
        assert entry.answer_value != "Yes"
        assert encrypted_memory.lookup("Are you a veteran?") == "Yes"


# ---------------------------------------------------------------------------
# all_entries — Req 16.1
# ---------------------------------------------------------------------------


class TestAllEntries:
    def test_empty_when_no_entries(self, memory: LearnedFieldMemory) -> None:
        assert memory.all_entries() == []

    def test_returns_all_for_applicant(self, memory: LearnedFieldMemory, session: Session) -> None:
        memory.store("Salary", "120000")
        memory.store("Location", "NYC")
        session.commit()

        entries = memory.all_entries()
        assert len(entries) == 2
        labels = {e["field_label"] for e in entries}
        assert labels == {"salary", "location"}

    def test_entries_contain_expected_keys(self, memory: LearnedFieldMemory, session: Session) -> None:
        memory.store("Salary", "120000")
        session.commit()

        entry = memory.all_entries()[0]
        assert set(entry.keys()) == {"field_label", "answer", "confidence", "created_at", "last_used"}

    def test_does_not_include_other_applicant(self, session: Session) -> None:
        mem_derrick = LearnedFieldMemory(session, "derrick")
        mem_andre = LearnedFieldMemory(session, "andre")

        mem_derrick.store("Salary", "120000")
        mem_andre.store("Salary", "130000")
        session.commit()

        derrick_entries = mem_derrick.all_entries()
        assert len(derrick_entries) == 1
        assert derrick_entries[0]["answer"] == "120000"

    def test_decrypts_sensitive_in_all_entries(
        self, encrypted_memory: LearnedFieldMemory, session: Session
    ) -> None:
        encrypted_memory.store("Veteran Status", "Yes")
        encrypted_memory.store("Salary", "120000")
        session.commit()

        entries = encrypted_memory.all_entries()
        answers = {e["field_label"]: e["answer"] for e in entries}
        assert answers["veteran status"] == "Yes"
        assert answers["salary"] == "120000"

    def test_entries_ordered_by_label(self, memory: LearnedFieldMemory, session: Session) -> None:
        memory.store("Zebra Field", "z")
        memory.store("Alpha Field", "a")
        session.commit()

        entries = memory.all_entries()
        assert entries[0]["field_label"] == "alpha field"
        assert entries[1]["field_label"] == "zebra field"
