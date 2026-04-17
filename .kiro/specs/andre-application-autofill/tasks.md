# Implementation Plan: Andre Application Autofill (Playwright MCP)

## Overview

Build the `autofill_pw/` package — a Playwright MCP-based job application autofill engine that replaces the existing Selenium-based `autofill/` system. The implementation follows the pipeline architecture from the design: CLI → Config Loader → Job Queue → Navigator → Scanner → Matcher → Filler → Prompt → Multi-Page Handler → Report Generator. All modules live under `getajob/autofill_pw/` and use Python dataclasses, Hypothesis for property-based tests, and pytest for unit tests.

## Tasks

- [x] 1. Create package structure and shared data models
  - [x] 1.1 Create `autofill_pw/__init__.py` and `autofill_pw/models.py`
    - Create the `getajob/autofill_pw/` directory with `__init__.py`
    - Define `FieldDescriptor` dataclass with fields: `role`, `name`, `value`, `ref`, `field_type`
    - Define `FillResult` dataclass with fields: `field_name`, `status`, `value_intended`, `value_actual`, `ref_used`, `error`, `attempts`, `source`
    - Define `FillReport` dataclass with fields: `job_url`, `job_title`, `timestamp`, `config_path`, `results` and category properties (`succeeded`, `failed`, `manual_attention`, `skipped`, `unmatched`, `learned`)
    - Define `BatchSummary` dataclass with fields: `total_jobs`, `succeeded_jobs`, `failed_jobs`, `skipped_jobs`, `reports`
    - Define `FillAction` dataclass with fields: `field_name`, `field_ref`, `value`, `method`
    - Define `VALID_STATUSES` tuple: `("success", "failed", "skipped", "manual_attention", "unmatched", "learned")`
    - _Requirements: 11.1, 11.2_

  - [ ]* 1.2 Write property test for FillReport categorization invariant
    - **Property 13: FillReport categorization invariant**
    - Generate random lists of FillResult with statuses drawn from VALID_STATUSES
    - Assert the union of all category lists equals the full results list with no duplicates or losses
    - Assert each result appears in exactly the category matching its status
    - **Validates: Requirements 11.1, 11.2**

- [x] 2. Implement config loader and updater (`config.py`)
  - [x] 2.1 Implement `ApplicantConfig` dataclass and `load_config` function
    - Define `ApplicantConfig` dataclass matching the design (all top-level fields + `custom_answers` dict)
    - Implement `load_config(path: Path) -> ApplicantConfig` that reads JSON, validates required fields (`first_name`, `last_name`, `email`, `phone`, `resume_path`), resolves `resume_path` relative to config file directory, and returns descriptive errors for missing file, invalid JSON, or missing fields
    - Implement `serialize_config` and `deserialize_config` for JSON round-trip
    - _Requirements: 1.1, 1.2, 1.4, 1.5, 1.6, 1.7, 1.8_

  - [ ]* 2.2 Write property test for config serialization round-trip
    - **Property 1: Config serialization round-trip**
    - Generate random ApplicantConfig instances with arbitrary strings and custom_answers dicts
    - Assert `deserialize_config(serialize_config(config))` produces an equivalent config
    - **Validates: Requirements 1.4, 1.5, 14.11**

  - [ ]* 2.3 Write property test for resume path resolution
    - **Property 2: Resume path resolution**
    - Generate random relative paths and random config directory paths
    - Assert resolved path equals `config_dir / resume_path`
    - **Validates: Requirements 1.6**

  - [ ]* 2.4 Write property test for missing required field error reporting
    - **Property 3: Missing required field error reporting**
    - Generate random subsets of required fields to omit from a config dict
    - Assert the error message lists exactly those missing fields and no others
    - **Validates: Requirements 1.8**

  - [ ]* 2.5 Write property test for invalid config error reporting
    - **Property 4: Invalid config error reporting**
    - Generate random non-JSON strings
    - Assert the error message contains both the file path and a parse failure description
    - **Validates: Requirements 1.7**

  - [x] 2.6 Implement `update_config_custom_answer` function
    - Implement read-modify-write: read current JSON from Active_Config_Path, add pattern→answer to `custom_answers`, write back preserving all existing data
    - Handle write failures (permission, disk) by logging a warning and continuing
    - _Requirements: 14.6, 14.7, 14.8, 14.10_

