# Implementation Plan: Automation Platform

## Overview

This plan follows the 14-phase incremental implementation strategy from the design document. Each phase builds on the previous, starting with shared platform infrastructure and progressively adding workflows. The LinkedIn workflow migration (Phase 2) is the first real workflow and must preserve backward compatibility with existing `pw_autofill/` CLI commands. All subsequent workflows consume the shared core established in Phase 1.

Technology stack: Python 3.11+, Playwright, SQLAlchemy + SQLite, Pydantic Settings, Typer, pytest + Hypothesis.

## Tasks

- [x] 1. Phase 1 — Foundational Platform Infrastructure
  - [x] 1.1 Create project scaffolding and `pyproject.toml`
    - Create the `automation_platform/` package with `__init__.py` and `__main__.py`
    - Create `automation_platform/core/__init__.py`, `automation_platform/cli/__init__.py`, `automation_platform/workflows/__init__.py`
    - Create `pyproject.toml` declaring all dependencies: Python 3.11+, playwright, sqlalchemy, pydantic, pydantic-settings, typer, pandas, openpyxl, pypdf, pymupdf, requests, httpx, pytest, hypothesis, pytest-asyncio, alembic
    - Create `config/platform.toml` with static defaults and `config/profiles/` directory
    - Create `.env.example` documenting all required environment variables
    - _Requirements: 1.1, 1.2, 1.3_

  - [x] 1.2 Implement `core/config.py` — ConfigManager with Pydantic Settings
    - Define `PlatformConfig(BaseSettings)` with `env_prefix="AUTOPLATFORM_"`, fields for db_path, log_level, log_dir, data_dir, reports_dir, config_dir, and all secret fields (notion_api_key, smtp_*, github_token, gitlab_token, jira_token)
    - Define `WorkflowConfig(BaseSettings)` base class with enabled, log_level, retry_max, retry_backoff
    - Define `LinkedInConfig(WorkflowConfig)` with max_pages, max_scan, max_apply, max_submit, submit_delay, headless, us_only
    - Implement `ConfigManager` class with `load()`, `workflow_config()`, `get_secret()` methods supporting four config layers: static defaults → user profile → workflow-specific → learned runtime
    - Secrets resolved exclusively from environment variables, not config files
    - Raise descriptive error when required config field is missing across all layers
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_

  - [ ]* 1.3 Write property test for ConfigManager round-trip
    - **Property 1: Configuration Round-Trip** — For any valid PlatformConfig or WorkflowConfig, serializing to dict via `.model_dump()` then reconstructing SHALL produce an equivalent object
    - **Validates: Requirements 2.6**

  - [x] 1.4 Implement `core/logging.py` — Structured per-workflow logger
    - Implement `setup_workflow_logger(workflow_name, log_dir, level, also_stdout)` function
    - Produce structured log entries with timestamp, log level, workflow name, and message
    - Write per-workflow log files to `logs/{workflow_name}_{date}.log`
    - Support configurable log levels per workflow via ConfigManager
    - Route each workflow's entries to the correct log file when multiple workflows run in same process
    - Emit to stdout for interactive use
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

  - [ ]* 1.5 Write property test for log entry structure
    - **Property 18: Log Entry Structure Completeness** — For any workflow name and log message, structured log output SHALL contain valid ISO timestamp, log level, workflow name, and message text
    - **Validates: Requirements 3.1**

  - [x] 1.6 Implement `core/storage.py` — StorageManager with path validation
    - Implement `StorageManager` class with `workflow_input()`, `workflow_output()`, `reports_dir()`, `logs_dir()`, `config_dir()`, `ensure_dirs()`, `validate_path()` methods
    - Resolve all paths using convention `data/{workflow_name}/input/` and `data/{workflow_name}/output/`
    - Create directories on first access if they do not exist
    - Return absolute `pathlib.Path` objects
    - `validate_path()` rejects paths that escape the workflow's designated directory (including `../`, absolute paths, symlinks)
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

  - [ ]* 1.7 Write property test for storage path containment
    - **Property 14: Storage Path Containment** — For any workflow name and any requested path (including traversal attempts), `validate_path()` SHALL reject all paths resolving outside `data/{workflow_name}/`
    - **Validates: Requirements 4.5**

  - [x] 1.8 Implement `core/retry.py` — WorkflowStatus enum + RetryHandler
    - Define `WorkflowStatus` enum: SUCCESS, FAILED, RETRYABLE_FAILURE, USER_INPUT_REQUIRED, SKIPPED, PARTIAL_SUCCESS
    - Define `StepResult` dataclass with status, message, data, attempts, error_details
    - Implement `RetryHandler` class with configurable max_retries and backoff_base
    - `execute()` method retries RETRYABLE_FAILURE with exponential backoff, escalates to FAILED after max retries
    - Log each retry attempt with attempt number, delay, and failure reason
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5_

  - [x] 1.9 Implement `core/database.py` + `core/models.py` — SQLAlchemy base + shared models
    - Implement `DatabaseManager` class with `create_tables()`, `get_session()`, `migrate()` methods
    - Define `Base(DeclarativeBase)` for all models to inherit
    - Define `WorkflowRun` model: id, workflow_name, start_time, end_time, status, input_params_hash, error_details
    - Define `AuditLog` model: id, workflow_name, run_id (FK), action_type, target_entity, timestamp, outcome, file_paths, user_prompts, source_inputs, notion_pages, pipeline_stage
    - Define `NotionSyncState` model: id, item_id (unique), notion_page_id, sync_status, last_synced
    - Define `NotionSyncQueue` model: id, source_workflow, source_id, sync_type, payload, status, notion_page_id, error_message
    - Support concurrent read access via WAL mode
    - _Requirements: 9.1, 9.2, 9.3, 9.5, 9.6, 30.1, 30.2, 30.3, 30.4_

  - [ ]* 1.10 Write property test for WorkflowRun DB round-trip
    - **Property 6: Workflow Run DB Round-Trip** — For any WorkflowRun with valid fields, persisting to DB then reading back by run ID SHALL return all original fields unchanged
    - **Validates: Requirements 30.5**

  - [x] 1.11 Implement `core/workflow_runner.py` — WorkflowRunner protocol + CheckpointManager
    - Define `WorkflowRunner` protocol with `workflow_name`, `run()`, `resume()`, `get_checkpoints()` methods
    - Implement `CheckpointManager` class with `record_checkpoint()`, `get_last_checkpoint()`, `should_skip()` methods
    - Checkpoints stored in DB for resume support
    - _Requirements: 36.1, 36.2, 36.3, 36.4, 37.1_

  - [x] 1.12 Implement `core/safety.py` — Confirmation prompts, dry-run, encryption
    - Implement `SafetyController` class with `confirm_action()`, `encrypt_sensitive()`, `decrypt_sensitive()`, `is_dry_run()` methods
    - Confirmation required before irreversible actions
    - Encryption for sensitive data at rest (veteran/disability status)
    - _Requirements: 39.1, 39.3, 39.4, 39.5, 39.6_

  - [x] 1.13 Implement `core/file_manager.py` — Artifact registration and cleanup
    - Implement `FileManager` class with `register()`, `cleanup()`, `list_artifacts()` methods
    - Register artifacts with metadata: workflow name, artifact type, file path, creation timestamp, size
    - Cleanup removes temporary artifacts older than configurable retention period
    - Prevent deletion of artifacts referenced by other workflows or marked permanent
    - Verify file exists at specified path on registration
    - _Requirements: 14.1, 14.2, 14.3, 14.4_

  - [x] 1.14 Set up Alembic for database migrations
    - Create `alembic.ini` and `alembic/env.py` configured for the platform's SQLAlchemy models
    - Create initial migration for all shared models (WorkflowRun, AuditLog, NotionSyncState, NotionSyncQueue)
    - _Requirements: 9.4_

  - [x] 1.15 Implement `cli/app.py` + `cli/platform_commands.py`
    - Create Typer app root in `cli/app.py` with `autoplatform` as the entry point
    - Implement `platform init` command: initialize DB, create directory structures, validate configuration
    - Implement `platform status` command: show workflow run history
    - Implement `platform report` command: query and display reports by workflow
    - Implement `platform run-all-pending` command: execute all workflows with pending work in dependency order
    - Register platform subcommand group in app.py
    - _Requirements: 35.1, 35.2, 35.3, 35.4, 35.9_

  - [ ]* 1.16 Write unit tests for core utilities
    - Test ConfigManager loading, layering, missing field errors, secret resolution
    - Test StorageManager path resolution, directory creation, path validation rejection
    - Test RetryHandler retry logic, backoff timing, max retry escalation
    - Test DatabaseManager session creation, table creation, WAL mode
    - Test FileManager registration, cleanup, permanent artifact protection
    - Test SafetyController encryption round-trip, confirmation logic
    - _Requirements: 41.1, 41.2_

