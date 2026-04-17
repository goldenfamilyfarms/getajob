# Implementation Plan: LinkedIn Recon & Apply Pipeline

## Overview

Extend the existing `pw_autofill/linkedin.py` with form filling, account gate handling, gap analysis, and CLI integration. The existing recon flow (`run_linkedin_recon`) is the backbone — new components plug in after recon. All new logic stays in `linkedin.py` except CLI wiring in `main.py`.

## Tasks

- [ ] 1. Type fix and data model extensions
  - [x] 1.1 Update `scan_page_fields` signature to accept `Union[Page, Frame]`
    - Change type annotation from `Page` to `Page | Frame` in `pw_autofill/linkedin.py`
    - Add `Frame` to the import from `playwright.async_api` (already imported in `_get_content_frame` but move to top-level)
    - No logic change needed — `Frame.evaluate()` has the same API as `Page.evaluate()`
    - _Requirements: 10.1, 10.2, 10.3_

  - [x] 1.2 Extend `ReconReport` dataclass with fill tracking fields
    - Add `fill_reports: list[FillReport] = field(default_factory=list)` to `ReconReport`
    - Add `total_filled: int = 0` to `ReconReport`
    - Add import for `FillReport` from `pw_autofill.report`
    - _Requirements: 11.1_

  - [ ]* 1.3 Write property test for ReconReport serialization round-trip
    - **Property 8: ReconReport serialization round-trip**
    - Build Hypothesis composite strategy generating random `ReconReport` instances with nested `LinkedInJob`, `FieldInfo`, `ApplicationRecon`, and `FillReport` objects
    - Verify `json.loads(json.dumps(dataclasses.asdict(report)))` equals `dataclasses.asdict(report)`
    - **Validates: Requirements 11.1, 11.3**

- [ ] 2. Gap analysis implementation
  - [x] 2.1 Implement `analyze_gaps()` function in `linkedin.py`
    - Accept `list[FieldInfo]` and `ApplicantConfig`, return `(matched_labels, unmatched_labels, gap_frequency_dict)`
    - For each field, extract best label: `label > aria_label > placeholder > name > id`
    - Try `classify_field(label)` against `_KNOWN_FIELD_PATTERNS`
    - Try `_match_custom(label, config.custom_answers)` if classify returns UNKNOWN
    - If neither matches, record as unmatched and increment gap counter
    - Sort gap dict by frequency descending
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5_

  - [ ]* 2.2 Write property test for field classification partitioning
    - **Property 4: Field classification partitioning**
    - Generate arbitrary label strings with `st.text()`
    - Verify `classify_field(label)` returns a known config key iff label matches a `_KNOWN_FIELD_PATTERNS` regex, else returns `"UNKNOWN"`
    - Verify classification is exhaustive and mutually exclusive
    - **Validates: Requirements 5.1, 8.1, 8.2, 8.3**

  - [ ]* 2.3 Write property test for custom answers regex matching
    - **Property 5: Custom answers regex matching**
    - Generate `custom_answers` dicts with `st.dictionaries(st.from_regex(...), st.text())` and labels with `st.text()`
    - Verify `_match_custom(label, custom_answers)` returns `True` iff at least one regex key matches the label
    - **Validates: Requirements 5.4**

  - [ ]* 2.4 Write property test for gap summary frequency sorting
    - **Property 7: Gap summary frequency sorting**
    - Generate gap dicts with `st.dictionaries(st.text(min_size=1), st.integers(min_value=1))`
    - Verify sorted output is ordered by count descending
    - **Validates: Requirements 8.4**