- [x] 3. Implement job queue loader (`job_queue.py`)
  - [x] 3.1 Implement `JobEntry` dataclass and `load_job_queue` function
    - Define `JobEntry` dataclass with `id`, `title`, `is_easy`, `url` fields
    - Implement `load_job_queue(path, easy_only)` that reads `data/job_urls.json`, parses entries, constructs LinkedIn URLs (`https://www.linkedin.com/jobs/view/{id}/`), optionally filters by `isEasy`
    - Return descriptive errors for missing file, invalid JSON, or empty queue after filtering
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_

  - [ ]* 3.2 Write property test for job entry parsing and URL construction
    - **Property 5: Job entry parsing and URL construction**
    - Generate random id strings, titles, and booleans
    - Assert URL equals `https://www.linkedin.com/jobs/view/{id}/` and fields match
    - **Validates: Requirements 2.2, 2.3**

  - [ ]* 3.3 Write property test for isEasy filter invariant
    - **Property 6: Job queue isEasy filter invariant**
    - Generate random lists of job entries with mixed `isEasy` values
    - Assert filtered list contains only `is_easy == True` entries and includes all such entries from the original
    - **Validates: Requirements 2.4**

- [x] 4. Checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 5. Implement form scanner (`scanner.py`)
  - [x] 5.1 Implement `scan_form` and `classify_field` functions
    - Define `EEOC_PATTERNS` list: `["gender", "race", "ethnicity", "veteran", "disability", "hispanic", "transgender"]`
    - Implement `classify_field(name: str) -> str` that returns `"eeoc_field"` if label contains any EEOC pattern (case-insensitive), `"file_input"` for file upload roles, otherwise `"standard_field"` or `"custom_question"`
    - Implement `scan_form(snapshot: dict) -> FieldInventory` that traverses the accessibility snapshot tree, extracts interactive elements (textbox, combobox, listbox, checkbox, radio, file input), creates `FieldDescriptor` for each, classifies them, and returns a categorized `FieldInventory`
    - Return empty `FieldInventory` and log warning if no interactive elements found
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_

  - [ ]* 5.2 Write property test for field extraction from accessibility snapshot
    - **Property 7: Form field extraction from accessibility snapshot**
    - Generate random accessibility snapshot trees with interactive elements
    - Assert a FieldDescriptor is extracted for each interactive element with correct role, name, value, and ref
    - **Validates: Requirements 4.2, 4.3**

  - [ ]* 5.3 Write property test for field classification by label
    - **Property 8: Field classification by label**
    - Generate random labels with and without EEOC keywords
    - Assert `classify_field` returns `"eeoc_field"` iff label contains an EEOC pattern (case-insensitive)
    - **Validates: Requirements 4.4, 4.5**

- [x] 6. Implement field matcher (`matcher.py`)
  - [x] 6.1 Implement `match_standard_field`, `resolve_custom_answer`, and `match_field` functions
    - Define `STANDARD_FIELD_MAP` dict mapping keywords to config attribute names
    - Implement `match_standard_field(field_name, config)` with case-insensitive substring matching and longest-match-wins logic
    - Implement `resolve_custom_answer(field_label, custom_answers)` with case-insensitive regex matching, returning first match value
    - Implement `match_field(field, config)` that tries standard mapping first, then custom answer regex, returning `(value, source)` tuple
    - _Requirements: 5.1–5.12, 6.1–6.6_

  - [ ]* 6.2 Write property test for standard field matching
    - **Property 9: Standard field matching — case-insensitive longest match**
    - Generate random labels with embedded keywords and random configs
    - Assert the matcher returns the value for the longest matching keyword, case-insensitively
    - **Validates: Requirements 5.1–5.12**

  - [ ]* 6.3 Write property test for custom answer regex resolution
    - **Property 10: Custom answer regex resolution — case-insensitive first match**
    - Generate random labels and ordered dicts of regex patterns with string values
    - Assert the resolver returns the first matching pattern's value, case-insensitively
    - **Validates: Requirements 6.1–6.4**