- [x] 2. Checkpoint — Verify Phase 1 foundation
  - Ensure all tests pass, ask the user if questions arise.

- [x] 3. Phase 2 — LinkedIn Workflow Migration
  - [x] 3.1 Create `workflows/linkedin/` package structure
    - Create `workflows/linkedin/__init__.py`, `workflows/linkedin/tests/__init__.py`
    - Create empty module files: `models.py`, `runner.py`, `applicant.py`, `filler.py`, `fields.py`, `scraper.py`, `linkedin_pipeline.py`, `gate_detector.py`, `field_memory.py`
    - _Requirements: 1.4, 37.2_

  - [x] 3.2 Migrate `ApplicantConfig` to Pydantic model + registry (`applicant.py`)
    - Migrate `pw_autofill/config.py` `ApplicantConfig` dataclass to Pydantic `BaseModel` with typed fields
    - Migrate `pw_autofill/registry.py` `ApplicantProfile` and `APPLICANT_REGISTRY` into `applicant.py`
    - Migrate `parse_resume_md()` and `load_config()` functions
    - Preserve all existing fields: first_name, last_name, email, phone, resume_path, location, country, linkedin, github, current_company, current_title, gate_email, gate_password, dropdown_answers, extra_answers, custom_answers
    - gate_password encrypted at rest via SafetyController
    - _Requirements: 1.4, 15.5, 39.4_

  - [x] 3.3 Migrate `fields.py` — Field locators (minimal changes)
    - Copy `pw_autofill/fields.py` to `workflows/linkedin/fields.py`
    - Update imports to use platform-relative paths
    - Preserve `LocatorStrategy`, `FieldLocator`, `fill_text_field()`, `upload_file()`, `select_dropdown()` and all helper functions
    - _Requirements: 1.4, 15.1_

  - [x] 3.4 Migrate `filler.py` — Form filling with core RetryHandler
    - Copy `pw_autofill/filler.py` to `workflows/linkedin/filler.py`
    - Update imports to use platform-relative paths (fields, report models)
    - Integrate core `RetryHandler` for retry logic instead of manual retry loops
    - Preserve all field matching patterns, custom question handling, Greenhouse combobox logic, submit button detection
    - _Requirements: 1.4, 15.1, 15.3, 15.5_

  - [x] 3.5 Migrate `scraper.py` — Career site scraping with core BrowserManager
    - Copy `pw_autofill/scraper.py` to `workflows/linkedin/scraper.py`
    - Update imports to use platform-relative paths
    - Integrate core `BrowserManager` for context creation
    - Preserve all site-specific scrapers (Grafana, Datadog, Elastic, etc.), keyword matching, and `scrape_all_sites()` orchestrator
    - _Requirements: 1.4, 15.1_

  - [x] 3.6 Migrate `linkedin.py` to `linkedin_pipeline.py`
    - Copy `pw_autofill/linkedin.py` to `workflows/linkedin/linkedin_pipeline.py`
    - Update imports to use platform-relative paths
    - Integrate core BrowserManager, ReportEngine, RetryHandler
    - Preserve `run_linkedin_pipeline()`, `analyze_gaps()`, `detect_account_gate()`, `scan_page_fields()`, Easy Apply flow, external ATS flow
    - _Requirements: 1.4, 15.1, 15.2, 15.3, 15.4_

  - [x] 3.7 Define LinkedIn DB models (`models.py`)
    - Define `Job` model: id, company, role, job_url (unique), source, work_mode, discovery_date, pipeline_stage
    - Define `ApplicationAttempt` model: id, job_id (FK), applicant_id, apply_type, timestamp, status, failure_reason, login_required, account_created, resume_attached, notes, screenshot_path
    - Define `LearnedFieldAnswer` model: id, applicant_id, field_label_pattern, answer_value, confidence, created_at, last_used
    - Define `SubmissionLedgerEntry` model: id, job_id (FK), job_title, company, apply_type, job_url, timestamp
    - Enforce referential integrity between Job, ApplicationAttempt, and SubmissionLedgerEntry
    - _Requirements: 31.1, 31.2, 31.3, 31.4, 31.5_

  - [x] 3.8 Migrate ledger to DB-backed `SubmissionLedger`
    - Implement DB-backed `SubmissionLedger` class replacing `pw_autofill/ledger.py` JSON-based ledger
    - Implement `contains()`, `record()`, `all_entries()` methods backed by SQLAlchemy
    - Support migration of existing JSON ledger data into DB on first run
    - _Requirements: 15.10, 31.4_

  - [x] 3.9 Implement `field_memory.py` — LearnedFieldMemory
    - Implement `LearnedFieldMemory` class with `lookup()`, `store()`, `all_entries()` methods backed by SQLAlchemy
    - Normalize field labels for consistent matching
    - Support per-applicant answer isolation
    - Store answers for: work authorization, sponsorship, salary, years of experience, preferred name, notice period, location, relocation, veteran/disability self-identification
    - Encrypt sensitive self-identification data at rest via SafetyController
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5_

  - [ ]* 3.10 Write property test for LearnedFieldMemory round-trip
    - **Property 4: Learned Field Memory Round-Trip** — For any (field_label, answer) pair written to LearnedFieldMemory, reading back by the same normalized key SHALL return the original answer
    - **Validates: Requirements 16.6**

  - [x] 3.11 Implement `gate_detector.py` — Account gate detection
    - Extract `detect_account_gate()` logic from `linkedin_pipeline.py` into dedicated module
    - Detect registration fields (Create Password, Confirm Password, Sign Up, Register) vs application fields (Resume, Cover Letter)
    - _Requirements: 15.4_

  - [x] 3.12 Implement `runner.py` — LinkedInWorkflowRunner
    - Implement `WorkflowRunner` protocol for LinkedIn workflow
    - Orchestrate workflow states: DISCOVER_JOB → OPEN_JOB → CHECK_APPLICATION_TYPE → HANDLE_AUTH → START_APPLICATION → FILL_FIELDS → ATTACH_RESUME → PROMPT_FOR_UNKNOWN_FIELD → SAVE_FIELD_MEMORY → REVIEW_BEFORE_SUBMIT → SUBMIT_OR_STOP → RECORD_RESULT → NEXT_JOB
    - Integrate CheckpointManager for resume support
    - Record application outcomes in DB via ApplicationAttempt model
    - Generate reports via ReportEngine, optionally email via EmailService
    - Require user confirmation before submit (supervised automation)
    - _Requirements: 15.1, 15.2, 15.5, 15.6, 15.7, 15.8, 15.9_

  - [x] 3.13 Implement `cli/linkedin_commands.py` — Backward-compatible CLI
    - Create Typer subcommand group for `linkedin`
    - Implement `linkedin run` command with all flags from `global-cli-commands.md`: --applicant, --recon-only, --us-only, --live, --confirm, --no-confirm, --max-submit, --ledger-path, --submit-delay, --max-pages, --max-scan, --max-apply, --headless, --report-dir, --resume, --overrides
    - Map flags to LinkedInConfig and runner invocation
    - Register linkedin subcommand in `cli/app.py`
    - _Requirements: 1.5, 35.5, 35.10_

  - [x] 3.14 Migrate existing tests from `tests/test_linkedin_unit.py`
    - Move `tests/test_linkedin_unit.py` to `workflows/linkedin/tests/test_gap_analysis.py` and `workflows/linkedin/tests/test_gate_detector.py`
    - Update imports to use platform-relative paths
    - Ensure all existing tests pass against migrated code
    - _Requirements: 41.6_

  - [ ]* 3.15 Write property test for SubmissionLedger duplicate prevention
    - **Property 12: Submission Ledger Prevents Duplicates** — For any job_id already recorded, attempting to apply again SHALL be skipped and ledger size SHALL not increase
    - **Validates: Requirements 15.10**

  - [ ]* 3.16 Write unit tests for LinkedIn workflow components
    - Test filler field matching patterns against known ATS structures
    - Test applicant config Pydantic validation and resume parsing
    - Test gate detector with various field combinations
    - Test runner state transitions and checkpoint resume
    - _Requirements: 41.2_

