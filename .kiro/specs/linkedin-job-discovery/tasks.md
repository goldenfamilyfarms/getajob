# Implementation Plan: LinkedIn Job Discovery

## Overview

This plan implements live job discovery from LinkedIn search results, external site classification, and integration with the existing `autofill_pw` pipeline. The implementation introduces two new modules (`linkedin_scraper.py`, `site_classifier.py`), extends two existing modules (`job_queue.py`, `cli.py`), and adds comprehensive tests. Each task builds incrementally, wiring components together at the end.

## Tasks

- [x] 1. Define data models and extend job_queue.py
  - [x] 1.1 Add ScrapedJobCard dataclass and LiveJobEntry dataclass to job_queue.py
    - Add `ScrapedJobCard` with fields: `job_id`, `title`, `company`, `location`, `apply_type`, `linkedin_url`
    - Add `LiveJobEntry` with fields: `id`, `title`, `company`, `location`, `apply_type`, `linkedin_url`, `external_url`, `status`
    - Add `VALID_JOB_STATUSES` tuple with all valid status values
    - Keep existing `JobEntry` and `load_job_queue` unchanged for backward compatibility
    - _Requirements: 3.1, 7.4_

  - [x] 1.2 Implement build_live_queue function in job_queue.py
    - Convert `list[ScrapedJobCard]` to `list[LiveJobEntry]` preserving all fields
    - Support `easy_only` filter (keep only `apply_type == "easy_apply"`)
    - Support `external_only` filter (keep only `apply_type == "external"`)
    - Set initial `status` to `"pending"` and `external_url` to `""`
    - Exit with descriptive error if queue is empty after filtering
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

  - [x] 1.3 Implement export_queue_summary function in job_queue.py
    - Write queue state as JSON with `search_url`, `scraped_at`, `total_discovered`, `jobs` array, and `summary` counts per status
    - Summary counts must match actual status distribution in the queue
    - _Requirements: 7.4, 7.5_

  - [ ]* 1.4 Write property tests for job_queue.py extensions
    - **Property 3: Queue building preserves data and filters correctly**
    - **Validates: Requirements 3.1, 3.2, 3.3, 3.4, 7.4**

  - [ ]* 1.5 Write property test for summary counts
    - **Property 6: Summary counts match actual status distribution**
    - **Validates: Requirements 7.5**

  - [ ]* 1.6 Write property test for deduplication
    - **Property 2: Deduplication removes duplicates without losing unique entries**
    - **Validates: Requirements 2.5**

- [x] 2. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 3. Implement linkedin_scraper.py
  - [x] 3.1 Create autofill_pw/linkedin_scraper.py with ScraperBrowserOps protocol and scrape_search_page function
    - Define `ScraperBrowserOps` protocol with `navigate`, `click`, `type`, `snapshot`, `wait_for`, `get_tabs`, `select_tab`, `close_tab` methods
    - Implement `scrape_search_page(snapshot)` to extract `ScrapedJobCard` list from a single search results page accessibility snapshot
    - Extract `job_id`, `title`, `company`, `location` from job card nodes
    - Classify `apply_type` as `"easy_apply"` or `"external"` based on Easy Apply badge presence
    - Skip cards missing required fields (no ID), log warning
    - _Requirements: 2.1, 2.2, 2.3, 2.4_

  - [x] 3.2 Implement detect_login_wall and pagination helpers
    - Implement `detect_login_wall(snapshot)` returning `True` if LinkedIn login wall is detected instead of search results
    - Implement `find_pagination_next(snapshot)` returning the ref of the Next button or `None` if on last page
    - Implement `scroll_job_panel(browser)` to scroll the job listing panel and return the final snapshot
    - _Requirements: 1.3, 1.4, 1.5_

  - [x] 3.3 Implement scrape_linkedin_search orchestration function
    - Navigate to search URL, detect login wall (abort with error if detected)
    - Scroll job panel, extract cards, paginate up to `max_pages`
    - Deduplicate cards by `job_id` across pages
    - Return complete `list[ScrapedJobCard]`
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.5_

  - [x] 3.4 Implement resolve_external_url function
    - Navigate to LinkedIn job detail page
    - Find and click the external Apply button
    - Detect new tab, capture external URL
    - Return `None` if no Apply button found or timeout occurs
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

  - [ ]* 3.5 Write property test for job card extraction
    - **Property 1: Job card extraction preserves metadata and classifies apply type**
    - **Validates: Requirements 2.1, 2.2, 2.3**

  - [ ]* 3.6 Write property test for login wall detection
    - **Property 5: Login wall detection**
    - **Validates: Requirements 1.3**

  - [ ]* 3.7 Write unit tests for linkedin_scraper.py
    - Test pagination stopping at `max_pages`
    - Test timeout handling when browser raises `TimeoutError`
    - Test skipping cards with missing job ID
    - _Requirements: 1.4, 4.5_

