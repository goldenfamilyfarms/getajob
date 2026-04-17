# Requirements Document

## Introduction

The getajob project has five directories with overlapping LinkedIn job automation logic: `autofill/` (Selenium, legacy), `autofill_pw/` (Playwright MCP, primary), `pw_autofill/` (standalone async Playwright, fork), `automation_platform/workflows/linkedin/` (async Playwright + SQLAlchemy, platform-integrated), and `automation_platform/workflows/job_search_os/` (pipeline tracker, DB-only). These systems are disconnected — `autofill_pw/` writes JSON but never to the DB, `automation_platform/workflows/linkedin/` has DB models but duplicates form-filling logic, and `job_search_os/` tracks pipeline stages from a DB that `autofill_pw/` never populates. Core types (`ApplicantConfig`, `FillResult`, `FillReport`), field matching, retry logic, and dropdown matching are each defined 3–4 times across the codebase.

This feature consolidates the shared logic into a single canonical location (`automation_platform/core/`), bridges `autofill_pw/` to the DB so `job_search_os/` can track jobs from both pipelines, and archives the legacy/forked modules — all while preserving `autofill_pw/`'s ability to run standalone without a DB connection.

## Glossary

- **Shared_Models_Layer**: The canonical module (`automation_platform/core/shared_models.py`) that defines `ApplicantConfig`, `FillResult`, `FillReport`, `FieldDescriptor`, and related types used by all pipelines.
- **Autofill_PW**: The Playwright MCP-based job application package (`autofill_pw/`) used for interactive Kiro-driven development and testing.
- **Async_Pipeline**: The headless async Playwright pipeline (`automation_platform/workflows/linkedin/`) used for autonomous mass-apply.
- **Job_Search_OS**: The pipeline tracker (`automation_platform/workflows/job_search_os/`) that tracks job stages from `saved` through `applied` to `archived`.
- **DB_Bridge**: An optional integration layer that writes `Job` and `ApplicationAttempt` records to the database when Autofill_PW discovers and processes jobs.
- **Pipeline_Stage**: One of the states in the Job_Search_OS state machine: `saved`, `shortlisted`, `applied`, `recruiter_contact`, `interview_scheduled`, `interviewing`, `rejected`, `offer`, `declined`, `archived`.
- **Processing_Status**: One of the Autofill_PW job statuses: `pending`, `direct_apply_completed`, `direct_apply_failed`, `sign_in_required`, `account_creation_required`, `unknown`, `no_apply_button`, `timeout`.
- **Status_Mapper**: A module that maps Autofill_PW Processing_Status values to Job_Search_OS Pipeline_Stage values.
- **Field_Matcher**: The module that maps form field labels to applicant config values using keyword substring matching and custom answer regex resolution.
- **Dedup_Key**: A composite key of (normalized_company, normalized_role, url_domain) used by Job_Search_OS for cross-pipeline deduplication.
- **Scrape_Dedup**: The simple `job_id`-based deduplication used within a single Autofill_PW scrape run.
- **Config_Loader**: The function that reads applicant configuration from JSON files and returns a canonical `ApplicantConfig` instance.
- **Retry_Handler**: The generic retry wrapper with exponential backoff used for transient error recovery.
- **Legacy_Module**: The Selenium-based `autofill/` package, superseded by Autofill_PW.
- **Forked_Module**: The standalone async Playwright `pw_autofill/` package, whose logic was copied into Async_Pipeline.

## Requirements

### Requirement 1: Unified ApplicantConfig Model

**User Story:** As a developer, I want a single canonical `ApplicantConfig` definition, so that all pipelines share the same applicant data structure and field changes propagate everywhere.

#### Acceptance Criteria