- [x] 4. Checkpoint — Verify LinkedIn migration
  - Ensure all tests pass, ask the user if questions arise. Verify backward compatibility with existing CLI commands documented in `global-cli-commands.md`.

- [x] 5. Phase 3 — Reporting and Persistence
  - [x] 5.1 Implement `core/reporting.py` — ReportEngine
    - Implement `ReportEngine` class with `export_json()`, `generate_markdown()`, `export_markdown()`, `send_report()` methods
    - JSON export with consistent formatting (indented, UTF-8, timestamped filenames)
    - Markdown generation from structured data using configurable templates
    - Write reports to `reports/` using naming convention `{workflow_name}_{timestamp}.{format}`
    - Optional email delivery via EmailService
    - _Requirements: 6.1, 6.2, 6.3, 6.5_

  - [ ]* 5.2 Write property test for Report JSON round-trip
    - **Property 2: Report JSON Round-Trip** — For any report data structure, serializing to JSON via `export_json()` then parsing back SHALL produce equivalent data
    - **Validates: Requirements 6.4**

  - [x] 5.3 Implement `core/email.py` — EmailService
    - Implement `EmailService` class with `send()` method supporting plain text, HTML, and file attachments
    - Resolve SMTP credentials from environment variables via ConfigManager
    - Return RETRYABLE_FAILURE on SMTP connection failure
    - Log each send attempt with recipient, subject, attachment count, and outcome
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5_

  - [x] 5.4 Implement `core/browser.py` — BrowserManager
    - Implement `BrowserManager` class with `create_context()`, `screenshot()`, `start_trace()`, `stop_trace()` methods
    - Support configurable user agent, headless mode, persistent profile directory
    - Persistent browser profiles for session cookie reuse (migrating `.playwright-profile-{applicant}` pattern)
    - Screenshot capture with timestamped filenames to workflow output directory
    - Trace recording for debugging browser automation failures
    - Descriptive error on context launch failure
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

  - [ ]* 5.5 Write unit tests for reporting and email
    - Test ReportEngine JSON serialization, markdown generation, file naming convention
    - Test EmailService with mocked SMTP (send success, connection failure, attachment handling)
    - Test BrowserManager context creation, screenshot path generation
    - _Requirements: 41.2_

