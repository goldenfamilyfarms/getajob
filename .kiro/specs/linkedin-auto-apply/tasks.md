# Implementation Plan: LinkedIn Auto-Apply (Submission Extension)

## Overview

Extend the existing LinkedIn recon-and-fill pipeline with actual submission capability. The implementation proceeds bottom-up: data models first, then the ledger module, then submission functions, then pipeline orchestration, CLI wiring, and finally the run summary. Each task builds on the previous, and nothing is left orphaned.

## Tasks

- [x] 1. Extend data models for submission tracking
  - [x] 1.1 Add `submit_status` and `submit_timestamp` fields to `FillReport` in `pw_autofill/report.py`
    - Add `submit_status: str = "not_attempted"` with allowed values: `"not_attempted"`, `"submitted"`, `"submit_failed"`, `"submit_skipped_incomplete"`, `"submit_skipped_duplicate"`, `"submit_skipped_user"`, `"dry_run"`
    - Add `submit_timestamp: str = ""` (ISO 8601 when attempted)
    - Existing properties (`succeeded`, `failed`, `manual_attention`) must remain unchanged
    - Verify existing 18 unit tests still pass after changes
    - _Requirements: 7.1, 7.2_

  - [x] 1.2 Add submission summary fields to `ReconReport` in `pw_autofill/linkedin.py`
    - Add fields: `total_submitted`, `total_submit_failed`, `total_skipped_duplicate`, `total_skipped_incomplete`, `total_skipped_user`, `total_dry_run` (all `int = 0`)
    - _Requirements: 10.1, 10.2_

  - [ ]* 1.3 Write unit tests for extended `FillReport` and `ReconReport` defaults
    - Verify `submit_status` defaults to `"not_attempted"` and `submit_timestamp` defaults to `""`
    - Verify all new `ReconReport` counters default to `0`
    - Verify `asdict()` serialization includes new fields
    - _Requirements: 7.1, 7.2, 7.3_

- [x] 2. Implement `SubmissionLedger` module
  - [x] 2.1 Create `pw_autofill/ledger.py` with `LedgerEntry` dataclass and `SubmissionLedger` class
    - Implement `LedgerEntry` dataclass with fields: `job_id`, `job_title`, `company`, `apply_type`, `job_url`, `timestamp`
    - Implement `SubmissionLedger.__init__(path)` — loads existing ledger or initializes empty
    - Implement `_load()` — reads JSON from disk, parses into `dict[str, LedgerEntry]`
    - Implement `_save()` — writes ledger to disk with `mkdir(parents=True, exist_ok=True)`
    - Implement `contains(job_id) -> bool` — O(1) dict lookup
    - Implement `record(job_id, job_title, company, apply_type, job_url)` — creates entry with UTC ISO 8601 timestamp, saves immediately
    - Implement `all_entries() -> dict[str, LedgerEntry]` — returns copy for testing/export
    - When ledger file does not exist, create a new empty ledger on first `_save()`
    - _Requirements: 3.1, 3.2, 3.5_

  - [ ]* 2.2 Write property test: ledger round-trip consistency
    - **Property 1: Round-trip consistency** — For any set of `LedgerEntry` values written via `record()`, reading the ledger file back and parsing the JSON produces data equivalent to the original entries
    - **Validates: Requirement 3.6**

  - [ ]* 2.3 Write unit tests for `SubmissionLedger`
    - Test `contains()` returns `False` for unknown job IDs and `True` after `record()`
    - Test `record()` persists to disk immediately (read file back and verify)
    - Test loading from an existing ledger file populates entries correctly
    - Test creating ledger when file does not exist
    - Test `all_entries()` returns all recorded entries
    - _Requirements: 3.1, 3.2, 3.3, 3.5_

- [x] 3. Checkpoint — Verify data models and ledger
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Implement Easy Apply submission logic
  - [x] 4.1 Add `submit_easy_apply()` function in `pw_autofill/linkedin.py`
    - Add confirmation selector constants `_EA_CONFIRM_SELECTORS` at module level
    - Implement `async def submit_easy_apply(page, context, job, fill_report, config) -> str`
    - Check `fill_report` for any field with status `"failed"` or `"manual_attention"` → return `"submit_skipped_incomplete"`
    - Locate Submit button via `button:has-text("Submit application")`, `button[aria-label="Submit application"]`
    - Click the button
    - Wait up to 10 seconds for confirmation indicator (success toast, "Application submitted" text, modal dismissal)
    - Return `"submitted"` on confirmation, `"submit_failed"` on timeout
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5_

  - [ ]* 4.2 Write unit tests for `submit_easy_apply()` skip logic
    - Test that a `FillReport` with a `"failed"` field returns `"submit_skipped_incomplete"`
    - Test that a `FillReport` with a `"manual_attention"` field returns `"submit_skipped_incomplete"`
    - Mock Playwright page interactions for button location and confirmation detection
    - _Requirements: 1.5_