- [x] 7. Implement interactive prompt and regex pattern builder (`prompt.py`)
  - [x] 7.1 Implement `prompt_for_field` and `build_regex_pattern` functions
    - Implement `prompt_for_field(field, job_title)` that displays `"[{job_title}] ({field_type}) {field_label}: "` and collects user input; returns `None` on empty input (skip)
    - Implement `build_regex_pattern(field_label)` that escapes regex special characters, replaces whitespace sequences with `.*`, producing a pattern that matches the original label
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.6_

  - [ ]* 7.2 Write property test for regex pattern construction
    - **Property 14: Regex pattern construction from field labels**
    - Generate random strings with special characters and whitespace
    - Assert all regex special chars are escaped, whitespace replaced with `.*`, and the pattern matches the original label via `re.search` (case-insensitive)
    - **Validates: Requirements 14.6**

  - [ ]* 7.3 Write property test for learned answer auto-resolution
    - **Property 15: Learned answer auto-resolution**
    - Generate random labels and non-empty answers
    - Build pattern via `build_regex_pattern`, add to custom_answers, assert `resolve_custom_answer` returns the answer
    - **Validates: Requirements 14.9**

- [x] 8. Checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 9. Implement retry logic (`retry.py`)
  - [x] 9.1 Implement `with_retry` function
    - Implement `with_retry(fn, max_attempts, backoff, retryable)` with exponential backoff (`delay = backoff * 2^(attempt-1)`)
    - Log each retry attempt with attempt number, context, and error message
    - Raise the last exception if all attempts exhausted
    - Retryable exceptions: `TimeoutError`, custom `ElementNotFoundError`
    - _Requirements: 12.1, 12.2, 12.5_

  - [ ]* 9.2 Write property test for retry logic
    - **Property 16: Retry logic respects max attempts**
    - Generate random `retry_max` values (1–10) with always-failing functions
    - Assert the function is called exactly `retry_max` times before the exception is raised
    - **Validates: Requirements 12.1**

- [x] 10. Implement field filler (`filler.py`)
  - [x] 10.1 Implement `fill_text_field`, `fill_dropdown`, `fill_file_upload`, and `fill_field` functions
    - Implement `fill_text_field(ref, value)` that clicks to focus, clears via triple-click select-all, then types the value; records FillResult
    - Implement `fill_dropdown(ref, value, snapshot)` that tries `browser_select_option` first, falls back to click-snapshot-click with case-insensitive substring matching; records FillResult with "manual_attention" if no matching option found
    - Implement `fill_file_upload(ref, file_path)` that clicks file input and provides file path; verifies upload via snapshot; handles missing file and upload failures
    - Implement `fill_field(field, value, retry_max, retry_backoff)` that routes to the appropriate fill method based on field role, with retry wrapper
    - _Requirements: 7.1–7.5, 8.1–8.5, 9.1–9.5, 12.1, 12.2_

  - [ ]* 10.2 Write property test for dropdown option matching
    - **Property 11: Dropdown option matching — case-insensitive substring**
    - Generate random target strings and option lists
    - Assert exact case-insensitive match is preferred, then first substring match, then None
    - **Validates: Requirements 8.3**

- [x] 11. Implement multi-page handler (`multipage.py`)
  - [x] 11.1 Implement `detect_navigation_button`, `is_same_page`, and `handle_multipage` functions
    - Implement `detect_navigation_button(snapshot)` that finds Next/Continue/Review/Submit buttons; returns `(ref, button_type)`
    - Implement `is_same_page(prev_snapshot, curr_snapshot)` that compares snapshots to detect loops
    - Implement `handle_multipage(fill_page_fn, max_pages)` that orchestrates multi-page filling: fill current page → detect nav button → click if "next"/"review" → repeat; stop on "submit" with "manual_attention" status; detect loops via `is_same_page`
    - _Requirements: 10.1–10.5_

  - [ ]* 11.2 Write property test for page loop detection
    - **Property 18: Page loop detection**
    - Generate pairs of identical and different snapshots
    - Assert `is_same_page` returns True for identical snapshots and False for different ones
    - **Validates: Requirements 10.3, 10.5**