1. THE Shared_Models_Layer SHALL define a single `ApplicantConfig` class containing all fields from the existing four definitions: `first_name`, `last_name`, `email`, `phone`, `resume_path`, `location`, `country`, `linkedin`, `github`, `current_company`, `current_title`, `gate_email`, `gate_password`, `address_line1`, `city`, `state`, `postal_code`, `how_did_you_hear`, `dropdown_answers`, `extra_answers`, `custom_answers`, `retry_max`, `retry_backoff`, `timeout`, and `log_level`.
2. WHEN Autofill_PW imports `ApplicantConfig`, THE Autofill_PW package SHALL import the class from the Shared_Models_Layer instead of defining its own.
3. WHEN the Async_Pipeline imports `ApplicantConfig`, THE Async_Pipeline SHALL import the class from the Shared_Models_Layer instead of defining its own.
4. THE Shared_Models_Layer SHALL use optional fields with default values for attributes not required by all pipelines, so that each pipeline only provides the fields relevant to its operation.
5. FOR ALL valid `ApplicantConfig` instances, serializing to JSON then deserializing SHALL produce an equivalent `ApplicantConfig` object (round-trip property).

### Requirement 2: Unified FillResult and FillReport Models

**User Story:** As a developer, I want a single canonical definition for fill results and reports, so that application outcomes are represented consistently across pipelines.

#### Acceptance Criteria

1. THE Shared_Models_Layer SHALL define canonical `FillResult`, `FillReport`, `FieldDescriptor`, `BatchSummary`, and `FillAction` classes.
2. THE canonical `FillResult` SHALL include the fields: `field_name`, `status`, `value_intended`, `value_actual`, `ref_used`, `error`, `attempts`, and `source`.
3. THE canonical `FillReport` SHALL include the fields: `job_url`, `job_title`, `timestamp`, `config_path`, and `results`, with computed properties for `succeeded`, `failed`, `manual_attention`, `skipped`, `unmatched`, and `learned` result subsets.
4. WHEN Autofill_PW references `FillResult`, `FillReport`, `FieldDescriptor`, `BatchSummary`, or `FillAction`, THE Autofill_PW package SHALL import these classes from the Shared_Models_Layer.
5. WHEN the Async_Pipeline references fill result types, THE Async_Pipeline SHALL import these classes from the Shared_Models_Layer.

### Requirement 3: DB Bridge for Autofill_PW Job Discovery

**User Story:** As a user, I want jobs discovered by Autofill_PW to appear in the database, so that Job_Search_OS can track them alongside jobs from the Async_Pipeline.

#### Acceptance Criteria

1. WHEN Autofill_PW discovers jobs via `scrape_linkedin_search`, THE DB_Bridge SHALL write a `Job` record to the database for each discovered job with `company`, `role`, `job_url`, `source` set to `"linkedin"`, and `pipeline_stage` set to `"saved"`.
2. WHEN Autofill_PW processes a job (classify, fill, or report), THE DB_Bridge SHALL write an `ApplicationAttempt` record to the database with the `job_id`, `applicant_id`, `apply_type`, `status`, and relevant metadata.
3. THE DB_Bridge SHALL use the existing `Job` model from `automation_platform/workflows/linkedin/models.py` as the single source of truth for job records.
4. IF a `Job` record with the same `job_url` already exists in the database, THEN THE DB_Bridge SHALL skip insertion and return the existing record instead of creating a duplicate.

### Requirement 4: Optional DB Integration in Autofill_PW

**User Story:** As a developer, I want Autofill_PW to work without a database connection, so that I can use it standalone for interactive testing without requiring infrastructure setup.

#### Acceptance Criteria

1. THE Autofill_PW package SHALL continue to function for job discovery, classification, form filling, and report generation when no database connection is available.
2. IF no database connection is configured, THEN THE DB_Bridge SHALL log a warning at startup and skip all database write operations without raising exceptions.
3. IF a database connection is configured but becomes unavailable during operation, THEN THE DB_Bridge SHALL log the error and continue processing without interrupting the Autofill_PW workflow.
4. WHEN a database connection is available, THE DB_Bridge SHALL write `Job` and `ApplicationAttempt` records as specified in Requirement 3.

### Requirement 5: Status-to-Stage Mapping

