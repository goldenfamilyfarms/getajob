"""Unit tests for autofill_pw.cli module.

Tests cover:
- parse_args: default values, custom config, --dry-run, --easy-only, combinations
- run: orchestration flow with fake browser, dry-run mode, error handling,
  config path resolution, missing config, missing browser, batch processing
- _process_job: navigation failure, no apply button, unexpected errors,
  dry-run mode
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from autofill_pw.cli import _process_job, parse_args, run
from autofill_pw.config import ApplicantConfig
from autofill_pw.models import FillResult


# ---------------------------------------------------------------------------
# Fake browser for testing
# ---------------------------------------------------------------------------

@dataclass
class FakeBrowser:
    """Lightweight fake implementing the BrowserAdapter protocol."""

    navigate_calls: list[str] = field(default_factory=list)
    click_calls: list[str] = field(default_factory=list)
    type_calls: list[tuple[str, str]] = field(default_factory=list)
    select_option_calls: list[tuple[str, str]] = field(default_factory=list)
    triple_click_calls: list[str] = field(default_factory=list)

    snapshot_return: dict = field(default_factory=dict)
    snapshot_sequence: list[dict] | None = None
    _snapshot_index: int = 0

    navigate_error: Exception | None = None
    click_error: Exception | None = None

    def navigate(self, url: str) -> None:
        self.navigate_calls.append(url)
        if self.navigate_error:
            raise self.navigate_error

    def click(self, ref: str) -> None:
        self.click_calls.append(ref)
        if self.click_error:
            raise self.click_error

    def type(self, ref: str, text: str) -> None:
        self.type_calls.append((ref, text))

    def select_option(self, ref: str, value: str) -> None:
        self.select_option_calls.append((ref, value))

    def snapshot(self) -> dict:
        if self.snapshot_sequence:
            idx = min(self._snapshot_index, len(self.snapshot_sequence) - 1)
            self._snapshot_index += 1
            return self.snapshot_sequence[idx]
        return self.snapshot_return

    def triple_click(self, ref: str) -> None:
        self.triple_click_calls.append(ref)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_config(**overrides) -> ApplicantConfig:
    """Create a minimal valid ApplicantConfig for testing."""
    defaults = dict(
        first_name="Test",
        last_name="User",
        email="test@example.com",
        phone="5551234567",
        resume_path="/tmp/resume.pdf",
    )
    defaults.update(overrides)
    return ApplicantConfig(**defaults)


def _write_config(tmp_path: Path, **overrides) -> Path:
    """Write a minimal valid config JSON file and return its path."""
    data = {
        "first_name": "Test",
        "last_name": "User",
        "email": "test@example.com",
        "phone": "5551234567",
        "resume_path": "./resume.pdf",
    }
    data.update(overrides)
    config_file = tmp_path / "test_config.json"
    config_file.write_text(json.dumps(data), encoding="utf-8")
    # Also create the resume file so path resolution doesn't fail
    (tmp_path / "resume.pdf").write_text("fake pdf", encoding="utf-8")
    return config_file


def _write_job_queue(tmp_path: Path, jobs: list[dict] | None = None) -> Path:
    """Write a job queue JSON file and return its path."""
    if jobs is None:
        jobs = [
            {"id": "111", "title": "Software Engineer", "isEasy": True},
            {"id": "222", "title": "Data Analyst", "isEasy": False},
        ]
    queue_dir = tmp_path / "data"
    queue_dir.mkdir(parents=True, exist_ok=True)
    queue_file = queue_dir / "job_urls.json"
    queue_file.write_text(json.dumps(jobs), encoding="utf-8")
    return queue_file


# ---------------------------------------------------------------------------
# parse_args
# ---------------------------------------------------------------------------

class TestParseArgs:
    """Tests for parse_args."""

    def test_defaults(self):
        args = parse_args([])
        assert args.config == "applicant_config.json"
        assert args.dry_run is False
        assert args.easy_only is False

    def test_custom_config(self):
        args = parse_args(["--config", "andre_applicant_config.json"])
        assert args.config == "andre_applicant_config.json"

    def test_dry_run_flag(self):
        args = parse_args(["--dry-run"])
        assert args.dry_run is True

    def test_easy_only_flag(self):
        args = parse_args(["--easy-only"])
        assert args.easy_only is True

    def test_all_flags_combined(self):
        args = parse_args([
            "--config", "my_config.json",
            "--dry-run",
            "--easy-only",
        ])
        assert args.config == "my_config.json"
        assert args.dry_run is True
        assert args.easy_only is True

    def test_config_with_path(self):
        args = parse_args(["--config", "/home/user/configs/andre.json"])
        assert args.config == "/home/user/configs/andre.json"

    def test_no_args_uses_defaults(self):
        # Pass empty list instead of None to avoid reading sys.argv
        args = parse_args([])
        assert args.config == "applicant_config.json"
        assert args.dry_run is False
        assert args.easy_only is False

    # -- Discovery-mode arguments (--search-url, --max-pages, --external-only) --

    def test_search_url_default_is_none(self):
        args = parse_args([])
        assert args.search_url is None

    def test_search_url_provided(self):
        url = "https://www.linkedin.com/jobs/search/?keywords=python"
        args = parse_args(["--search-url", url])
        assert args.search_url == url

    def test_max_pages_default_is_3(self):
        args = parse_args([])
        assert args.max_pages == 3

    def test_max_pages_custom_value(self):
        args = parse_args(["--max-pages", "10"])
        assert args.max_pages == 10

    def test_max_pages_is_int(self):
        args = parse_args(["--max-pages", "5"])
        assert isinstance(args.max_pages, int)

    def test_external_only_default_is_false(self):
        args = parse_args([])
        assert args.external_only is False

    def test_external_only_flag(self):
        args = parse_args(["--external-only"])
        assert args.external_only is True

    def test_all_discovery_args_combined(self):
        args = parse_args([
            "--search-url", "https://www.linkedin.com/jobs/search/?keywords=dev",
            "--max-pages", "5",
            "--external-only",
            "--config", "my_config.json",
            "--dry-run",
            "--easy-only",
        ])
        assert args.search_url == "https://www.linkedin.com/jobs/search/?keywords=dev"
        assert args.max_pages == 5
        assert args.external_only is True
        assert args.config == "my_config.json"
        assert args.dry_run is True
        assert args.easy_only is True

    def test_discovery_args_preserve_existing_defaults(self):
        """New discovery args don't break existing argument defaults."""
        args = parse_args(["--search-url", "https://example.com"])
        assert args.config == "applicant_config.json"
        assert args.dry_run is False
        assert args.easy_only is False
        assert args.max_pages == 3
        assert args.external_only is False