- [x] 3. Checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 4. Account gate detection and handling
  - [x] 4.1 Add gate detection constants and implement `detect_account_gate()`
    - Add `_GATE_FIELD_PATTERNS` list of compiled regexes for registration-specific fields ("create password", "confirm password", "create account", "sign up", "register")
    - Add `_CAPTCHA_PATTERNS` list for CAPTCHA iframe detection
    - Implement `detect_account_gate(page) -> bool` that scans page fields and checks labels against `_GATE_FIELD_PATTERNS`
    - Return `True` if any field label matches a gate pattern AND no typical application fields (resume upload, cover letter) are present
    - _Requirements: 7.1_

  - [x] 4.2 Implement `handle_account_gate()` function
    - Implement `handle_account_gate(page, config) -> str` returning `"cleared"` or `"skipped"`
    - Auto-fill email from `config.email`, name from `config.first_name`/`config.last_name`
    - Generate a session password for password fields
    - Detect CAPTCHA iframes (src containing "captcha", "recaptcha", "hcaptcha") and pause with user prompt
    - Detect email verification text ("verify your email", "check your inbox") and pause with user prompt
    - After user signals, return control to caller
    - _Requirements: 7.2, 7.3, 7.4, 7.5_

  - [ ]* 4.3 Write property test for account gate detection
    - **Property 6: Account gate detection**
    - Generate sets of field labels with/without registration patterns
    - Verify detector returns `True` iff at least one label matches a `_GATE_FIELD_PATTERNS` regex
    - Verify detector returns `False` for sets containing only typical application fields
    - **Validates: Requirements 7.1**

- [ ] 5. Easy Apply form filling
  - [x] 5.1 Implement `fill_easy_apply()` function in `linkedin.py`
    - Accept `page, context, job, config`, return `FillReport`
    - Click Easy Apply button to open modal, wait for render
    - For each modal step: scan fields via `scan_page_fields(frame)`, match labels to `ApplicantConfig` via `classify_field()`, try `_match_custom()` for custom answers
    - Fill text fields via `fill_text_field()`, dropdowns via `select_dropdown()`, file uploads via `upload_file()` for resume/cv labels
    - Record unmatched fields as `"manual_attention"` in `FillResult`
    - Click Next/Continue/Review to advance steps
    - Stop when Submit button is detected (do NOT click)
    - Leave modal open for user review
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7_

- [ ] 6. External application filling
  - [x] 6.1 Implement `fill_external()` function in `linkedin.py`
    - Accept `context, job, config`, return `FillReport`
    - Open `job.external_url` in new tab via `context.new_page()`
    - Wait for load, update ATS platform from final URL via `detect_ats_platform()`
    - Check for account gate via `detect_account_gate(page)`
    - If gate detected, call `handle_account_gate(page, config)`
    - Delegate to `fill_application(page, config, job.external_url, job.ats_platform)` from `filler.py`
    - Leave tab open (filled but not submitted)
    - Return `FillReport`
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_

- [ ] 7. Pipeline orchestrator
  - [x] 7.1 Implement `run_linkedin_pipeline()` in `linkedin.py`
    - Accept `page, context, config, max_pages, max_scan, max_apply, us_only, recon_only, report_dir`
    - Call existing `run_linkedin_recon()` for recon phase
    - If not `recon_only`, iterate `report.applications` and fill up to `max_apply` jobs:
      - Easy Apply jobs → `fill_easy_apply()`
      - External jobs → `fill_external()`
      - Append each `FillReport` to `report.fill_reports`, increment `report.total_filled`
    - Run `analyze_gaps()` on all scanned fields, update `report.field_gap_summary`
    - Call `export_recon_report()` to write JSON to `report_dir`
    - Return `ReconReport`
    - _Requirements: 9.1, 9.2, 9.6, 11.1, 11.2_

  - [x] 7.2 Update `export_recon_report()` to include `fill_reports` and `total_filled`
    - Add `fill_reports` and `total_filled` to the serialized dict
    - Use `dataclasses.asdict()` for `FillReport` serialization
    - Ensure filename contains `"linkedin_recon"` and a timestamp
    - Create report directory with `mkdir(parents=True, exist_ok=True)` if missing
    - _Requirements: 11.1, 11.2, 11.3_