**User Story:** As a user, I want Autofill_PW processing outcomes to map to Job_Search_OS pipeline stages, so that the pipeline tracker reflects the actual state of each application.

#### Acceptance Criteria

1. THE Status_Mapper SHALL map `direct_apply_completed` to Pipeline_Stage `applied`.
2. THE Status_Mapper SHALL map `direct_apply_failed` to Pipeline_Stage `saved`.
3. THE Status_Mapper SHALL map `sign_in_required` to Pipeline_Stage `saved`.
4. THE Status_Mapper SHALL map `account_creation_required` to Pipeline_Stage `saved`.
5. THE Status_Mapper SHALL map `no_apply_button` to Pipeline_Stage `saved`.
6. THE Status_Mapper SHALL map `timeout` to Pipeline_Stage `saved`.
7. THE Status_Mapper SHALL map `pending` to Pipeline_Stage `saved`.
8. WHEN the DB_Bridge writes a `Job` record, THE DB_Bridge SHALL set the `pipeline_stage` field using the Status_Mapper output for the corresponding Processing_Status.
9. IF a Processing_Status value is not recognized by the Status_Mapper, THEN THE Status_Mapper SHALL return Pipeline_Stage `saved` as the default.

### Requirement 6: Shared Field Matching Module

**User Story:** As a developer, I want a single field matching implementation, so that form field label-to-config-value mapping is consistent and maintained in one place.

#### Acceptance Criteria

1. THE Field_Matcher SHALL be defined in a shared module importable by both Autofill_PW and the Async_Pipeline.
2. THE Field_Matcher SHALL implement standard field mapping using case-insensitive substring matching against a keyword-to-attribute map with longest-match-wins disambiguation.
3. THE Field_Matcher SHALL implement custom answer resolution using case-insensitive regex matching against the `custom_answers` dictionary from the active `ApplicantConfig`.
4. THE Field_Matcher SHALL try standard mapping first, then fall back to custom answer regex resolution, returning a `(value, source)` tuple where `source` is `"standard"`, `"custom"`, or `"unmatched"`.
5. WHEN Autofill_PW matches form fields, THE Autofill_PW package SHALL import the Field_Matcher from the shared module.
6. WHEN the Async_Pipeline matches form fields, THE Async_Pipeline SHALL import the Field_Matcher from the shared module.

### Requirement 7: Cross-Pipeline Deduplication

**User Story:** As a user, I want jobs from both pipelines to be deduplicated, so that the same job posting is not tracked twice in the database.

#### Acceptance Criteria

1. THE Job_Search_OS deduplicator SHALL use the Dedup_Key (normalized_company, normalized_role, url_domain) as the canonical cross-pipeline deduplication strategy.
2. WHEN Autofill_PW discovers jobs within a single scrape run, THE Autofill_PW package SHALL use Scrape_Dedup (`job_id`-based) for within-run deduplication.
3. WHEN the DB_Bridge writes a `Job` record, THE DB_Bridge SHALL rely on the `job_url` unique constraint on the `Job` table to prevent cross-pipeline duplicates at the database level.
4. THE Job_Search_OS deduplicator SHALL remain the authoritative module for semantic deduplication (company+role+domain) across all pipelines.

### Requirement 8: Unified Config Loader

**User Story:** As a developer, I want a single config loading function, so that both pipelines parse applicant configuration files the same way.

#### Acceptance Criteria

1. THE Config_Loader SHALL be defined in the Shared_Models_Layer and return a canonical `ApplicantConfig` instance.
2. THE Config_Loader SHALL support loading from JSON files with required field validation for `first_name`, `last_name`, `email`, `phone`, and `resume_path`.
3. THE Config_Loader SHALL resolve `resume_path` relative to the config file directory when the path is not absolute.
4. THE Config_Loader SHALL ignore unknown keys in the JSON file, passing only recognized fields to the `ApplicantConfig` constructor.
5. IF a required field is missing or empty, THEN THE Config_Loader SHALL raise a descriptive error identifying the missing fields.
6. WHEN Autofill_PW loads applicant configuration, THE Autofill_PW package SHALL use the shared Config_Loader.
7. WHEN the Async_Pipeline loads applicant configuration, THE Async_Pipeline SHALL use the shared Config_Loader.