# ---------------------------------------------------------------------------
# _process_job
# ---------------------------------------------------------------------------

class TestProcessJob:
    """Tests for _process_job."""

    def test_navigation_failure_records_failed_result(self):
        """When navigation fails, the report contains a failed result."""
        browser = FakeBrowser(
            navigate_error=TimeoutError("page load exceeded 30s"),
        )
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="123",
            title="Test Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/123/",
        )
        config = _make_config()

        report = _process_job(
            job, config, "/tmp/config.json", browser=browser, dry_run=False
        )

        assert report.job_url == job.url
        assert report.job_title == job.title
        assert report.config_path == "/tmp/config.json"
        assert len(report.failed) >= 1
        assert any("timeout" in (r.error or "") for r in report.results)

    def test_no_apply_button_records_skipped(self):
        """When no apply button is found, the report records a skipped result."""
        # Snapshot with no apply button
        snap = {
            "role": "document",
            "name": "Job Page",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Save", "ref": "b1"},
            ],
        }
        browser = FakeBrowser(snapshot_return=snap)
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="456",
            title="No Apply Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/456/",
        )
        config = _make_config()

        report = _process_job(
            job, config, "/tmp/config.json", browser=browser, dry_run=False
        )

        assert len(report.skipped) >= 1
        assert any("no apply button" in (r.error or "") for r in report.results)

    def test_successful_navigation_and_apply(self):
        """When navigation and apply succeed, fields are scanned and filled."""
        initial_snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {
            "role": "dialog",
            "name": "Application Form",
            "ref": "form1",
            "children": [
                {"role": "textbox", "name": "First Name", "ref": "t1"},
            ],
        }
        # Snapshots: navigate→initial, apply_click→form, multipage→form,
        # post-fill→form (no nav button → done)
        browser = FakeBrowser(
            snapshot_sequence=[initial_snap, form_snap, form_snap, form_snap],
        )
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="789",
            title="Good Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/789/",
        )
        config = _make_config()

        report = _process_job(
            job, config, "/tmp/config.json", browser=browser, dry_run=False
        )

        assert report.job_url == job.url
        assert report.job_title == job.title
        # Should have navigated and clicked apply
        assert "https://www.linkedin.com/jobs/view/789/" in browser.navigate_calls
        assert "b1" in browser.click_calls
        # The "First Name" field should have been filled with config value
        assert any(r.field_name == "First Name" and r.status == "success"
                    for r in report.results)
        assert any(r.source == "standard" for r in report.results)

    def test_unexpected_error_caught_and_recorded(self):
        """Unexpected errors are caught and recorded in the report."""

        class ExplodingBrowser:
            """Browser that succeeds navigation but explodes on snapshot
            with a non-standard error that _process_job's outer handler catches."""

            def navigate(self, url: str) -> None:
                pass  # navigation succeeds

            def click(self, ref: str) -> None:
                pass

            def type(self, ref: str, text: str) -> None:
                pass

            def select_option(self, ref: str, value: str) -> None:
                pass

            def snapshot(self) -> dict:
                # First snapshot call (from navigate_to_job) succeeds
                # but returns a snapshot with an apply button.
                # The second snapshot (from find_and_click_apply_button)
                # will raise a KeyboardInterrupt-like error that
                # navigate_to_job doesn't catch.
                raise KeyboardInterrupt("unexpected crash")

            def triple_click(self, ref: str) -> None:
                pass

        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="999",
            title="Crash Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/999/",
        )
        config = _make_config()

        # KeyboardInterrupt is not caught by navigate_to_job's except Exception,
        # but _process_job catches Exception. Let's use a different approach:
        # a browser where navigate succeeds but the apply-button click raises
        # an error that propagates past navigate_to_job and find_and_click.

        class LateExplodingBrowser:
            """Browser that works for navigation but crashes during apply click
            with an error that find_and_click_apply_button doesn't handle."""

            _snapshot_count = 0

            def navigate(self, url: str) -> None:
                pass

            def click(self, ref: str) -> None:
                # Crash on the apply button click
                raise RuntimeError("browser crashed during click")

            def type(self, ref: str, text: str) -> None:
                pass

            def select_option(self, ref: str, value: str) -> None:
                pass

            def snapshot(self) -> dict:
                return {
                    "role": "document",
                    "name": "",
                    "ref": "root",
                    "children": [
                        {"role": "button", "name": "Easy Apply", "ref": "b1"},
                    ],
                }

            def triple_click(self, ref: str) -> None:
                pass

        report = _process_job(
            job, config, "/tmp/config.json",
            browser=LateExplodingBrowser(), dry_run=False,
        )

        assert len(report.failed) >= 1
        assert any("unexpected error" in (r.error or "") for r in report.results)

    def test_dry_run_navigates_but_skips_fill(self):
        """In dry-run mode, navigation happens but fields are scanned without filling."""
        initial_snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {
            "role": "dialog",
            "name": "Form",
            "ref": "form1",
            "children": [
                {"role": "textbox", "name": "First Name", "ref": "t1"},
            ],
        }
        # Snapshots: navigate→initial, apply_click→form, multipage→form,
        # post-fill→form (no nav button → done)
        browser = FakeBrowser(
            snapshot_sequence=[initial_snap, form_snap, form_snap, form_snap],
        )
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="100",
            title="Dry Run Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/100/",
        )
        config = _make_config()

        report = _process_job(
            job, config, "/tmp/config.json", browser=browser, dry_run=True
        )

        assert report.job_url == job.url
        # Navigation should still happen
        assert job.url in browser.navigate_calls
        # In dry-run mode, fields are scanned and matched but not filled
        # The "First Name" field should be recorded as skipped (dry-run)
        assert any(r.status == "skipped" and "dry-run" in (r.error or "")
                    for r in report.results)
        # No type calls should have been made (no actual filling)
        assert len(browser.type_calls) == 0

    def test_dry_run_navigation_failure(self):
        """In dry-run mode, navigation failure is still recorded."""
        browser = FakeBrowser(
            navigate_error=TimeoutError("timeout"),
        )
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="200",
            title="Timeout Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/200/",
        )
        config = _make_config()

        report = _process_job(
            job, config, "/tmp/config.json", browser=browser, dry_run=True
        )

        assert len(report.failed) >= 1

    def test_config_path_stored_in_report(self):
        """The Active_Config_Path is stored in the report."""
        snap = {"role": "document", "name": "", "ref": "root", "children": []}
        browser = FakeBrowser(snapshot_return=snap)
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="300",
            title="Config Path Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/300/",
        )
        config = _make_config()

        report = _process_job(
            job, config, "/home/user/andre_config.json",
            browser=browser, dry_run=False,
        )

        assert report.config_path == "/home/user/andre_config.json"

    def test_fill_cycle_fills_multiple_standard_fields(self):
        """The scan-match-fill cycle fills multiple standard fields."""
        initial_snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {
            "role": "dialog",
            "name": "Application Form",
            "ref": "form1",
            "children": [
                {"role": "textbox", "name": "First Name", "ref": "t1"},
                {"role": "textbox", "name": "Last Name", "ref": "t2"},
                {"role": "textbox", "name": "Email", "ref": "t3"},
            ],
        }
        browser = FakeBrowser(
            snapshot_sequence=[initial_snap, form_snap, form_snap, form_snap],
        )
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="400",
            title="Multi Field Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/400/",
        )
        config = _make_config()

        report = _process_job(
            job, config, "/tmp/config.json", browser=browser, dry_run=False
        )

        # All three fields should be filled successfully
        success_names = [r.field_name for r in report.succeeded]
        assert "First Name" in success_names
        assert "Last Name" in success_names
        assert "Email" in success_names
        # All should have source "standard"
        assert all(r.source == "standard" for r in report.succeeded)
        # Verify the browser received type calls
        typed_values = [v for _, v in browser.type_calls]
        assert "Test" in typed_values
        assert "User" in typed_values
        assert "test@example.com" in typed_values

    def test_fill_cycle_prompts_for_unmatched_and_learns(self, monkeypatch, tmp_path):
        """Unmatched fields prompt the user and learn the answer."""
        initial_snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {
            "role": "dialog",
            "name": "Form",
            "ref": "form1",
            "children": [
                {"role": "textbox", "name": "Favorite Color", "ref": "t1"},
            ],
        }
        browser = FakeBrowser(
            snapshot_sequence=[initial_snap, form_snap, form_snap, form_snap],
        )
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="500",
            title="Prompt Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/500/",
        )
        config = _make_config()

        # Mock input to return "Blue"
        monkeypatch.setattr("builtins.input", lambda prompt: "Blue")

        # Write a config file so update_config_custom_answer can write to it
        config_file = tmp_path / "test_config.json"
        config_file.write_text(json.dumps({
            "first_name": "Test",
            "last_name": "User",
            "email": "test@example.com",
            "phone": "5551234567",
            "resume_path": "./resume.pdf",
            "custom_answers": {},
        }), encoding="utf-8")

        report = _process_job(
            job, config, str(config_file), browser=browser, dry_run=False
        )

        # The field should be filled with the user's answer
        assert any(
            r.field_name == "Favorite Color" and r.status == "success"
            and r.source == "learned"
            for r in report.results
        )
        # The answer should have been persisted to the config file
        updated = json.loads(config_file.read_text(encoding="utf-8"))
        assert len(updated["custom_answers"]) == 1
        # The pattern should match "Favorite Color"
        pattern = list(updated["custom_answers"].keys())[0]
        assert updated["custom_answers"][pattern] == "Blue"

    def test_fill_cycle_skips_when_user_enters_empty(self, monkeypatch):
        """When user presses Enter (empty input), the field is skipped."""
        initial_snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {
            "role": "dialog",
            "name": "Form",
            "ref": "form1",
            "children": [
                {"role": "textbox", "name": "Secret Question", "ref": "t1"},
            ],
        }
        browser = FakeBrowser(
            snapshot_sequence=[initial_snap, form_snap, form_snap, form_snap],
        )
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="600",
            title="Skip Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/600/",
        )
        config = _make_config()

        # Mock input to return empty string (skip)
        monkeypatch.setattr("builtins.input", lambda prompt: "")

        report = _process_job(
            job, config, "/tmp/config.json", browser=browser, dry_run=False
        )

        # The field should be recorded as skipped
        assert any(
            r.field_name == "Secret Question" and r.status == "skipped"
            and r.source == "manual"
            for r in report.results
        )

    def test_fill_cycle_handles_custom_answer_match(self):
        """Fields matching custom_answers regex are filled with source 'custom'."""
        initial_snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {
            "role": "dialog",
            "name": "Form",
            "ref": "form1",
            "children": [
                {"role": "textbox", "name": "Are you authorized to work in the US?", "ref": "t1"},
            ],
        }
        browser = FakeBrowser(
            snapshot_sequence=[initial_snap, form_snap, form_snap, form_snap],
        )
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="700",
            title="Custom Answer Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/700/",
        )
        config = _make_config(custom_answers={"authorized.*work": "Yes"})

        report = _process_job(
            job, config, "/tmp/config.json", browser=browser, dry_run=False
        )

        # The field should be filled via custom answer
        assert any(
            r.field_name == "Are you authorized to work in the US?"
            and r.status == "success"
            and r.source == "custom"
            for r in report.results
        )

    def test_dry_run_reports_unmatched_fields(self):
        """In dry-run mode, unmatched fields are reported as unmatched."""
        initial_snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {
            "role": "dialog",
            "name": "Form",
            "ref": "form1",
            "children": [
                {"role": "textbox", "name": "First Name", "ref": "t1"},
                {"role": "textbox", "name": "Unknown Field", "ref": "t2"},
            ],
        }
        browser = FakeBrowser(
            snapshot_sequence=[initial_snap, form_snap, form_snap, form_snap],
        )
        from autofill_pw.job_queue import JobEntry

        job = JobEntry(
            id="800",
            title="Dry Unmatched Job",
            is_easy=True,
            url="https://www.linkedin.com/jobs/view/800/",
        )
        config = _make_config()

        report = _process_job(
            job, config, "/tmp/config.json", browser=browser, dry_run=True
        )

        # First Name should be matched (skipped in dry-run)
        assert any(
            r.field_name == "First Name" and r.status == "skipped"
            and r.source == "standard"
            for r in report.results
        )
        # Unknown Field should be unmatched
        assert any(
            r.field_name == "Unknown Field" and r.status == "unmatched"
            for r in report.results
        )
        # No type calls (dry-run)
        assert len(browser.type_calls) == 0