- [x] 5. Implement External ATS submission logic
  - [x] 5.1 Add `submit_external()` function in `pw_autofill/linkedin.py`
    - Add platform-specific submit button selectors `_EXT_SUBMIT_SELECTORS` and confirmation patterns `_EXT_CONFIRM_PATTERNS` at module level
    - Implement `async def submit_external(page, job, fill_report) -> str`
    - Check `fill_report` for any field with status `"failed"` → return `"submit_skipped_incomplete"`
    - Locate submit button using platform-specific selectors (greenhouse, lever, workday) with generic fallback
    - Click the button
    - Wait up to 15 seconds for confirmation (URL change to thank-you/confirmation page, success message text, form disappearance)
    - Return `"submitted"` on confirmation, `"submit_failed"` on timeout
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_

  - [ ]* 5.2 Write unit tests for `submit_external()` skip logic
    - Test that a `FillReport` with a `"failed"` field returns `"submit_skipped_incomplete"`
    - Test platform selector selection based on `job.ats_platform`
    - _Requirements: 2.5_

- [x] 6. Implement confirmation prompt and dry-run logging
  - [x] 6.1 Add `prompt_user_confirm()` function in `pw_autofill/linkedin.py`
    - Implement `def prompt_user_confirm(job, fill_report) -> str`
    - Display job title, company, apply type, and fill success rate
    - Accept `y`/`yes`, `n`/`no`, `a`/`abort` (case-insensitive), re-prompt on invalid input
    - Return `"y"`, `"n"`, or `"abort"`
    - _Requirements: 5.1, 5.2, 5.3, 5.4_

  - [ ]* 6.2 Write unit tests for `prompt_user_confirm()`
    - Mock `input()` to test `y`, `n`, `abort` responses
    - Test invalid input triggers re-prompt
    - _Requirements: 5.1, 5.2, 5.3, 5.4_

- [x] 7. Implement submission phase in pipeline orchestrator
  - [x] 7.1 Add new parameters to `run_linkedin_pipeline()` in `pw_autofill/linkedin.py`
    - Add parameters: `live_mode: bool = False`, `confirm: bool = False`, `max_submit: int = 5`, `ledger_path: Path = Path("reports/submission_ledger.json")`, `submit_delay: float = 5.0`
    - Existing parameters and behavior must remain unchanged
    - _Requirements: 4.1, 4.5, 6.1, 9.2_

  - [x] 7.2 Implement the submit phase loop inside `run_linkedin_pipeline()`
    - Insert submit phase between existing fill phase and gap analysis phase
    - For each `fill_report` in `report.fill_reports`:
      - Check ledger via `SubmissionLedger.contains(job_id)` → skip if duplicate, set `submit_status="submit_skipped_duplicate"`, increment `total_skipped_duplicate`
      - If `dry_run` (not `live_mode`): log `"DRY RUN: would submit [job_title] at [company]"`, set `submit_status="dry_run"`, increment `total_dry_run`, do NOT write to ledger
      - If `--confirm` enabled: call `prompt_user_confirm()`, handle `y`/`n`/`abort` responses
      - Log current submission count and remaining limit before each attempt
      - Call `submit_easy_apply()` or `submit_external()` based on apply type
      - On `"submitted"`: write ledger entry, increment `total_submitted`
      - On `"submit_failed"`: increment `total_submit_failed`
      - Set `submit_timestamp` on the `FillReport` for all attempts
      - Apply cooldown (`asyncio.sleep(submit_delay)`) after each submit attempt (success or failure only)
      - Check `max_submit` limit after each successful submission → stop and log if reached
    - _Requirements: 1.1, 1.6, 2.6, 3.3, 3.4, 4.2, 4.3, 4.4, 5.5, 5.6, 6.2, 6.3, 6.4, 9.1, 9.3_

  - [ ]* 7.3 Write unit tests for submit phase orchestration
    - Test dry-run mode: verify no submit functions called, `submit_status` set to `"dry_run"`, no ledger writes
    - Test duplicate skip: verify ledger check prevents re-submission
    - Test max-submit limit: verify pipeline stops after N successful submissions
    - Test cooldown: verify `asyncio.sleep` called with correct delay after submit attempts
    - _Requirements: 3.3, 4.2, 4.3, 4.4, 6.2_

