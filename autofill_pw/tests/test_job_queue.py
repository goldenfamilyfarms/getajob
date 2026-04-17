"""Unit tests for autofill_pw.job_queue module.

Tests cover:
- JobEntry dataclass construction
- load_job_queue: happy path, easy_only filtering, URL construction,
  missing file, invalid JSON, empty queue after filtering
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autofill_pw.job_queue import (
    VALID_JOB_STATUSES,
    JobEntry,
    LiveJobEntry,
    ScrapedJobCard,
    build_live_queue,
    export_queue_summary,
    load_job_queue,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sample_jobs() -> list[dict]:
    """Return a sample list of job entries matching data/job_urls.json format."""
    return [
        {"id": "111", "title": "Software Engineer", "isEasy": True},
        {"id": "222", "title": "Product Manager", "isEasy": False},
        {"id": "333", "title": "Data Analyst", "isEasy": True},
    ]


def _write_jobs(tmp_path: Path, data: list, filename: str = "jobs.json") -> Path:
    """Write *data* as JSON to *tmp_path/filename* and return the path."""
    p = tmp_path / filename
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# JobEntry dataclass
# ---------------------------------------------------------------------------

class TestJobEntryDataclass:
    def test_construction(self):
        entry = JobEntry(
            id="123",
            title="Test Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/123/",
        )
        assert entry.id == "123"
        assert entry.title == "Test Job"
        assert entry.is_easy is True
        assert entry.url == "https://www.linkedin.com/jobs/view/123/"

    def test_equality(self):
        a = JobEntry(id="1", title="A", is_easy=False, url="https://www.linkedin.com/jobs/view/1/")
        b = JobEntry(id="1", title="A", is_easy=False, url="https://www.linkedin.com/jobs/view/1/")
        assert a == b


# ---------------------------------------------------------------------------
# load_job_queue — happy path
# ---------------------------------------------------------------------------

class TestLoadJobQueueHappyPath:
    def test_loads_all_entries(self, tmp_path: Path):
        jobs = _sample_jobs()
        p = _write_jobs(tmp_path, jobs)

        result = load_job_queue(path=p)

        assert len(result) == 3
        assert all(isinstance(e, JobEntry) for e in result)

    def test_url_construction(self, tmp_path: Path):
        jobs = [{"id": "4394482534", "title": "Telesales Agent", "isEasy": True}]
        p = _write_jobs(tmp_path, jobs)

        result = load_job_queue(path=p)

        assert result[0].url == "https://www.linkedin.com/jobs/view/4394482534/"

    def test_fields_mapped_correctly(self, tmp_path: Path):
        jobs = [{"id": "42", "title": "My Job", "isEasy": False}]
        p = _write_jobs(tmp_path, jobs)

        result = load_job_queue(path=p)

        assert result[0].id == "42"
        assert result[0].title == "My Job"
        assert result[0].is_easy is False

    def test_id_coerced_to_string(self, tmp_path: Path):
        """Numeric id values are coerced to strings."""
        jobs = [{"id": 12345, "title": "Numeric ID", "isEasy": True}]
        p = _write_jobs(tmp_path, jobs)

        result = load_job_queue(path=p)

        assert result[0].id == "12345"
        assert result[0].url == "https://www.linkedin.com/jobs/view/12345/"


# ---------------------------------------------------------------------------
# load_job_queue — easy_only filter
# ---------------------------------------------------------------------------

class TestLoadJobQueueEasyOnly:
    def test_filters_to_easy_only(self, tmp_path: Path):
        jobs = _sample_jobs()
        p = _write_jobs(tmp_path, jobs)

        result = load_job_queue(path=p, easy_only=True)

        assert len(result) == 2
        assert all(e.is_easy for e in result)

    def test_easy_only_preserves_all_easy_entries(self, tmp_path: Path):
        jobs = _sample_jobs()
        p = _write_jobs(tmp_path, jobs)

        result = load_job_queue(path=p, easy_only=True)
        easy_ids = {e.id for e in result}

        assert "111" in easy_ids
        assert "333" in easy_ids

    def test_no_filter_returns_all(self, tmp_path: Path):
        jobs = _sample_jobs()
        p = _write_jobs(tmp_path, jobs)

        result = load_job_queue(path=p, easy_only=False)

        assert len(result) == 3


# ---------------------------------------------------------------------------
# load_job_queue — error cases
# ---------------------------------------------------------------------------

class TestLoadJobQueueErrors:
    def test_missing_file_exits(self, tmp_path: Path):
        with pytest.raises(SystemExit, match="file not found"):
            load_job_queue(path=tmp_path / "nonexistent.json")

    def test_invalid_json_exits(self, tmp_path: Path):
        p = tmp_path / "bad.json"
        p.write_text("{not valid json", encoding="utf-8")

        with pytest.raises(SystemExit, match="failed to parse"):
            load_job_queue(path=p)

    def test_non_array_json_exits(self, tmp_path: Path):
        p = tmp_path / "obj.json"
        p.write_text('{"key": "value"}', encoding="utf-8")

        with pytest.raises(SystemExit, match="expected a JSON array"):
            load_job_queue(path=p)

    def test_empty_list_exits(self, tmp_path: Path):
        p = _write_jobs(tmp_path, [])

        with pytest.raises(SystemExit, match="no jobs matched"):
            load_job_queue(path=p)

    def test_empty_after_easy_filter_exits(self, tmp_path: Path):
        """All entries are non-easy, so easy_only filter yields empty list."""
        jobs = [
            {"id": "1", "title": "Job A", "isEasy": False},
            {"id": "2", "title": "Job B", "isEasy": False},
        ]
        p = _write_jobs(tmp_path, jobs)

        with pytest.raises(SystemExit, match="no jobs matched"):
            load_job_queue(path=p, easy_only=True)


# ---------------------------------------------------------------------------
# Helpers for build_live_queue tests
# ---------------------------------------------------------------------------

def _make_card(
    job_id: str = "100",
    title: str = "Engineer",
    company: str = "Acme",
    location: str = "Remote",
    apply_type: str = "external",
) -> ScrapedJobCard:
    """Create a ScrapedJobCard with sensible defaults."""
    return ScrapedJobCard(
        job_id=job_id,
        title=title,
        company=company,
        location=location,
        apply_type=apply_type,
        linkedin_url=f"https://www.linkedin.com/jobs/view/{job_id}/",
    )


def _sample_cards() -> list[ScrapedJobCard]:
    """Return a mixed list of easy_apply and external cards."""
    return [
        _make_card(job_id="1", title="Frontend Dev", apply_type="easy_apply"),
        _make_card(job_id="2", title="Backend Dev", apply_type="external"),
        _make_card(job_id="3", title="Data Scientist", apply_type="easy_apply"),
        _make_card(job_id="4", title="DevOps Engineer", apply_type="external"),
    ]


# ---------------------------------------------------------------------------
# build_live_queue — happy path
# ---------------------------------------------------------------------------

class TestBuildLiveQueueHappyPath:
    def test_converts_all_cards(self):
        cards = _sample_cards()
        result = build_live_queue(cards)

        assert len(result) == 4
        assert all(isinstance(e, LiveJobEntry) for e in result)

    def test_preserves_fields(self):
        card = _make_card(
            job_id="42",
            title="My Job",
            company="BigCo",
            location="NYC",
            apply_type="external",
        )
        result = build_live_queue([card])

        entry = result[0]
        assert entry.id == "42"
        assert entry.title == "My Job"
        assert entry.company == "BigCo"
        assert entry.location == "NYC"
        assert entry.apply_type == "external"
        assert entry.linkedin_url == "https://www.linkedin.com/jobs/view/42/"

    def test_initial_status_is_pending(self):
        result = build_live_queue([_make_card()])
        assert all(e.status == "pending" for e in result)

    def test_initial_external_url_is_empty(self):
        result = build_live_queue([_make_card()])
        assert all(e.external_url == "" for e in result)

    def test_preserves_order(self):
        cards = _sample_cards()
        result = build_live_queue(cards)
        assert [e.id for e in result] == ["1", "2", "3", "4"]


# ---------------------------------------------------------------------------
# build_live_queue — easy_only filter
# ---------------------------------------------------------------------------

class TestBuildLiveQueueEasyOnly:
    def test_filters_to_easy_apply(self):
        cards = _sample_cards()
        result = build_live_queue(cards, easy_only=True)

        assert len(result) == 2
        assert all(e.apply_type == "easy_apply" for e in result)

    def test_easy_only_preserves_correct_ids(self):
        cards = _sample_cards()
        result = build_live_queue(cards, easy_only=True)
        assert {e.id for e in result} == {"1", "3"}


# ---------------------------------------------------------------------------
# build_live_queue — external_only filter
# ---------------------------------------------------------------------------

class TestBuildLiveQueueExternalOnly:
    def test_filters_to_external(self):
        cards = _sample_cards()
        result = build_live_queue(cards, external_only=True)

        assert len(result) == 2
        assert all(e.apply_type == "external" for e in result)

    def test_external_only_preserves_correct_ids(self):
        cards = _sample_cards()
        result = build_live_queue(cards, external_only=True)
        assert {e.id for e in result} == {"2", "4"}


# ---------------------------------------------------------------------------
# build_live_queue — combined filters
# ---------------------------------------------------------------------------

class TestBuildLiveQueueCombinedFilters:
    def test_both_filters_exits_when_no_overlap(self):
        """easy_only + external_only with no overlap yields empty queue."""
        cards = _sample_cards()
        with pytest.raises(SystemExit, match="no jobs matched"):
            build_live_queue(cards, easy_only=True, external_only=True)


# ---------------------------------------------------------------------------
# build_live_queue — error cases
# ---------------------------------------------------------------------------

class TestBuildLiveQueueErrors:
    def test_empty_input_exits(self):
        with pytest.raises(SystemExit, match="no jobs matched"):
            build_live_queue([])

    def test_easy_only_no_match_exits(self):
        cards = [_make_card(apply_type="external")]
        with pytest.raises(SystemExit, match="no jobs matched"):
            build_live_queue(cards, easy_only=True)

    def test_external_only_no_match_exits(self):
        cards = [_make_card(apply_type="easy_apply")]
        with pytest.raises(SystemExit, match="no jobs matched"):
            build_live_queue(cards, external_only=True)


# ---------------------------------------------------------------------------
# Helpers for export_queue_summary tests
# ---------------------------------------------------------------------------

def _make_live_entry(
    id: str = "100",
    title: str = "Engineer",
    company: str = "Acme",
    location: str = "Remote",
    apply_type: str = "external",
    linkedin_url: str = "",
    external_url: str = "",
    status: str = "pending",
) -> LiveJobEntry:
    """Create a LiveJobEntry with sensible defaults."""
    return LiveJobEntry(
        id=id,
        title=title,
        company=company,
        location=location,
        apply_type=apply_type,
        linkedin_url=linkedin_url or f"https://www.linkedin.com/jobs/view/{id}/",
        external_url=external_url,
        status=status,
    )


# ---------------------------------------------------------------------------
# export_queue_summary — happy path
# ---------------------------------------------------------------------------

class TestExportQueueSummaryHappyPath:
    def test_writes_valid_json(self, tmp_path: Path):
        queue = [_make_live_entry(id="1")]
        out = tmp_path / "summary.json"
        export_queue_summary(queue, "https://linkedin.com/jobs/search/?q=dev", out)

        data = json.loads(out.read_text(encoding="utf-8"))
        assert isinstance(data, dict)

    def test_search_url_preserved(self, tmp_path: Path):
        url = "https://linkedin.com/jobs/search/?keywords=python"
        out = tmp_path / "summary.json"
        export_queue_summary([_make_live_entry()], url, out)

        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["search_url"] == url

    def test_scraped_at_is_iso_utc(self, tmp_path: Path):
        out = tmp_path / "summary.json"
        export_queue_summary([_make_live_entry()], "https://example.com", out)

        data = json.loads(out.read_text(encoding="utf-8"))
        # Should be a valid ISO 8601 string with UTC offset
        assert "T" in data["scraped_at"]
        assert "+" in data["scraped_at"] or "Z" in data["scraped_at"]

    def test_total_discovered_matches_queue_length(self, tmp_path: Path):
        queue = [_make_live_entry(id=str(i)) for i in range(5)]
        out = tmp_path / "summary.json"
        export_queue_summary(queue, "https://example.com", out)

        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["total_discovered"] == 5

    def test_jobs_array_contains_all_entries(self, tmp_path: Path):
        queue = [
            _make_live_entry(id="1", title="Job A"),
            _make_live_entry(id="2", title="Job B"),
        ]
        out = tmp_path / "summary.json"
        export_queue_summary(queue, "https://example.com", out)

        data = json.loads(out.read_text(encoding="utf-8"))
        assert len(data["jobs"]) == 2
        assert data["jobs"][0]["id"] == "1"
        assert data["jobs"][1]["title"] == "Job B"

    def test_job_fields_serialized(self, tmp_path: Path):
        entry = _make_live_entry(
            id="42",
            title="Dev",
            company="BigCo",
            location="NYC",
            apply_type="external",
            external_url="https://bigco.com/apply",
            status="direct_apply_completed",
        )
        out = tmp_path / "summary.json"
        export_queue_summary([entry], "https://example.com", out)

        job = json.loads(out.read_text(encoding="utf-8"))["jobs"][0]
        assert job["id"] == "42"
        assert job["title"] == "Dev"
        assert job["company"] == "BigCo"
        assert job["location"] == "NYC"
        assert job["apply_type"] == "external"
        assert job["external_url"] == "https://bigco.com/apply"
        assert job["status"] == "direct_apply_completed"


# ---------------------------------------------------------------------------
# export_queue_summary — summary counts
# ---------------------------------------------------------------------------

class TestExportQueueSummaryCounts:
    def test_summary_counts_match_status_distribution(self, tmp_path: Path):
        queue = [
            _make_live_entry(id="1", status="pending"),
            _make_live_entry(id="2", status="pending"),
            _make_live_entry(id="3", status="direct_apply_completed"),
            _make_live_entry(id="4", status="sign_in_required"),
            _make_live_entry(id="5", status="unknown"),
        ]
        out = tmp_path / "summary.json"
        export_queue_summary(queue, "https://example.com", out)

        summary = json.loads(out.read_text(encoding="utf-8"))["summary"]
        assert summary["pending"] == 2
        assert summary["direct_apply_completed"] == 1
        assert summary["sign_in_required"] == 1
        assert summary["unknown"] == 1
        assert summary["direct_apply_failed"] == 0
        assert summary["account_creation_required"] == 0
        assert summary["no_apply_button"] == 0
        assert summary["timeout"] == 0

    def test_summary_includes_all_valid_statuses(self, tmp_path: Path):
        out = tmp_path / "summary.json"
        export_queue_summary([_make_live_entry()], "https://example.com", out)

        summary = json.loads(out.read_text(encoding="utf-8"))["summary"]
        for status in VALID_JOB_STATUSES:
            assert status in summary

    def test_summary_counts_sum_equals_total(self, tmp_path: Path):
        queue = [
            _make_live_entry(id="1", status="pending"),
            _make_live_entry(id="2", status="direct_apply_completed"),
            _make_live_entry(id="3", status="timeout"),
        ]
        out = tmp_path / "summary.json"
        export_queue_summary(queue, "https://example.com", out)

        data = json.loads(out.read_text(encoding="utf-8"))
        assert sum(data["summary"].values()) == data["total_discovered"]

    def test_empty_queue(self, tmp_path: Path):
        out = tmp_path / "summary.json"
        export_queue_summary([], "https://example.com", out)

        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["total_discovered"] == 0
        assert data["jobs"] == []
        assert all(v == 0 for v in data["summary"].values())


# ---------------------------------------------------------------------------
# export_queue_summary — file handling
# ---------------------------------------------------------------------------

class TestExportQueueSummaryFileHandling:
    def test_creates_parent_directories(self, tmp_path: Path):
        out = tmp_path / "nested" / "dir" / "summary.json"
        export_queue_summary([_make_live_entry()], "https://example.com", out)

        assert out.exists()

    def test_overwrites_existing_file(self, tmp_path: Path):
        out = tmp_path / "summary.json"
        out.write_text("old content", encoding="utf-8")

        export_queue_summary([_make_live_entry()], "https://example.com", out)

        data = json.loads(out.read_text(encoding="utf-8"))
        assert "search_url" in data