# ---------------------------------------------------------------------------
# run (integration-level tests)
# ---------------------------------------------------------------------------

class TestRun:
    """Tests for the run orchestration function."""

    def test_run_missing_browser_exits(self, tmp_path: Path):
        """run() exits with error when no browser is provided."""
        config_file = _write_config(tmp_path)
        _write_job_queue(tmp_path)

        with pytest.raises(SystemExit) as exc_info:
            run(
                ["--config", str(config_file)],
                browser=None,
            )

        assert "Browser adapter is required" in str(exc_info.value)

    def test_run_missing_config_exits(self, tmp_path: Path):
        """run() exits with error when config file doesn't exist."""
        fake_path = tmp_path / "nonexistent.json"

        with pytest.raises(SystemExit) as exc_info:
            run(
                ["--config", str(fake_path)],
                browser=FakeBrowser(),
            )

        assert "file not found" in str(exc_info.value).lower()

    def test_run_resolves_config_to_absolute_path(self, tmp_path: Path, monkeypatch):
        """run() resolves the config path to an absolute path."""
        config_file = _write_config(tmp_path)
        _write_job_queue(tmp_path)

        # Change to tmp_path so relative paths work
        monkeypatch.chdir(tmp_path)

        # Use a snapshot that has an apply button so processing continues
        initial_snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {
            "role": "dialog",
            "name": "Form",
            "ref": "form1",
            "children": [],
        }
        browser = FakeBrowser(
            snapshot_sequence=[initial_snap, form_snap] * 10,
        )

        # Run with relative config path
        run(
            ["--config", config_file.name],
            browser=browser,
        )

        # Verify navigation was called for each job
        assert len(browser.navigate_calls) == 2

    def test_run_processes_all_jobs(self, tmp_path: Path, monkeypatch):
        """run() processes all jobs in the queue."""
        config_file = _write_config(tmp_path)
        jobs = [
            {"id": "1", "title": "Job A", "isEasy": True},
            {"id": "2", "title": "Job B", "isEasy": True},
            {"id": "3", "title": "Job C", "isEasy": True},
        ]
        _write_job_queue(tmp_path, jobs)
        monkeypatch.chdir(tmp_path)

        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {"role": "dialog", "name": "Form", "ref": "f1", "children": []}
        browser = FakeBrowser(
            snapshot_sequence=[snap, form_snap] * 10,
        )

        run(["--config", str(config_file)], browser=browser)

        # Should have navigated to all 3 jobs
        assert len(browser.navigate_calls) == 3
        assert "https://www.linkedin.com/jobs/view/1/" in browser.navigate_calls
        assert "https://www.linkedin.com/jobs/view/2/" in browser.navigate_calls
        assert "https://www.linkedin.com/jobs/view/3/" in browser.navigate_calls

    def test_run_easy_only_filters_jobs(self, tmp_path: Path, monkeypatch):
        """run() with --easy-only only processes easy jobs."""
        config_file = _write_config(tmp_path)
        jobs = [
            {"id": "1", "title": "Easy Job", "isEasy": True},
            {"id": "2", "title": "Hard Job", "isEasy": False},
        ]
        _write_job_queue(tmp_path, jobs)
        monkeypatch.chdir(tmp_path)

        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {"role": "dialog", "name": "Form", "ref": "f1", "children": []}
        browser = FakeBrowser(
            snapshot_sequence=[snap, form_snap] * 10,
        )

        run(
            ["--config", str(config_file), "--easy-only"],
            browser=browser,
        )

        # Should only navigate to the easy job
        assert len(browser.navigate_calls) == 1
        assert "https://www.linkedin.com/jobs/view/1/" in browser.navigate_calls

    def test_run_continues_after_job_failure(self, tmp_path: Path, monkeypatch):
        """run() continues to the next job when one fails."""
        config_file = _write_config(tmp_path)
        jobs = [
            {"id": "1", "title": "Fail Job", "isEasy": True},
            {"id": "2", "title": "Good Job", "isEasy": True},
        ]
        _write_job_queue(tmp_path, jobs)
        monkeypatch.chdir(tmp_path)

        call_count = 0

        class FailFirstBrowser:
            """Fails navigation on the first call, succeeds on subsequent."""

            def __init__(self):
                self.navigate_calls: list[str] = []
                self._nav_count = 0

            def navigate(self, url: str) -> None:
                self.navigate_calls.append(url)
                self._nav_count += 1
                if self._nav_count == 1:
                    raise TimeoutError("first job timeout")

            def click(self, ref: str) -> None:
                pass

            def type(self, ref: str, text: str) -> None:
                pass

            def select_option(self, ref: str, value: str) -> None:
                pass

            def snapshot(self) -> dict:
                return {
                    "role": "document",
                    "name": "",
                    "ref": "root",
                    "children": [
                        {"role": "button", "name": "Easy Apply", "ref": "b1"},
                    ],
                }

            def triple_click(self, ref: str) -> None:
                pass

        browser = FailFirstBrowser()

        run(["--config", str(config_file)], browser=browser)

        # Both jobs should have been attempted
        assert len(browser.navigate_calls) == 2

    def test_run_exports_reports(self, tmp_path: Path, monkeypatch):
        """run() exports individual report JSON files."""
        config_file = _write_config(tmp_path)
        jobs = [{"id": "42", "title": "Report Job", "isEasy": True}]
        _write_job_queue(tmp_path, jobs)
        monkeypatch.chdir(tmp_path)

        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {"role": "dialog", "name": "Form", "ref": "f1", "children": []}
        browser = FakeBrowser(
            snapshot_sequence=[snap, form_snap] * 10,
        )

        run(["--config", str(config_file)], browser=browser)

        # Check that the report file was created
        report_file = tmp_path / "data" / "fill_reports" / "42_report.json"
        assert report_file.exists()

        # Verify it's valid JSON with expected fields
        report_data = json.loads(report_file.read_text(encoding="utf-8"))
        assert report_data["job_url"] == "https://www.linkedin.com/jobs/view/42/"
        assert report_data["job_title"] == "Report Job"
        assert "config_path" in report_data

    def test_run_dry_run_mode(self, tmp_path: Path, monkeypatch):
        """run() in dry-run mode processes jobs without filling."""
        config_file = _write_config(tmp_path)
        jobs = [{"id": "55", "title": "Dry Job", "isEasy": True}]
        _write_job_queue(tmp_path, jobs)
        monkeypatch.chdir(tmp_path)

        snap = {
            "role": "document",
            "name": "",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Easy Apply", "ref": "b1"},
            ],
        }
        form_snap = {"role": "dialog", "name": "Form", "ref": "f1", "children": []}
        browser = FakeBrowser(
            snapshot_sequence=[snap, form_snap] * 10,
        )

        run(
            ["--config", str(config_file), "--dry-run"],
            browser=browser,
        )

        # Navigation should still happen
        assert len(browser.navigate_calls) == 1