- [x] 8. Checkpoint — Verify submission logic and pipeline integration
  - Ensure all tests pass, ask the user if questions arise.

- [x] 9. Wire CLI flags and validation
  - [x] 9.1 Add new argparse flags in `parse_args()` in `pw_autofill/main.py`
    - Add `--live` (`store_true`, default `False`) — enable live submission mode
    - Add `--confirm` (`store_true`, default `False`) — enable per-job confirmation prompts
    - Add `--no-confirm` (`store_true`, default `False`) — explicitly disable confirmation
    - Add `--max-submit` (`int`, default `5`) — max successful submissions per run
    - Add `--ledger-path` (`str`, default `"reports/submission_ledger.json"`) — ledger file path
    - Add `--submit-delay` (`float`, default `5.0`) — cooldown seconds between submissions
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5_

  - [x] 9.2 Add `--live` validation in `run_linkedin()` in `pw_autofill/main.py`
    - If `--live` is provided without `--linkedin`, print `"The --live flag requires --linkedin mode"` and `sys.exit(1)`
    - _Requirements: 8.6_

  - [x] 9.3 Pass new flags from CLI to `run_linkedin_pipeline()` in `run_linkedin()` in `pw_autofill/main.py`
    - Pass `live_mode=args.live`, `confirm=args.confirm`, `max_submit=args.max_submit`, `ledger_path=Path(args.ledger_path)`, `submit_delay=args.submit_delay`
    - _Requirements: 8.1, 8.2, 8.4, 8.5_

  - [ ]* 9.4 Write unit tests for CLI flag parsing and validation
    - Test `--live` without `--linkedin` triggers error exit
    - Test default values for all new flags
    - Test `--max-submit`, `--ledger-path`, `--submit-delay` accept correct types
    - _Requirements: 8.1, 8.4, 8.5, 8.6_

- [x] 10. Implement run summary and export extension
  - [x] 10.1 Add `print_run_summary()` function in `pw_autofill/linkedin.py`
    - Implement `def print_run_summary(report, ledger_path, live_mode) -> None`
    - Print formatted summary table with: total scanned, filled, submitted, submit_failed, skipped (duplicate + incomplete + user), dry_run
    - Display ledger file path when `live_mode` is active
    - _Requirements: 10.1, 10.3_

  - [x] 10.2 Extend `export_recon_report()` in `pw_autofill/linkedin.py`
    - Add new summary count fields (`total_submitted`, `total_submit_failed`, etc.) to the exported JSON dict
    - `submit_status` and `submit_timestamp` are already included via `asdict(fr)` on `FillReport` — verify this works
    - _Requirements: 7.3, 10.2_

  - [x] 10.3 Call `print_run_summary()` at end of `run_linkedin_pipeline()` before return
    - Wire the summary call after export, passing `report`, `ledger_path`, and `live_mode`
    - _Requirements: 10.1_

  - [ ]* 10.4 Write unit tests for `print_run_summary()` output
    - Capture stdout and verify summary table contains expected counts
    - Verify ledger path displayed only in live mode
    - _Requirements: 10.1, 10.3_

- [x] 11. Update `global-cli-commands.md` with new auto-apply CLI commands
  - Document the new reusable CLI commands for auto-apply mode:
    - Live mode: `python -m pw_autofill.main --linkedin --live --max-submit 5`
    - Live with confirmation: `python -m pw_autofill.main --linkedin --live --confirm`
    - Custom ledger path: `python -m pw_autofill.main --linkedin --live --ledger-path path/to/ledger.json`
    - Custom cooldown: `python -m pw_autofill.main --linkedin --live --submit-delay 10`
  - Include context (LOCAL), purpose, flag explanations, preconditions, and expected results per operating policy
  - _Requirements: 8.7_

- [x] 12. Final checkpoint — Full regression and integration verification
  - Ensure all 18 existing unit tests still pass
  - Ensure all new unit tests pass
  - Verify dry-run mode (default) does not change existing pipeline behavior
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirement clauses for traceability
- The design uses Python throughout — all code examples use Python
- Dry-run is the default mode; existing pipeline behavior is unchanged unless `--live` is explicitly provided
- The submit phase is inserted between fill and gap analysis in the existing orchestrator
- Property tests validate ledger round-trip consistency (Requirement 3.6)
- This is a Playwright pipeline — cannot be run from the IDE, user runs manually in terminal