### Requirement 9: Shared Retry Logic

**User Story:** As a developer, I want a single retry implementation, so that transient error recovery is consistent and maintained in one place.

#### Acceptance Criteria

1. THE Retry_Handler in `automation_platform/core/retry.py` SHALL remain the canonical retry implementation for the platform.
2. THE Retry_Handler SHALL support both synchronous and asynchronous retry execution.
3. THE synchronous retry wrapper SHALL implement exponential backoff with configurable `max_attempts`, `backoff` base, and `retryable` exception types.
4. WHEN Autofill_PW retries transient operations, THE Autofill_PW package SHALL import the synchronous retry wrapper from the shared Retry_Handler module.
5. WHEN the Async_Pipeline retries transient operations, THE Async_Pipeline SHALL use the existing async `RetryHandler` class from the shared module.

### Requirement 10: Legacy and Forked Module Archival

**User Story:** As a developer, I want legacy and forked modules clearly marked as deprecated, so that contributors know which code is canonical and which is superseded.

#### Acceptance Criteria

1. THE Legacy_Module (`autofill/`) SHALL contain a deprecation notice in its `__init__.py` file stating that the module is superseded by Autofill_PW and the Shared_Models_Layer.
2. THE Forked_Module (`pw_autofill/`) SHALL contain a deprecation notice in its `__init__.py` or top-level README stating that its logic has been consolidated into the Async_Pipeline and the Shared_Models_Layer.
3. THE deprecation notices SHALL reference the canonical replacement modules by their import paths.
4. THE Legacy_Module and Forked_Module SHALL remain in the repository without deletion.

### Requirement 11: Existing Test Preservation

**User Story:** As a developer, I want all 467 existing Autofill_PW tests to continue passing after consolidation, so that the refactoring does not introduce regressions.

#### Acceptance Criteria

1. WHEN the consolidation is complete, THE Autofill_PW test suite SHALL pass with zero test failures.
2. IF a test imports a type that has moved to the Shared_Models_Layer, THEN THE test SHALL be updated to import from the new location or use a re-export from the original module.
3. THE Autofill_PW package SHALL provide re-exports in its existing module paths (`autofill_pw/config.py`, `autofill_pw/models.py`, `autofill_pw/matcher.py`, `autofill_pw/retry.py`) so that external consumers and tests continue to work without import path changes.

### Requirement 12: Async Pipeline Preservation

**User Story:** As a developer, I want the Async_Pipeline to continue functioning after consolidation, so that the autonomous mass-apply workflow is not disrupted.

#### Acceptance Criteria

1. WHEN the consolidation is complete, THE Async_Pipeline SHALL import shared types from the Shared_Models_Layer without errors.
2. THE Async_Pipeline's existing DB integration with `Job`, `ApplicationAttempt`, and `SubmissionLedgerEntry` models SHALL continue to function.
3. THE Async_Pipeline's form filling, field matching, and retry logic SHALL produce the same behavior after switching to shared module imports.

### Requirement 13: Job_Search_OS Cross-Pipeline Visibility

**User Story:** As a user, I want Job_Search_OS to display jobs from both Autofill_PW and the Async_Pipeline, so that I have a unified view of my entire job search.

#### Acceptance Criteria

1. WHEN Job_Search_OS queries the database for jobs, THE Job_Search_OS pipeline tracker SHALL return jobs written by both Autofill_PW (via the DB_Bridge) and the Async_Pipeline.
2. THE `Job` records written by the DB_Bridge SHALL include a `source` field value of `"linkedin"` to match the convention used by the Async_Pipeline.
3. WHEN Job_Search_OS transitions a job's Pipeline_Stage, THE pipeline tracker SHALL enforce the same state machine transitions regardless of which pipeline created the job record.