# ---------------------------------------------------------------------------
# FakeBrowser for discovery mode (extends FakeBrowser with tab/wait ops)
# ---------------------------------------------------------------------------

@dataclass
class FakeDiscoveryBrowser:
    """Fake browser implementing the full BrowserAdapter protocol for discovery tests.

    Supports navigate, click, type, select_option, triple_click, snapshot,
    wait_for, get_tabs, select_tab, and close_tab.
    """

    navigate_calls: list[str] = field(default_factory=list)
    click_calls: list[str] = field(default_factory=list)
    type_calls: list[tuple[str, str]] = field(default_factory=list)
    select_option_calls: list[tuple[str, str]] = field(default_factory=list)
    triple_click_calls: list[str] = field(default_factory=list)
    wait_for_calls: list[float] = field(default_factory=list)
    get_tabs_calls: int = 0
    select_tab_calls: list[int] = field(default_factory=list)
    close_tab_calls: int = 0

    snapshot_return: dict = field(default_factory=dict)
    snapshot_sequence: list[dict] | None = None
    _snapshot_index: int = 0

    tabs_return: list[dict] = field(default_factory=list)

    def navigate(self, url: str) -> None:
        self.navigate_calls.append(url)

    def click(self, ref: str) -> None:
        self.click_calls.append(ref)

    def type(self, ref: str, text: str) -> None:
        self.type_calls.append((ref, text))

    def select_option(self, ref: str, value: str) -> None:
        self.select_option_calls.append((ref, value))

    def snapshot(self) -> dict:
        if self.snapshot_sequence:
            idx = min(self._snapshot_index, len(self.snapshot_sequence) - 1)
            self._snapshot_index += 1
            return self.snapshot_sequence[idx]
        return self.snapshot_return

    def triple_click(self, ref: str) -> None:
        self.triple_click_calls.append(ref)

    def wait_for(self, *, time: float) -> None:
        self.wait_for_calls.append(time)

    def get_tabs(self) -> list[dict]:
        self.get_tabs_calls += 1
        return self.tabs_return

    def select_tab(self, index: int) -> None:
        self.select_tab_calls.append(index)

    def close_tab(self) -> None:
        self.close_tab_calls += 1