- [x] 6. Checkpoint — Verify Phase 3 reporting layer
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Phase 4 — Book Preparation Workflow
  - [x] 7.1 Create `workflows/book_preparation/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `splitter.py`, `metadata.py`, `tests/__init__.py`
    - Define `ProcessedBook` model: id, title, original_filename, split_mode, processing_status, downstream_sync_status
    - Define `BookChunk` model: id, book_id (FK), chunk_index, page_start, page_end, file_path, processing_status
    - Create Alembic migration for book models
    - _Requirements: 32.1, 32.2_

  - [x] 7.2 Implement `splitter.py` — PDF splitting logic
    - Implement `split_by_chapters(pdf_path, output_dir)` using PDF bookmarks/outlines/TOC; returns `list[ChunkInfo]` or `None` if no structure found
    - Implement `split_by_pages(pdf_path, output_dir, chunk_size=50)` as fallback for fixed-size page chunks
    - Define `ChunkInfo` dataclass: index, page_start, page_end, file_path, title
    - Use pypdf/PyMuPDF for PDF manipulation
    - _Requirements: 17.3, 17.4_

  - [x] 7.3 Implement `metadata.py` — Title detection from PDF metadata
    - Implement `detect_title(pdf_path)` reading PDF metadata and falling back to filename
    - _Requirements: 17.1_

  - [x] 7.4 Implement `runner.py` — BookPreparationWorkflowRunner
    - Implement WorkflowRunner protocol: detect new PDFs → extract metadata → create folder → split → generate BookManifest → record in DB
    - Create output folder named after detected book title
    - Generate BookManifest with: title, original filename, split mode, chunk list with page ranges, processing status, downstream sync status
    - _Requirements: 17.1, 17.2, 17.5, 17.7_

  - [x] 7.5 Implement `cli/books_commands.py`
    - Create Typer subcommand group for `books`
    - Implement `books process` command: process all new PDFs in input directory
    - Implement `books status` command: show processing status of all books
    - Register books subcommand in `cli/app.py`
    - _Requirements: 35.5_

  - [ ]* 7.6 Write property test for PDF split round-trip
    - **Property 5: PDF Split Round-Trip** — For any valid multi-page PDF, splitting into chunks then concatenating in page order SHALL produce page content equivalent to the original
    - **Validates: Requirements 17.6**

  - [ ]* 7.7 Write unit tests for book preparation
    - Test chapter-based splitting with bookmarked PDFs
    - Test page-based fallback splitting
    - Test title detection from metadata and filename
    - Test BookManifest serialization
    - _Requirements: 41.2_

- [x] 8. Phase 5 — NotebookLM Automation Scaffolding
  - [x] 8.1 Create `workflows/notebooklm/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `browser_automation.py`, `tests/__init__.py`
    - Define `NotebookGeneration` model: id, book_id (FK), artifact_type (report, audio, infographic, slide_deck), generation_status, output_file_path, notion_sync_status
    - Create Alembic migration for NotebookGeneration model
    - _Requirements: 32.3_

  - [x] 8.2 Implement `browser_automation.py` — NotebookLM Playwright logic
    - Implement upload logic: upload full book and/or individual chunks to NotebookLM notebooks
    - Implement generation triggers: request report, audio overview, infographic, slide deck
    - Implement download logic: export generated artifacts to output directory
    - All browser automation isolated in this single file for brittleness containment
    - _Requirements: 18.1, 18.2, 18.3, 18.5_

  - [x] 8.3 Implement `runner.py` — NotebookLMWorkflowRunner
    - Implement WorkflowRunner protocol: ingest processed books from DB → upload → trigger generation → download → enqueue Notion sync → record
    - Return RETRYABLE_FAILURE with selector details on browser automation failures
    - _Requirements: 18.4, 18.6_

  - [x] 8.4 Implement `cli/notebooklm_commands.py`
    - Create Typer subcommand group for `notebooklm`
    - Register in `cli/app.py`
    - _Requirements: 35.5_