- [x] 8. Checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 9. CLI integration
  - [x] 9.1 Add LinkedIn CLI arguments to `parse_args()` in `main.py`
    - Add `--linkedin` (`store_true`, default `False`)
    - Add `--linkedin-recon-only` (`store_true`, default `False`)
    - Add `--linkedin-max-pages` (`int`, default `3`)
    - Add `--linkedin-max-scan` (`int`, default `20`)
    - Add `--linkedin-max-apply` (`int`, default `5`)
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5_

  - [x] 9.2 Implement `run_linkedin()` async function in `main.py`
    - Launch Playwright, create browser context with `USER_AGENT`
    - Navigate to LinkedIn jobs recommended page
    - Call `run_linkedin_pipeline()` with parsed args and loaded `ApplicantConfig`
    - Reuse existing `--resume`, `--overrides`, `--us-only`, `--headless`, `--report-dir` flags
    - Keep browser open for manual review if interactive terminal
    - _Requirements: 9.1, 9.6, 9.7_

  - [x] 9.3 Wire `--linkedin` flag into `main()` dispatch
    - Add `elif args.linkedin:` branch in `main()` that calls `asyncio.run(run_linkedin(config, args))`
    - Pass `report_dir`, `headless`, `us_only` from existing args
    - _Requirements: 9.1, 9.7_

  - [ ]* 9.4 Write unit tests for CLI argument parsing
    - Test `--linkedin` flag sets `linkedin=True`
    - Test `--linkedin-recon-only` flag sets `linkedin_recon_only=True`
    - Test `--linkedin-max-pages 5` sets `linkedin_max_pages=5`
    - Test `--linkedin-max-scan 10` sets `linkedin_max_scan=10`
    - Test `--linkedin-max-apply 3` sets `linkedin_max_apply=3`
    - Test defaults: `linkedin=False`, `linkedin_max_pages=3`, `linkedin_max_scan=20`, `linkedin_max_apply=5`
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.7_

- [ ] 10. Remaining property tests
  - [ ]* 10.1 Write property test for field extraction preservation
    - **Property 1: Field extraction preservation**
    - Generate raw job card dicts with `st.text(min_size=1)` for company/location
    - Verify non-empty company input → non-empty `LinkedInJob.company`; same for location
    - **Validates: Requirements 1.1, 1.2**

  - [ ]* 10.2 Write property test for job ID deduplication
    - **Property 2: Job ID deduplication**
    - Generate lists of raw job card dicts with `st.lists(st.fixed_dictionaries({...}))` containing repeated job IDs
    - Verify output list has unique job IDs (set cardinality equals list length)
    - **Validates: Requirements 1.4**

  - [ ]* 10.3 Write property test for ATS platform detection
    - **Property 3: ATS platform detection**
    - Generate URLs containing known ATS domain patterns via `st.sampled_from(_ATS_PATTERNS)`
    - Verify `detect_ats_platform(url)` returns correct platform name for known patterns
    - Verify unknown URLs return `"unknown"`
    - **Validates: Requirements 2.3**

- [ ] 11. CLI command documentation
  - [x] 11.1 Add LinkedIn pipeline commands to `global-cli-commands.md`
    - Document LinkedIn recon-only command: `python -m pw_autofill.main --linkedin --linkedin-recon-only`
    - Document LinkedIn recon-and-fill command: `python -m pw_autofill.main --linkedin`
    - Document LinkedIn with US-only filtering: `python -m pw_autofill.main --linkedin --us-only`
    - Each entry: command, context (LOCAL), purpose, flag explanations, preconditions, expected result
    - _Requirements: 12.1, 12.2_

- [x] 12. Final checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties from the design document
- Unit tests validate specific examples and edge cases
- All new code goes in `pw_autofill/linkedin.py` except CLI wiring in `main.py`
- Test files: `tests/test_linkedin_properties.py`, `tests/test_linkedin_unit.py`