# ---------------------------------------------------------------------------
# run_discovery
# ---------------------------------------------------------------------------

class TestRunDiscovery:
    """Tests for the run_discovery orchestration function."""

    def test_missing_search_url_exits(self, tmp_path: Path):
        """run_discovery() exits when --search-url is not provided."""
        from autofill_pw.cli import run_discovery

        config_file = _write_config(tmp_path)

        with pytest.raises(SystemExit) as exc_info:
            run_discovery(
                ["--config", str(config_file)],
                browser=FakeDiscoveryBrowser(),
            )

        assert "search-url" in str(exc_info.value).lower()

    def test_missing_browser_exits(self, tmp_path: Path):
        """run_discovery() exits when no browser is provided."""
        from autofill_pw.cli import run_discovery

        config_file = _write_config(tmp_path)

        with pytest.raises(SystemExit) as exc_info:
            run_discovery(
                ["--config", str(config_file), "--search-url", "https://example.com"],
                browser=None,
            )

        assert "browser" in str(exc_info.value).lower()

    def test_missing_config_exits(self, tmp_path: Path):
        """run_discovery() exits when config file doesn't exist."""
        from autofill_pw.cli import run_discovery

        fake_path = tmp_path / "nonexistent.json"

        with pytest.raises(SystemExit) as exc_info:
            run_discovery(
                [
                    "--config", str(fake_path),
                    "--search-url", "https://example.com",
                ],
                browser=FakeDiscoveryBrowser(),
            )

        assert "file not found" in str(exc_info.value).lower()

    def test_discovery_scrapes_and_classifies(self, tmp_path: Path, monkeypatch):
        """run_discovery() scrapes search results, resolves URLs, and classifies pages."""
        from autofill_pw.cli import run_discovery

        config_file = _write_config(tmp_path)
        monkeypatch.chdir(tmp_path)

        # Build a snapshot sequence that simulates:
        # 1. scrape_linkedin_search: navigate → snapshot (search page with job cards)
        # 2. scroll_job_panel: snapshot calls during scrolling
        # 3. resolve_external_url: navigate to job detail → snapshot → click apply → tabs
        # 4. classify_external_page: navigate to external → snapshot (direct apply form)
        # 5. autofill pipeline: navigate → snapshot → fill

        search_page_snap = {
            "role": "document",
            "name": "Search Results",
            "ref": "root",
            "children": [
                {
                    "role": "list",
                    "name": "Jobs",
                    "ref": "list1",
                    "children": [
                        {
                            "role": "listitem",
                            "name": "",
                            "ref": "li1",
                            "children": [
                                {
                                    "role": "link",
                                    "name": "Software Engineer https://www.linkedin.com/jobs/view/111/",
                                    "ref": "link1",
                                },
                                {"role": "text", "name": "Acme Corp", "ref": "t1"},
                                {"role": "text", "name": "Remote", "ref": "t2"},
                            ],
                        },
                    ],
                },
            ],
        }

        job_detail_snap = {
            "role": "document",
            "name": "Job Detail",
            "ref": "root",
            "children": [
                {
                    "role": "button",
                    "name": "Apply to Software Engineer on company website",
                    "ref": "apply_btn",
                },
            ],
        }

        direct_apply_form_snap = {
            "role": "document",
            "name": "Application",
            "ref": "root",
            "children": [
                {"role": "textbox", "name": "First Name", "ref": "fn1"},
                {"role": "textbox", "name": "Last Name", "ref": "ln1"},
                {"role": "textbox", "name": "Email", "ref": "em1"},
                {"role": "textbox", "name": "Phone", "ref": "ph1"},
            ],
        }

        # Snapshot sequence:
        # 1. scrape_linkedin_search: initial snapshot (login wall check)
        # 2. scroll_job_panel: snapshot (card count check)
        # 3. scroll_job_panel: click/type/wait → snapshot (scroll iteration, stable 1)
        # 4. scroll_job_panel: click/type/wait → snapshot (scroll iteration, stable 2 → done)
        # 5. scrape_search_page uses the snapshot from scroll
        # 6. resolve_external_url: navigate → snapshot (job detail)
        # 7. resolve_external_url: after click → get_tabs
        # 8. classify_external_page: navigate → snapshot (form)
        # 9. classify_external_page: loop check snapshot
        # 10. _process_direct_apply_job: navigate → snapshot (form)
        # 11. handle_multipage: snapshot (form)
        # 12. handle_multipage: post-fill snapshot (no nav button → done)
        browser = FakeDiscoveryBrowser(
            snapshot_sequence=[
                search_page_snap,   # login wall check
                search_page_snap,   # scroll_job_panel: initial count
                search_page_snap,   # scroll_job_panel: after scroll (stable count 1)
                search_page_snap,   # scroll_job_panel: after scroll (stable count 2 → done)
                job_detail_snap,    # resolve_external_url: job detail page
                direct_apply_form_snap,  # classify_external_page: external page
                direct_apply_form_snap,  # classify_external_page: loop check
                direct_apply_form_snap,  # _process_direct_apply: navigate
                direct_apply_form_snap,  # handle_multipage: snapshot
                direct_apply_form_snap,  # handle_multipage: post-fill
            ],
            tabs_return=[
                {"url": "https://www.linkedin.com/jobs/view/111/"},
                {"url": "https://acme.example.com/apply"},
            ],
        )

        run_discovery(
            [
                "--config", str(config_file),
                "--search-url", "https://www.linkedin.com/jobs/search/?keywords=python",
                "--max-pages", "1",
            ],
            browser=browser,
        )

        # Verify the summary JSON was exported
        summary_file = tmp_path / "data" / "discovery_summary.json"
        assert summary_file.exists()

        summary_data = json.loads(summary_file.read_text(encoding="utf-8"))
        assert summary_data["total_discovered"] == 1
        assert len(summary_data["jobs"]) == 1
        assert summary_data["jobs"][0]["title"] == "Software Engineer"

    def test_discovery_dry_run_classifies_without_filling(
        self, tmp_path: Path, monkeypatch
    ):
        """In dry-run mode, discovery classifies but doesn't fill forms."""
        from autofill_pw.cli import run_discovery

        config_file = _write_config(tmp_path)
        monkeypatch.chdir(tmp_path)

        search_page_snap = {
            "role": "document",
            "name": "Search Results",
            "ref": "root",
            "children": [
                {
                    "role": "list",
                    "name": "Jobs",
                    "ref": "list1",
                    "children": [
                        {
                            "role": "listitem",
                            "name": "",
                            "ref": "li1",
                            "children": [
                                {
                                    "role": "link",
                                    "name": "Data Analyst https://www.linkedin.com/jobs/view/222/",
                                    "ref": "link1",
                                },
                                {"role": "text", "name": "BigCo", "ref": "t1"},
                                {"role": "text", "name": "NYC", "ref": "t2"},
                            ],
                        },
                    ],
                },
            ],
        }

        job_detail_snap = {
            "role": "document",
            "name": "Job Detail",
            "ref": "root",
            "children": [
                {
                    "role": "button",
                    "name": "Apply to Data Analyst on company website",
                    "ref": "apply_btn",
                },
            ],
        }

        direct_apply_form_snap = {
            "role": "document",
            "name": "Application",
            "ref": "root",
            "children": [
                {"role": "textbox", "name": "First Name", "ref": "fn1"},
                {"role": "textbox", "name": "Email", "ref": "em1"},
            ],
        }

        browser = FakeDiscoveryBrowser(
            snapshot_sequence=[
                search_page_snap,
                search_page_snap,
                search_page_snap,
                search_page_snap,
                job_detail_snap,
                direct_apply_form_snap,
                direct_apply_form_snap,
            ],
            tabs_return=[
                {"url": "https://www.linkedin.com/jobs/view/222/"},
                {"url": "https://bigco.example.com/apply"},
            ],
        )

        run_discovery(
            [
                "--config", str(config_file),
                "--search-url", "https://www.linkedin.com/jobs/search/?keywords=data",
                "--max-pages", "1",
                "--dry-run",
            ],
            browser=browser,
        )

        # Verify summary was exported
        summary_file = tmp_path / "data" / "discovery_summary.json"
        assert summary_file.exists()

        summary_data = json.loads(summary_file.read_text(encoding="utf-8"))
        assert summary_data["jobs"][0]["status"] == "direct_apply_completed"

        # In dry-run, no type calls should have been made for filling
        # (scroll_job_panel uses type("", "PageDown") for scrolling, so
        # we only check that no form-filling type calls were made)
        form_type_calls = [(r, t) for r, t in browser.type_calls if r != ""]
        assert len(form_type_calls) == 0

    def test_discovery_no_apply_button_records_status(
        self, tmp_path: Path, monkeypatch
    ):
        """When no Apply button is found, job status is set to no_apply_button."""
        from autofill_pw.cli import run_discovery

        config_file = _write_config(tmp_path)
        monkeypatch.chdir(tmp_path)

        search_page_snap = {
            "role": "document",
            "name": "Search Results",
            "ref": "root",
            "children": [
                {
                    "role": "list",
                    "name": "Jobs",
                    "ref": "list1",
                    "children": [
                        {
                            "role": "listitem",
                            "name": "",
                            "ref": "li1",
                            "children": [
                                {
                                    "role": "link",
                                    "name": "Designer https://www.linkedin.com/jobs/view/333/",
                                    "ref": "link1",
                                },
                                {"role": "text", "name": "DesignCo", "ref": "t1"},
                                {"role": "text", "name": "LA", "ref": "t2"},
                            ],
                        },
                    ],
                },
            ],
        }

        # Job detail page with no Apply button
        no_apply_snap = {
            "role": "document",
            "name": "Job Detail",
            "ref": "root",
            "children": [
                {"role": "button", "name": "Save", "ref": "save_btn"},
            ],
        }

        browser = FakeDiscoveryBrowser(
            snapshot_sequence=[
                search_page_snap,
                search_page_snap,
                search_page_snap,
                search_page_snap,
                no_apply_snap,  # resolve_external_url: no apply button
            ],
            tabs_return=[
                {"url": "https://www.linkedin.com/jobs/view/333/"},
            ],
        )

        run_discovery(
            [
                "--config", str(config_file),
                "--search-url", "https://www.linkedin.com/jobs/search/?keywords=design",
                "--max-pages", "1",
            ],
            browser=browser,
        )

        summary_file = tmp_path / "data" / "discovery_summary.json"
        assert summary_file.exists()

        summary_data = json.loads(summary_file.read_text(encoding="utf-8"))
        assert summary_data["jobs"][0]["status"] == "no_apply_button"