- [x] 9. Phase 6 — Notion Sync Foundations
  - [x] 9.1 Implement `core/notion.py` — NotionPublisher
    - Implement `NotionPublisher` class with `create_page()`, `update_page()`, `create_database_record()`, `upload_file()`, `track_sync()`, `is_synced()`, `set_dry_run()` methods
    - Create parent and child pages with structured content (headings, text blocks, file embeds)
    - Track sync state per item in DB (last synced timestamp, Notion page ID, sync status)
    - Retry with backoff on Notion API rate limit errors via RetryHandler
    - Support dry-run mode: generate and log payloads without sending to Notion
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.6_

  - [x] 9.2 Create `workflows/notion_sync/` package
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `sync_engine.py`, `tests/__init__.py`
    - NotionSyncRequest and NotionSyncState models already defined in core/models.py (Phase 1)
    - _Requirements: 19.1, 19.4_

  - [x] 9.3 Implement `sync_engine.py` — Queue-based sync processing
    - Process NotionSyncQueue entries: read pending requests, call NotionPublisher methods, update sync state
    - Support sync types: create_page, update_page, create_db_record, upload_file
    - Incremental sync: only process changed items based on sync state
    - Record failures in AuditLog and retry via RetryHandler
    - _Requirements: 19.2, 19.3, 19.5, 19.6_

  - [x] 9.4 Implement `runner.py` + `cli/notion_sync_commands.py`
    - Implement WorkflowRunner protocol for Notion Sync
    - Create Typer subcommand group for `notion-sync`
    - Register in `cli/app.py`
    - _Requirements: 35.5_

- [x] 10. Checkpoint — Verify Phases 4-6
  - Ensure all tests pass, ask the user if questions arise.

- [x] 11. Phase 7 — Daily Synthesis Ingestion and Normalization
  - [x] 11.1 Implement `core/source_adapters/` — Base + concrete adapters
    - Define `SourceAdapter` abstract base class with `ingest(config, date_filter)` method returning `list[ActivityModel]`
    - Define `ActivityType` enum: conversation_entry, coding_activity, repo_event, mr_pr_event, jira_activity
    - Define `ActivityModel` dataclass: source, activity_type, content, timestamp, topic, project, dedup_hash
    - Implement concrete adapters: `chatgpt.py`, `kiro.py`, `git.py`, `gitlab.py`, `github.py`, `jira.py`
    - Each adapter returns empty result set and logs warning on connection failure (no workflow abort)
    - _Requirements: 12.1, 12.2, 12.3, 12.4_

  - [ ]* 11.2 Write property test for ActivityModel round-trip
    - **Property 3: ActivityModel Round-Trip** — For any ActivityModel with valid fields, serializing to dict then reconstructing SHALL produce an equivalent entry
    - **Validates: Requirements 12.5**

  - [x] 11.3 Implement `core/summarizer.py` — Dedup, cluster, markdown generation
    - Implement `Summarizer` class with `deduplicate()`, `cluster_by_topic()`, `generate_daily_summary()`, `generate_standup()`, `generate_weekly_summary()` methods
    - Deduplicate by content hash
    - Cluster activities by topic or project
    - Distinguish discussion, implementation, and publication activities
    - Generate markdown with configurable section headings
    - Produce "no activities recorded" summary when input is empty
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5_

  - [ ]* 11.4 Write property tests for deduplication and clustering
    - **Property 9: Activity Deduplication Invariant** — After dedup by content hash, output has no duplicate hashes and output size ≤ input size
    - **Validates: Requirements 11.1**
    - **Property 13: Activity Clustering Correctness** — After clustering by topic, every entry in a group shares the same topic key, and total count across groups equals deduplicated input count
    - **Validates: Requirements 11.2**

  - [x] 11.5 Create `workflows/daily_synthesis/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `ingestion.py`, `normalizer.py`, `composer.py`, `tests/__init__.py`
    - Define `DailySummaryRun` model: id, target_date (unique), run_timestamp, status, adapters_used, adapters_failed, artifact_paths
    - Define `NormalizedActivity` model: id, run_id (FK), source_adapter, activity_type, content, timestamp, topic, project, dedup_hash (unique)
    - Create Alembic migration
    - _Requirements: 33.1, 33.2_

  - [x] 11.6 Implement ingestion, normalizer, and composer
    - `ingestion.py`: Orchestrate SourceAdapter calls with date filter, collect ActivityModel entries, handle adapter failures gracefully
    - `normalizer.py`: Deduplicate and cluster activities using Summarizer
    - `composer.py`: Generate daily summary markdown, standup update, Jira-ready update, knowledge capture summary
    - _Requirements: 20.1, 20.2, 20.3, 20.7_

  - [x] 11.7 Implement `runner.py` — DailySynthesisWorkflowRunner
    - Implement WorkflowRunner protocol: configure → ingest → normalize → compose → publish (Notion) → record
    - Accept target date parameter (default: today) for past date support
    - Support reruns for same date without creating duplicate entries (upsert by date)
    - Degrade gracefully when source adapters fail
    - _Requirements: 20.4, 20.5, 20.6, 20.8_

  - [ ]* 11.8 Write property test for daily synthesis rerun idempotence
    - **Property 16: Daily Synthesis Rerun Idempotence** — Running twice for the same date SHALL not create duplicate DB entries; record count remains the same after second run
    - **Validates: Requirements 20.5**

  - [x] 11.9 Implement `cli/daily_summary_commands.py`
    - Create Typer subcommand group for `daily-summary`
    - Implement `daily-summary run` with optional `--date` argument (default: today)
    - Register in `cli/app.py`
    - _Requirements: 35.5, 35.6_

- [x] 12. Phase 8 — Weekly Review and Meeting-to-Action
  - [x] 12.1 Create `workflows/meeting_to_action/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `extractor.py`, `tests/__init__.py`
    - Define `Meeting` model: id, title, meeting_date, attendees, meeting_type, project, source_path, processing_status
    - Define `MeetingActionItem` model: id, meeting_id (FK), description, owner, deadline, status, follow_up_notes
    - Create Alembic migration
    - _Requirements: 33.3, 33.4_

  - [x] 12.2 Implement `extractor.py` — Action item extraction
    - Define `ActionItem` dataclass: description, owner, deadline, status
    - Define `MeetingExtraction` dataclass: summary, decisions, action_items, blockers, follow_ups
    - Implement `extract_from_transcript(text, metadata)` function
    - Extraction does not fabricate items — count ≤ actionable statements in input
    - _Requirements: 21.1, 21.2_

  - [x] 12.3 Implement meeting `runner.py`
    - Implement WorkflowRunner protocol: ingest → extract → generate → merge (on rerun) → record
    - Support reruns with appended notes, merging new extractions with existing
    - Record action items in DB with owner, deadline, status, meeting reference
    - _Requirements: 21.3, 21.4, 21.5_

  - [ ]* 12.4 Write property test for meeting action item extraction
    - **Property 15: Meeting Action Item Extraction Does Not Fabricate** — Extracted action item count SHALL be ≤ number of actionable statement markers in input
    - **Validates: Requirements 21.6**

  - [x] 12.5 Create `workflows/weekly_review/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `aggregator.py`, `tests/__init__.py`
    - Define `WeeklyReview` model: id, target_week, run_timestamp, status, artifact_paths
    - Create Alembic migration
    - _Requirements: 33.5_

  - [x] 12.6 Implement `aggregator.py` and weekly review `runner.py`
    - `aggregator.py`: Query DB for daily summaries, repo activity, study progress, tasks, meeting notes for target week; group by theme/project
    - `runner.py`: Implement WorkflowRunner protocol: ingest → group → generate (summary, wins, blockers, carryover, priorities, reflection) → publish Notion → optionally email
    - Accept target week parameter (default: current week)
    - Support rerunning, updating existing review rather than creating duplicates
    - _Requirements: 24.1, 24.2, 24.3, 24.4, 24.5, 24.6_

  - [x] 12.7 Implement `cli/meeting_commands.py` + `cli/weekly_review_commands.py`
    - Create Typer subcommand groups for `meeting` and `weekly-review`
    - `weekly-review run` with optional `--week` and `--email` flags
    - Register in `cli/app.py`
    - _Requirements: 35.5, 35.7_

  - [ ]* 12.8 Write unit tests for meeting extraction and weekly aggregation
    - Test action item extraction from various transcript formats
    - Test weekly aggregation grouping logic
    - Test rerun merge behavior for meetings
    - _Requirements: 41.2_

- [x] 13. Checkpoint — Verify Phases 7-8
  - Ensure all tests pass, ask the user if questions arise.

- [x] 14. Phase 9 — Learning Pipeline
  - [x] 14.1 Create `workflows/learning_pipeline/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `study_generator.py`, `progress_tracker.py`, `tests/__init__.py`
    - Define `StudyUnit` model: id, source_type, source_id, unit_type, content_summary, progress_status (default: unread)
    - Define `StudyProgress` model: id, study_unit_id (FK), from_status, to_status, timestamp
    - Create Alembic migration
    - _Requirements: 32.4, 32.5_

  - [x] 14.2 Implement `progress_tracker.py` — Study unit state machine
    - Define valid status transitions: unread→in_progress, in_progress→reviewed, in_progress→skipped, reviewed→mastered, reviewed→revisit_later, revisit_later→in_progress, skipped→in_progress
    - Implement `transition(study_unit, new_status)` that validates the transition, updates the unit, and records a StudyProgress entry with timestamp and previous status
    - Reject invalid transitions (e.g., unread→mastered) leaving status unchanged
    - _Requirements: 22.4, 22.5, 22.6_

  - [ ]* 14.3 Write property test for StudyUnit valid transitions
    - **Property 7: Study Unit Valid Transitions Only** — For any StudyUnit and any sequence of transition attempts, the system SHALL accept only valid transitions and reject all others, leaving status unchanged on rejection
    - **Validates: Requirements 22.6**

  - [x] 14.4 Implement `study_generator.py` and `runner.py`
    - `study_generator.py`: Create StudyUnit records from processed books, chunks, NotebookLM outputs, and manual notes; generate reading plans, quiz questions, flashcard candidates, review checkpoints
    - `runner.py`: Implement WorkflowRunner protocol: ingest → generate study units → generate reading plan → generate quizzes → sync to Notion → track progress
    - _Requirements: 22.1, 22.2, 22.3_

  - [x] 14.5 Implement `cli/learning_commands.py`
    - Create Typer subcommand group for `learning`
    - Register in `cli/app.py`
    - _Requirements: 35.5_

  - [ ]* 14.6 Write unit tests for learning pipeline
    - Test study unit generation from various source types
    - Test progress tracker valid and invalid transitions
    - Test reading plan ordering
    - _Requirements: 41.2, 41.5_

