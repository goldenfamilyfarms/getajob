# Implementation Plan: LinkedIn Consolidation

## Overview

Consolidate duplicated LinkedIn job automation logic into a single canonical shared layer at `automation_platform/core/`, bridge `autofill_pw/` to the database, and archive legacy modules — all while preserving backward compatibility via re-export shims so the existing 467 `autofill_pw` tests continue to pass.

Build order: shared layer first (no dependencies) → re-export shims (tests keep passing) → sync retry + field matcher → DB bridge + status mapper → wire into cli.py → deprecation notices last.

## Tasks

- [x] 1. Create shared models layer
  - [x] 1.1 Create `automation_platform/core/shared_models.py` with canonical types and config loader
    - Define `ApplicantConfig` dataclass with all 24+ fields (superset of `autofill_pw/config.py` and `automation_platform/workflows/linkedin/applicant.py`)
    - Define `VALID_STATUSES`, `FieldDescriptor`, `FillResult`, `FillReport` (with computed properties), `BatchSummary`, `FillAction`
    - Define `REQUIRED_FIELDS`, `load_config`, `serialize_config`, `deserialize_config`, `update_config_custom_answer`
    - Use plain `@dataclass` (no Pydantic, no SQLAlchemy dependency)
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6_

  - [ ]* 1.2 Write property test: ApplicantConfig serialization round-trip
    - **Property 1: ApplicantConfig serialization round-trip**
    - **Validates: Requirements 1.5**

  - [ ]* 1.3 Write property test: FillReport computed properties partition results by status
    - **Property 2: FillReport computed properties partition results by status**
    - **Validates: Requirements 2.3**

  - [ ]* 1.4 Write property test: Config loader accepts valid JSON and ignores unknown keys
    - **Property 7: Config loader accepts valid JSON and ignores unknown keys**
    - **Validates: Requirements 8.2, 8.4**

  - [ ]* 1.5 Write property test: Config loader rejects missing required fields
    - **Property 8: Config loader rejects missing required fields**
    - **Validates: Requirements 8.5**

  - [ ]* 1.6 Write property test: Config loader resolves relative resume_path
    - **Property 9: Config loader resolves relative resume_path**
    - **Validates: Requirements 8.3**

- [x] 2. Create re-export shims for backward compatibility
  - [x] 2.1 Replace `autofill_pw/config.py` with re-exports from `automation_platform.core.shared_models`
    - Re-export `ApplicantConfig`, `REQUIRED_FIELDS`, `load_config`, `serialize_config`, `deserialize_config`, `update_config_custom_answer`
    - Preserve `__all__` for explicit public API
    - _Requirements: 1.2, 8.6, 11.3_

  - [x] 2.2 Replace `autofill_pw/models.py` with re-exports from `automation_platform.core.shared_models`
    - Re-export `VALID_STATUSES`, `FieldDescriptor`, `FillResult`, `FillReport`, `BatchSummary`, `FillAction`
    - Preserve `__all__` for explicit public API
    - _Requirements: 2.4, 11.3_

  - [ ]* 2.3 Write unit tests verifying re-export identity
    - Verify `autofill_pw.config.ApplicantConfig is automation_platform.core.shared_models.ApplicantConfig` (and all other re-exported symbols)
    - _Requirements: 11.3_

- [x] 3. Checkpoint — Verify all existing autofill_pw tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Create shared field matcher
  - [x] 4.1 Create `automation_platform/core/field_matcher.py` with shared field matching logic
    - Move `STANDARD_FIELD_MAP`, `match_standard_field`, `resolve_custom_answer`, `match_field` from `autofill_pw/matcher.py`
    - Import `ApplicantConfig` and `FieldDescriptor` from `automation_platform.core.shared_models`
    - _Requirements: 6.1, 6.2, 6.3, 6.4_

  - [x] 4.2 Replace `autofill_pw/matcher.py` with re-exports from `automation_platform.core.field_matcher`
    - Re-export `STANDARD_FIELD_MAP`, `match_standard_field`, `resolve_custom_answer`, `match_field`
    - _Requirements: 6.5, 11.3_

  - [ ]* 4.3 Write property test: Field matcher longest-match-wins disambiguation
    - **Property 5: Field matcher longest-match-wins disambiguation**
    - **Validates: Requirements 6.2**

  - [ ]* 4.4 Write property test: Field matcher fallback chain returns correct source
    - **Property 6: Field matcher fallback chain returns correct source**
    - **Validates: Requirements 6.3, 6.4**

- [x] 5. Add sync retry to shared retry module
  - [x] 5.1 Add `ElementNotFoundError` and synchronous `with_retry` to `automation_platform/core/retry.py`
    - Add `ElementNotFoundError` exception class
    - Add synchronous `with_retry(fn, max_attempts, backoff, retryable)` matching the `autofill_pw/retry.py` interface
    - Preserve existing async `RetryHandler`, `WorkflowStatus`, `StepResult` unchanged
    - _Requirements: 9.1, 9.2, 9.3_

  - [x] 5.2 Replace `autofill_pw/retry.py` with re-exports from `automation_platform.core.retry`
    - Re-export `ElementNotFoundError`, `with_retry`
    - _Requirements: 9.4, 11.3_

  - [ ]* 5.3 Write property test: Sync retry respects max_attempts and retries on retryable exceptions
    - **Property 10: Sync retry respects max_attempts and retries on retryable exceptions**
    - **Validates: Requirements 9.3**