# ---------------------------------------------------------------------------
# print_discovery_summary
# ---------------------------------------------------------------------------

class TestPrintDiscoverySummary:
    """Tests for print_discovery_summary."""

    def test_prints_all_jobs(self, capsys):
        """print_discovery_summary prints all jobs in the queue."""
        from autofill_pw.cli import print_discovery_summary
        from autofill_pw.job_queue import LiveJobEntry

        queue = [
            LiveJobEntry(
                id="1", title="Engineer", company="Acme",
                location="Remote", apply_type="external",
                linkedin_url="https://linkedin.com/jobs/view/1/",
                external_url="https://acme.com/apply",
                status="direct_apply_completed",
            ),
            LiveJobEntry(
                id="2", title="Analyst", company="BigCo",
                location="NYC", apply_type="external",
                linkedin_url="https://linkedin.com/jobs/view/2/",
                external_url="https://bigco.com/apply",
                status="sign_in_required",
            ),
        ]

        print_discovery_summary(queue)
        captured = capsys.readouterr()

        assert "Engineer" in captured.out
        assert "Acme" in captured.out
        assert "direct_apply_completed" in captured.out
        assert "Analyst" in captured.out
        assert "BigCo" in captured.out
        assert "sign_in_required" in captured.out
        assert "Total: 2 jobs" in captured.out

    def test_prints_status_counts(self, capsys):
        """print_discovery_summary prints status counts."""
        from autofill_pw.cli import print_discovery_summary
        from autofill_pw.job_queue import LiveJobEntry

        queue = [
            LiveJobEntry(
                id="1", title="Job A", company="Co A",
                location="X", apply_type="external",
                linkedin_url="u1", external_url="e1",
                status="direct_apply_completed",
            ),
            LiveJobEntry(
                id="2", title="Job B", company="Co B",
                location="Y", apply_type="external",
                linkedin_url="u2", external_url="e2",
                status="direct_apply_completed",
            ),
            LiveJobEntry(
                id="3", title="Job C", company="Co C",
                location="Z", apply_type="external",
                linkedin_url="u3", external_url="e3",
                status="unknown",
            ),
        ]

        print_discovery_summary(queue)
        captured = capsys.readouterr()

        assert "direct_apply_completed: 2" in captured.out
        assert "unknown: 1" in captured.out