- [x] 15. Phase 10 — Job Search OS and Interview Prep
  - [x] 15.1 Create `workflows/job_search_os/` package
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `pipeline_tracker.py`, `deduplicator.py`, `tests/__init__.py`
    - Job and ApplicationAttempt models already defined in LinkedIn models (Phase 2) — import and extend as needed
    - _Requirements: 31.1, 31.2_

  - [x] 15.2 Implement `pipeline_tracker.py` — Pipeline stage state machine
    - Define valid PipelineStage transitions: saved→shortlisted, shortlisted→applied, applied→recruiter_contact, applied→rejected, recruiter_contact→interview_scheduled, recruiter_contact→rejected, interview_scheduled→interviewing, interviewing→rejected, interviewing→offer, offer→declined, offer→archived, rejected→archived, declined→archived, saved→archived, shortlisted→archived
    - Implement `transition(job, new_stage)` that validates, updates, and records transition with timestamp and previous stage
    - Reject invalid transitions leaving stage unchanged
    - _Requirements: 23.2, 23.6, 23.7_

  - [ ]* 15.3 Write property test for PipelineStage valid transitions
    - **Property 8: Pipeline Stage Valid Transitions Only** — For any job and any sequence of stage transition attempts, the system SHALL accept only valid transitions and reject all others
    - **Validates: Requirements 23.7**

  - [x] 15.4 Implement `deduplicator.py` — Job deduplication
    - Deduplicate jobs by `(company_normalized, role_normalized, url_domain)`
    - Link records to LinkedIn Workflow application results by matching job URL
    - _Requirements: 23.3_

  - [ ]* 15.5 Write property test for job deduplication
    - **Property 10: Job Deduplication Invariant** — After dedup, output has no two jobs with the same dedup key, and output size ≤ input size
    - **Validates: Requirements 23.3**

  - [x] 15.6 Implement job search `runner.py`
    - Implement WorkflowRunner protocol: ingest → deduplicate → track pipeline stages → maintain follow-up queue → sync to Notion
    - _Requirements: 23.1, 23.4, 23.5_

  - [x] 15.7 Create `workflows/interview_prep/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `generator.py`, `tests/__init__.py`
    - Define `InterviewPrep` model: id, job_id (FK), artifact_type, generated_at, file_path, notion_sync_status
    - Create Alembic migration
    - _Requirements: 34.2_

  - [x] 15.8 Implement `generator.py` and interview prep `runner.py`
    - `generator.py`: Generate prep brief, topic areas, STAR story shortlist, technical checklist, mock prompts, cheat sheet, follow-up templates from job description, recruiter notes, company notes, resume, prior feedback
    - `runner.py`: Implement WorkflowRunner protocol: ingest from DB (linked to Job_Search_OS) → generate → sync to Notion → record
    - _Requirements: 26.1, 26.2, 26.3, 26.4, 26.5_

  - [x] 15.9 Implement `cli/job_search_commands.py` + `cli/interview_prep_commands.py`
    - Create Typer subcommand groups for `job-search` and `interview-prep`
    - Register in `cli/app.py`
    - _Requirements: 35.5_

  - [ ]* 15.10 Write unit tests for job search and interview prep
    - Test pipeline stage transitions (valid and invalid)
    - Test job deduplication with various URL formats
    - Test interview prep artifact generation
    - _Requirements: 41.2, 41.5_

- [x] 16. Checkpoint — Verify Phases 9-10
  - Ensure all tests pass, ask the user if questions arise.

- [x] 17. Phase 11 — Content Capture and Personal Command Center
  - [x] 17.1 Create `workflows/content_capture/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `classifier.py`, `tests/__init__.py`
    - Define `ContentCapture` model: id, source_type, topic, classification, content_hash (unique), notion_page_id, created_at
    - Create Alembic migration
    - _Requirements: 34.1_

  - [x] 17.2 Implement `classifier.py` and content capture `runner.py`
    - `classifier.py`: Classify items by type (knowledge-base entry, post draft, mentoring note, prompt library item, study card, reusable technical explanation) and topic
    - `runner.py`: Implement WorkflowRunner protocol: ingest → classify → deduplicate by content hash → structure → sync to Notion with tags → record
    - Skip duplicates with log message, no error
    - _Requirements: 25.1, 25.2, 25.3, 25.4, 25.5, 25.6_

  - [ ]* 17.3 Write property test for content hash deduplication
    - **Property 11: Content Hash Deduplication Invariant** — After dedup by content hash, output has no two entries with the same hash, and duplicates are logged and skipped without error
    - **Validates: Requirements 25.5, 25.6**

  - [x] 17.4 Create `workflows/command_center/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `aggregator.py`, `tests/__init__.py`
    - Define `CommandCenterOutput` model: id, target_date, generated_at, notion_page_id, email_status
    - Create Alembic migration
    - _Requirements: 34.5_

  - [x] 17.5 Implement `aggregator.py` and command center `runner.py`
    - `aggregator.py`: Query DB for open tasks, calendar items, study status (Learning_Pipeline), job pipeline status (Job_Search_OS), reminders, unfinished work (Weekly_Review) — imports zero workflow modules
    - `runner.py`: Implement WorkflowRunner protocol: aggregate → prioritize → compose → publish Notion (upsert by date) → optionally email
    - Support regeneration throughout the day, updating existing Notion page
    - Show "No data available" for sections where producer workflow hasn't run
    - _Requirements: 29.1, 29.2, 29.3, 29.4, 29.5_

  - [x] 17.6 Implement `cli/content_capture_commands.py` + `cli/command_center_commands.py`
    - Create Typer subcommand groups for `content-capture` and `command-center`
    - `command-center generate` with optional `--email` flag
    - Register in `cli/app.py`
    - _Requirements: 35.5_

- [x] 18. Phase 12 — Notion Maintenance
  - [x] 18.1 Create `workflows/notion_maintenance/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `inspector.py`, `fixer.py`, `tests/__init__.py`
    - Define `NotionMaintenanceRun` model: id, run_timestamp, mode (dry-run/live), issues_detected, actions_applied, summary_report_path
    - Create Alembic migration
    - _Requirements: 34.4_

  - [x] 18.2 Implement `inspector.py` and `fixer.py`
    - `inspector.py`: Scan configured Notion pages/databases for stale, duplicate, incomplete, and structurally inconsistent entries
    - `fixer.py`: Apply deduplication, status updates, archival, missing property repair, template appending
    - Inspection and planning phases run identically in both dry-run and live mode
    - _Requirements: 28.1, 28.2_

  - [x] 18.3 Implement notion maintenance `runner.py`
    - Implement WorkflowRunner protocol: inspect → plan → execute (or log-only in dry-run) → report → audit
    - Default to dry-run mode
    - Generate maintenance summaries listing all detected issues and actions taken
    - Record all actions in AuditLog
    - _Requirements: 28.3, 28.4, 28.5_

  - [ ]* 18.4 Write property test for dry-run detection equivalence
    - **Property 17: Notion Maintenance Dry-Run Detection Equivalence** — Running inspection in dry-run mode SHALL produce the same issue detection report as live mode; detected issues list SHALL be identical regardless of mode
    - **Validates: Requirements 28.6**

  - [x] 18.5 Implement `cli/notion_maintenance_commands.py`
    - Create Typer subcommand group for `notion-maintenance`
    - `notion-maintenance run` with `--dry-run` flag (default: enabled) and `--live` flag
    - Register in `cli/app.py`
    - _Requirements: 35.5, 35.8_