- [x] 6. Checkpoint — Verify all existing autofill_pw tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Create status mapper and DB bridge
  - [x] 7.1 Create `automation_platform/core/status_mapper.py` with status-to-stage mapping
    - Define `STATUS_TO_STAGE` dictionary and `map_status_to_stage` function
    - Default unrecognized statuses to `"saved"`
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.9_

  - [ ]* 7.2 Write property test: Unrecognized status defaults to "saved"
    - **Property 4: Unrecognized status defaults to "saved"**
    - **Validates: Requirements 5.9**

  - [ ]* 7.3 Write unit tests for known status mappings
    - Test each of the 8 known status-to-stage mappings
    - _Requirements: 5.1–5.7_

  - [x] 7.4 Create `autofill_pw/db_bridge.py` with optional DB integration
    - Implement `DBBridge` class with conditional SQLAlchemy import
    - Implement `upsert_job(company, role, job_url, source, pipeline_stage)` — insert or return existing `Job`
    - Implement `record_attempt(job_id, applicant_id, apply_type, status, **metadata)` — write `ApplicationAttempt`
    - All methods are no-ops when DB is unavailable (return `None`, log warning)
    - Use `Job` and `ApplicationAttempt` models from `automation_platform/workflows/linkedin/models.py`
    - Use `map_status_to_stage` from `automation_platform/core/status_mapper` to set `pipeline_stage`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 4.1, 4.2, 4.3, 4.4, 5.8, 7.3, 13.2_

  - [ ]* 7.5 Write property test: DB Bridge upsert idempotence
    - **Property 3: DB Bridge upsert idempotence**
    - **Validates: Requirements 3.4, 7.3**

  - [ ]* 7.6 Write unit tests for DB Bridge no-DB mode
    - Instantiate `DBBridge` without a DB, call all methods, verify no exceptions and `None` returns
    - _Requirements: 4.1, 4.2_

- [x] 8. Wire DB bridge into autofill_pw CLI
  - [x] 8.1 Update `autofill_pw/cli.py` `run_discovery` to use DB bridge
    - Initialize `DBBridge` at the start of `run_discovery`
    - Call `bridge.upsert_job()` for each discovered job after scraping
    - Call `bridge.record_attempt()` after each job is classified/processed
    - Close bridge at the end of the run
    - _Requirements: 3.1, 3.2, 5.8, 13.1_

  - [ ]* 8.2 Write unit tests for DB bridge integration in run_discovery
    - Test that `upsert_job` and `record_attempt` are called with correct arguments
    - Test that discovery continues normally when DB is unavailable
    - _Requirements: 3.1, 3.2, 4.1_

- [x] 9. Update async pipeline imports
  - [x] 9.1 Update `automation_platform/workflows/linkedin/applicant.py` to import from shared models
    - Replace the Pydantic `ApplicantConfig` with an import from `automation_platform.core.shared_models`
    - Keep `ApplicantProfile`, `APPLICANT_REGISTRY`, `get_applicant`, `parse_resume_md`, and `load_config` unchanged
    - _Requirements: 1.3, 12.1_

  - [x] 9.2 Update `automation_platform/workflows/linkedin/filler.py` to import field matcher from shared module
    - Update imports to use `automation_platform.core.field_matcher` where applicable
    - _Requirements: 6.6, 12.3_

  - [ ]* 9.3 Write unit tests verifying async pipeline imports work without errors
    - Import key modules from `automation_platform.workflows.linkedin` and verify no `ImportError`
    - _Requirements: 12.1, 12.2_

- [x] 10. Checkpoint — Verify all existing autofill_pw tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 11. Add deprecation notices to legacy and forked modules
  - [x] 11.1 Add deprecation notice to `autofill/__init__.py`
    - Add `warnings.warn` with `DeprecationWarning` referencing `autofill_pw` and `automation_platform.core.shared_models`
    - _Requirements: 10.1, 10.3, 10.4_

  - [x] 11.2 Add deprecation notice to `pw_autofill/__init__.py`
    - Add `warnings.warn` with `DeprecationWarning` referencing `automation_platform.workflows.linkedin` and `automation_platform.core.shared_models`
    - _Requirements: 10.2, 10.3, 10.4_

  - [ ]* 11.3 Write unit tests verifying deprecation warnings are emitted
    - Import `autofill` and `pw_autofill`, verify `DeprecationWarning` is raised
    - _Requirements: 10.1, 10.2_

- [ ] 12. Pipeline tracker cross-pipeline validation
  - [ ]* 12.1 Write property test: Pipeline tracker enforces same transitions regardless of job source
    - **Property 11: Pipeline tracker enforces same transitions regardless of job source**
    - **Validates: Requirements 13.3**

- [x] 13. Final checkpoint — Verify all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation after each major phase
- Property tests validate universal correctness properties from the design document
- Unit tests validate specific examples and edge cases
- The re-export shim strategy ensures all 467 existing tests pass without import path changes
- The DB bridge is designed to be a no-op when SQLAlchemy is unavailable, preserving standalone operation