- [x] 12. Implement report generator (`report.py`)
  - [x] 12.1 Implement `generate_report`, `export_report_json`, `print_report`, `print_batch_summary`, `serialize_report`, and `deserialize_report` functions
    - Implement `generate_report(job_url, job_title, config_path, results)` that creates a FillReport with ISO 8601 UTC timestamp
    - Implement `export_report_json(report, path)` that writes to `data/fill_reports/{job_id}_report.json`
    - Implement `print_report(report)` that prints human-readable summary with total, success, failed, manual_attention, skipped, unmatched, learned counts
    - Implement `print_batch_summary(summary)` that prints per-job outcomes
    - Implement `serialize_report` / `deserialize_report` for JSON round-trip
    - _Requirements: 11.1–11.6_

  - [ ]* 12.2 Write property test for FillReport serialization round-trip
    - **Property 12: FillReport serialization round-trip**
    - Generate random FillReports with various statuses
    - Assert `deserialize_report(serialize_report(report))` produces an equivalent report
    - **Validates: Requirements 11.6**

  - [ ]* 12.3 Write property test for batch job counting invariant
    - **Property 17: Batch job counting invariant**
    - Generate random sequences of job outcomes (succeeded, failed, skipped)
    - Assert `total_jobs == succeeded_jobs + failed_jobs + skipped_jobs` and each count matches
    - **Validates: Requirements 13.3**

- [x] 13. Checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 14. Implement navigator (`navigator.py`)
  - [x] 14.1 Implement `navigate_to_job` and `find_and_click_apply_button` functions
    - Implement `navigate_to_job(job_url)` that calls `browser_navigate` and returns the snapshot
    - Implement `find_and_click_apply_button(snapshot)` that searches for "Easy Apply" or "Apply" button in the accessibility snapshot, clicks it via `browser_click`, and returns the new snapshot; returns `None` if no apply button found
    - Handle page load timeout (>30s) with FillResult status "failed"
    - Handle missing apply button with FillResult status "skipped"
    - _Requirements: 3.1–3.6_

- [x] 15. Implement CLI entry point and orchestrator (`cli.py`)
  - [x] 15.1 Implement `parse_args` and `run` functions
    - Implement `parse_args(argv)` with `--config` (default: `applicant_config.json`), `--dry-run`, `--easy-only` arguments
    - Implement `run(argv)` orchestration: parse args → resolve Active_Config_Path to absolute path → log it → load config → load job queue → for each job: navigate → find apply → scan-match-fill cycle (via multi-page handler) → generate report → print batch summary
    - Pass Active_Config_Path to Config_Loader, Config_Updater, and Report_Generator
    - In dry-run mode: scan and match fields without calling fill/click operations, output planned FillActions
    - Handle unexpected errors per job: catch, record in FillReport, continue to next job
    - _Requirements: 1.1, 1.2, 1.3, 13.1–13.5, 15.1–15.7_

  - [x] 15.2 Wire the scan-match-fill cycle
    - For each page: call `scan_form` → for each field: call `match_field` → if matched: call `fill_field` → if unmatched: call `prompt_for_field` → if user provides answer: fill field + call `update_config_custom_answer` to learn → if user skips: record as "skipped"
    - Integrate with `handle_multipage` for multi-page forms
    - Record all FillResults including source ("standard", "custom", "learned", "manual")
    - _Requirements: 4.1–4.6, 5.1–5.12, 6.1–6.6, 7.1–7.5, 14.1–14.9_

- [x] 16. Checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 17. Add `autofill_pw` to project configuration
  - [x] 17.1 Update `pyproject.toml` to include `autofill_pw` package
    - Add `"autofill_pw*"` to `[tool.setuptools.packages.find] include` list
    - Add `autofill_pw/tests` to `[tool.pytest.ini_options] testpaths`
    - _Requirements: 1.1, 15.1_

- [x] 18. Final checkpoint — Ensure all tests pass
  - Run the full test suite (`pytest getajob/autofill_pw/`)
  - Verify all property-based tests pass with ≥100 iterations
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties from the design document (18 properties total)
- Unit tests validate specific examples and edge cases
- The system uses Playwright MCP tools via the Kiro MCP interface — Python code structures logic and data flow, actual browser interaction happens through MCP tool invocations
- All modules live under `getajob/autofill_pw/` to keep them separate from the existing Selenium-based `getajob/autofill/`