- [x] 19. Checkpoint — Verify Phases 11-12
  - Ensure all tests pass, ask the user if questions arise.

- [x] 20. Phase 13 — Environment / Bootstrap Workflow
  - [x] 20.1 Create `workflows/bootstrap/` package and DB models
    - Create package structure: `__init__.py`, `models.py`, `runner.py`, `setup_executor.py`, `tests/__init__.py`
    - Define `BootstrapRun` model: id, profile_name, target_env, run_timestamp, steps_completed, steps_failed, report_path
    - Create Alembic migration
    - _Requirements: 34.3_

  - [x] 20.2 Implement `setup_executor.py` and bootstrap `runner.py`
    - `setup_executor.py`: Execute setup steps: clone repos, create folder structure, generate starter files, init directories, create `.env.example`, install/document dependencies
    - `runner.py`: Implement WorkflowRunner protocol: load profile → execute steps → handle failures (continue, record PARTIAL_SUCCESS) → generate report → record
    - Support multiple setup profiles selectable by name
    - Never overwrite existing files/directories unless `--force` flag is set
    - Each step independently checkpointed
    - _Requirements: 27.1, 27.2, 27.3, 27.4, 27.5, 27.6_

  - [x] 20.3 Implement `cli/bootstrap_commands.py`
    - Create Typer subcommand group for `bootstrap`
    - `bootstrap run --profile <name>` with optional `--force` flag
    - Register in `cli/app.py`
    - _Requirements: 35.5_