- [x] 4. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 5. Implement site_classifier.py
  - [x] 5.1 Create autofill_pw/site_classifier.py with PageClassification enum and ClassificationResult dataclass
    - Define `PageClassification` enum: `DIRECT_APPLY`, `SIGN_IN_REQUIRED`, `ACCOUNT_CREATION_REQUIRED`, `UNKNOWN`
    - Define `ClassificationResult` dataclass with `classification`, `external_url`, `confidence`, `signals`
    - Define `ClassifierBrowserOps` protocol
    - _Requirements: 5.2, 5.3, 5.4, 5.6_

  - [x] 5.2 Implement classify_page function
    - Analyze accessibility snapshot for direct apply signals (first name, last name, email, phone form fields)
    - Detect sign-in signals (sign in, log in, email + password without verify password)
    - Detect account creation signals (create account, register, sign up, verify password)
    - Return `"unknown"` if no patterns match
    - Include confidence level and human-readable signal list
    - _Requirements: 5.2, 5.3, 5.4, 5.6_

  - [x] 5.3 Implement helper detection functions
    - `detect_cookie_banner(snapshot)` — find cookie consent dismiss button ref
    - `detect_captcha(snapshot)` — detect CAPTCHA/Turnstile challenges
    - `detect_intermediate_page(snapshot)` — find "Apply Now" button on intermediate pages
    - _Requirements: 8.1, 8.2, 8.3_

  - [x] 5.4 Implement LearnedNavAction dataclass and serialization
    - Define `LearnedNavAction` with `url_pattern`, `element_role`, `element_name`, `action`
    - Implement `load_learned_actions(path)` and `save_learned_actions(actions, path)` for JSON persistence
    - Implement `replay_learned_actions(url, actions, browser)` for URL pattern matching and action replay
    - _Requirements: 9.3, 9.4, 9.5_

  - [x] 5.5 Implement classify_external_page orchestration function
    - Navigate to external URL
    - Check and replay learned actions for matching URL patterns
    - Dismiss cookie banners if detected
    - Follow intermediate pages (up to 3 redirects)
    - Classify final page
    - Detect CAPTCHA and classify as `"unknown"` if found
    - _Requirements: 5.1, 5.5, 8.1, 8.2, 8.3, 8.4, 9.5_

  - [x] 5.6 Implement attempt_sign_in function
    - Fill sign-in form with `gate_email` and `gate_password` from config
    - Return new snapshot after sign-in attempt, or `None` on failure
    - _Requirements: 9.6, 9.7_

  - [ ]* 5.7 Write property test for page classification
    - **Property 4: Page classification correctness**
    - **Validates: Requirements 5.2, 5.3, 5.4, 5.6**

  - [ ]* 5.8 Write property test for LearnedNavAction round-trip
    - **Property 7: LearnedNavAction serialization round-trip**
    - **Validates: Requirements 9.3, 9.4**

  - [ ]* 5.9 Write property test for URL pattern matching
    - **Property 8: URL pattern matching for learned actions**
    - **Validates: Requirements 9.5**

  - [ ]* 5.10 Write unit tests for site_classifier.py
    - Test cookie banner dismissal with mock snapshot
    - Test CAPTCHA detection with Turnstile elements
    - Test intermediate page click-through sequence
    - Test max redirect limit (>3 intermediates)
    - Test sign-in with and without credentials
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 9.6, 9.7_

- [x] 6. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Extend cli.py with discovery mode
  - [x] 7.1 Add new CLI arguments to parse_args
    - Add `--search-url` argument for LinkedIn job search URL
    - Add `--max-pages` argument with default of 3
    - Add `--external-only` flag
    - Preserve existing `--config`, `--dry-run`, `--easy-only` arguments
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_

  - [x] 7.2 Implement run_discovery orchestration function in cli.py
    - Load config, validate `--search-url` is provided
    - Call `scrape_linkedin_search` to discover jobs
    - Call `build_live_queue` with filter flags
    - For each job: call `resolve_external_url`, then `classify_external_page`
    - For `direct_apply` jobs: run existing autofill pipeline (scan → match → fill → multipage)
    - For other categories: record status and continue
    - Handle learned actions: persist new custom answers and navigation actions
    - Export queue summary JSON at end of run
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 7.1, 7.2, 7.3, 9.1, 9.2_

  - [x] 7.3 Implement discovery summary table printing
    - Print summary table with each job's title, company, classification, and status
    - Summary must contain all job information from the processed queue
    - _Requirements: 10.6_

  - [ ]* 7.4 Write property test for summary table completeness
    - **Property 9: Summary table contains all job information**
    - **Validates: Requirements 10.6**

  - [ ]* 7.5 Write unit tests for CLI discovery mode
    - Test `--search-url`, `--max-pages`, `--external-only` argument parsing with defaults
    - Test empty queue error when filters exclude everything
    - Test dry-run mode discovers and classifies without filling
    - _Requirements: 10.1, 10.3, 10.4, 10.5_

- [x] 8. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 9. Integration wiring and end-to-end tests
  - [x] 9.1 Wire all components together and verify imports
    - Ensure `linkedin_scraper.py` imports `ScrapedJobCard` from `job_queue.py`
    - Ensure `cli.py` imports from `linkedin_scraper`, `site_classifier`, and extended `job_queue`
    - Ensure `site_classifier.py` uses existing `scanner`, `matcher`, `filler`, `multipage` modules for direct_apply jobs
    - Verify no circular imports
    - _Requirements: 6.1, 6.2, 6.3, 6.4_

  - [ ]* 9.2 Write integration tests for full discovery flow
    - Test end-to-end: mock browser returning search results → job detail → external page → form fill
    - Test mixed classification flow: queue with direct_apply, sign_in, and unknown jobs
    - Test learned actions replay: write `learned_actions.json`, run classifier on matching URL
    - Test existing pipeline integration: verify `scan_form`, `match_field`, `fill_field`, `handle_multipage` are called for direct_apply jobs
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 7.1, 7.2, 7.3, 9.5_

- [x] 10. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate the 9 universal correctness properties from the design document
- Unit tests validate specific examples and edge cases
- The existing `autofill_pw` modules (scanner, matcher, filler, multipage, navigator, config, prompt, report, retry) are consumed unchanged
- Hypothesis (already in `pyproject.toml` dev dependencies) is used for property-based testing