- [x] 21. Phase 14 — Hardening, Provider Adapters, and Final Integration
  - [x] 21.1 Implement `core/provider_adapters/` — Shared external service adapters
    - Define `ProviderAdapter` abstract base class with `authenticate()`, `execute_request()`, `handle_rate_limit()` methods
    - Implement concrete adapters: `github.py`, `gitlab.py`, `jira.py`, `notion.py`
    - Resolve authentication credentials from environment variables via ConfigManager
    - Wait for retry-after period on rate limit responses
    - Return FAILED status with service name and auth error on authentication failure
    - _Requirements: 13.1, 13.2, 13.3, 13.4, 13.5_

  - [x] 21.2 Add checkpoint-based resumability to all workflows
    - Integrate CheckpointManager into all workflow runners
    - Record progress checkpoints at each significant step
    - Detect last completed checkpoint on restart and resume from next step
    - Log resume point and number of steps remaining
    - Warn user if input data changed since last checkpoint, offer restart or continue
    - _Requirements: 36.1, 36.2, 36.3, 36.4, 36.5_

  - [x] 21.3 Add encryption for sensitive data
    - Encrypt veteran/disability status, gate passwords, and other sensitive self-identification data at rest in DB
    - Integrate SafetyController encryption into LearnedFieldMemory and ApplicantConfig
    - _Requirements: 39.4_

  - [x] 21.4 Comprehensive error handling audit
    - Verify all workflows use standard WorkflowStatus enum for step outcomes
    - Verify non-critical step failures result in PARTIAL_SUCCESS (not abort)
    - Verify structured failure handling for: browser timeouts, selector changes, API failures, missing config, network errors, file system errors
    - Verify all errors recorded in AuditLog with: error type, message, stack trace, workflow name, step name, timestamp
    - Verify no bare `except:` clauses, all exceptions are specific types with descriptive messages
    - _Requirements: 40.1, 40.2, 40.3, 40.4, 40.5, 43.5_

  - [x] 21.5 Enforce workflow modularity and cross-workflow isolation
    - Verify no workflow imports modules from another workflow's package
    - Verify all cross-workflow data flow goes through the Database
    - Verify producer/consumer relationships: Daily Synthesis → Weekly Review → Command Center, Book Preparation → NotebookLM → Learning Pipeline, LinkedIn → Job Search OS → Interview Prep, All → Notion Sync
    - _Requirements: 37.3, 37.4, 38.1, 38.2, 38.3, 38.4, 38.5, 38.6_

  - [x] 21.6 Code quality and non-functional requirements audit
    - Verify type hints on all function signatures and class attributes
    - Verify structured logging (not print statements) for all operational output
    - Verify no module exceeds 500 lines without decomposition
    - Verify each workflow runner delegates to focused helper functions
    - _Requirements: 43.1, 43.2, 43.3, 43.4, 43.6_

  - [x] 21.7 Update `global-cli-commands.md` with all new platform commands
    - Document all `autoplatform` CLI commands with: command, context (LOCAL), purpose, flags, preconditions, expected result
    - Include: platform init/status/report/run-all-pending, linkedin run, books process/status, notebooklm, notion-sync, daily-summary run, meeting, learning, job-search, weekly-review run, content-capture, interview-prep, bootstrap run, notion-maintenance run, command-center generate
    - _Requirements: 35.10_

  - [ ]* 21.8 Write integration tests across producer/consumer chains
    - Test Daily Synthesis → Weekly Review data flow
    - Test Book Preparation → NotebookLM → Learning Pipeline chain
    - Test LinkedIn → Job Search OS → Interview Prep chain
    - Test workflow → Notion Sync Queue → Notion Sync processing
    - _Requirements: 41.2_

- [x] 22. Final Checkpoint — Full platform verification
  - Ensure all tests pass, ask the user if questions arise. Verify all 43 requirements are covered, all 24 database tables are created, and all 18 correctness properties have corresponding tests.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation between phases
- Property tests validate the 18 universal correctness properties from the design document
- Unit tests validate specific examples, edge cases, and error conditions
- The LinkedIn migration (Phase 2) preserves backward compatibility with all existing `pw_autofill/` CLI commands
- All cross-workflow communication goes through the database — no direct workflow imports
- Phases are ordered by the design document's priority: shared infrastructure first, then LinkedIn migration, then progressively less critical workflows
