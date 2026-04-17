# Design Document: LinkedIn Consolidation

## Overview

This feature consolidates duplicated LinkedIn job automation logic from five directories (`autofill/`, `autofill_pw/`, `pw_autofill/`, `automation_platform/workflows/linkedin/`, `automation_platform/workflows/job_search_os/`) into a single canonical shared layer at `automation_platform/core/`. It also bridges `autofill_pw/` to the database so `job_search_os/` can track jobs from both the interactive Playwright MCP pipeline and the headless async pipeline.

The consolidation follows a "lift and re-export" strategy: canonical types move to `automation_platform/core/shared_models.py`, while existing module paths (`autofill_pw/config.py`, `autofill_pw/models.py`, etc.) become thin re-export shims. This preserves all 467 existing tests and external import paths while establishing a single source of truth.

### Key Design Decisions

1. **Plain dataclasses, not Pydantic** — The shared models use `@dataclass` so `autofill_pw/` can import them without pulling in SQLAlchemy or Pydantic. The async pipeline's Pydantic `ApplicantConfig` in `applicant.py` will be replaced with an import from the shared layer.

2. **Optional DB bridge** — `autofill_pw/db_bridge.py` conditionally imports SQLAlchemy. If the import fails or no DB is configured, all write operations become silent no-ops. This keeps `autofill_pw/` standalone.

3. **Re-export shims for backward compatibility** — `autofill_pw/models.py`, `autofill_pw/config.py`, `autofill_pw/matcher.py`, and `autofill_pw/retry.py` become one-line re-exports from the shared layer. Tests and external consumers see no import path changes.

4. **Status mapper as a pure function** — The mapping from `autofill_pw` processing statuses to `job_search_os` pipeline stages is a simple dictionary lookup with a `"saved"` default, implemented as a standalone module.

## Architecture

```mermaid
graph TB
    subgraph "Shared Layer (automation_platform/core/)"
        SM[shared_models.py<br/>ApplicantConfig, FillResult,<br/>FillReport, FieldDescriptor,<br/>BatchSummary, FillAction]
        CL[shared_models.py<br/>load_config, serialize_config,<br/>deserialize_config]
        FM[field_matcher.py<br/>STANDARD_FIELD_MAP,<br/>match_standard_field,<br/>resolve_custom_answer,<br/>match_field]
        STM[status_mapper.py<br/>map_status_to_stage]
        RT[retry.py<br/>RetryHandler (async),<br/>with_retry (sync)]
    end

    subgraph "autofill_pw/ (Playwright MCP)"
        APW_CFG[config.py<br/>re-exports from SM]
        APW_MOD[models.py<br/>re-exports from SM]
        APW_MAT[matcher.py<br/>re-exports from FM]
        APW_RET[retry.py<br/>re-exports from RT]
        APW_CLI[cli.py<br/>run_discovery + DB bridge calls]
        DB_BR[db_bridge.py<br/>optional DB writes]
    end

    subgraph "automation_platform/workflows/linkedin/"
        ASYNC_APP[applicant.py<br/>imports from SM]
        ASYNC_FILL[filler.py<br/>imports from FM]
        ASYNC_MOD[models.py<br/>Job, ApplicationAttempt<br/>SubmissionLedger]
    end

    subgraph "automation_platform/workflows/job_search_os/"
        PT[pipeline_tracker.py]
        DD[deduplicator.py]
    end

    SM --> APW_CFG
    SM --> APW_MOD
    SM --> ASYNC_APP
    CL --> APW_CFG
    FM --> APW_MAT
    FM --> ASYNC_FILL
    RT --> APW_RET
    STM --> DB_BR
    DB_BR --> ASYNC_MOD
    DB_BR --> APW_CLI
    PT --> ASYNC_MOD
    DD --> ASYNC_MOD

    subgraph "Deprecated"
        DEP_AF[autofill/__init__.py<br/>deprecation notice]
        DEP_PW[pw_autofill/__init__.py<br/>deprecation notice]
    end
```

### Data Flow: Job Discovery with DB Bridge

```mermaid
sequenceDiagram
    participant CLI as autofill_pw/cli.py
    participant Scraper as linkedin_scraper
    participant Bridge as db_bridge.py
    participant DB as SQLite (Job table)
    participant Mapper as status_mapper.py

    CLI->>Scraper: scrape_linkedin_search(url)
    Scraper-->>CLI: list[ScrapedJobCard]
    loop For each job
        CLI->>Bridge: upsert_job(company, role, url)
        Bridge->>DB: SELECT Job WHERE job_url = ?
        alt Job exists
            DB-->>Bridge: existing Job
        else New job
            Bridge->>DB: INSERT Job(stage="saved")
            DB-->>Bridge: new Job
        end
        Bridge-->>CLI: Job record (or None if no DB)
        CLI->>CLI: classify + fill
        CLI->>Mapper: map_status_to_stage(processing_status)
        Mapper-->>CLI: pipeline_stage
        CLI->>Bridge: record_attempt(job_id, status, metadata)
        Bridge->>DB: INSERT ApplicationAttempt
    end
```

## Components and Interfaces

### 1. Shared Models Layer (`automation_platform/core/shared_models.py`)

This module defines all canonical data types and the config loader. It has zero SQLAlchemy dependency — only stdlib `dataclasses`, `json`, and `pathlib`.

```python
# --- Types ---
@dataclass
class ApplicantConfig:
    """Superset of all fields from autofill_pw, pw_autofill, autofill, and async pipeline."""
    first_name: str
    last_name: str
    email: str
    phone: str
    resume_path: str
    location: str | None = None
    address_line1: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = None
    linkedin: str | None = None
    github: str | None = None
    current_company: str | None = None
    current_title: str | None = None
    gate_email: str | None = None
    gate_password: str | None = None
    how_did_you_hear: str | None = None
    dropdown_answers: dict[str, str] = field(default_factory=dict)
    extra_answers: dict[str, str] = field(default_factory=dict)
    custom_answers: dict[str, str] = field(default_factory=dict)
    retry_max: int = 5
    retry_backoff: float = 2.0
    timeout: int = 60000
    log_level: str = "INFO"
    report_path: str | None = None

VALID_STATUSES: tuple[str, ...] = (...)

@dataclass
class FieldDescriptor:
    role: str
    name: str
    value: str | None
    ref: str
    field_type: str

@dataclass
class FillResult:
    field_name: str
    status: str
    value_intended: str
    value_actual: str | None = None
    ref_used: str | None = None
    error: str | None = None
    attempts: int = 1
    source: str | None = None

@dataclass
class FillReport:
    job_url: str
    job_title: str
    timestamp: str
    config_path: str
    results: list[FillResult] = field(default_factory=list)
    # Computed properties: succeeded, failed, manual_attention, skipped, unmatched, learned

@dataclass
class BatchSummary:
    total_jobs: int
    succeeded_jobs: int
    failed_jobs: int
    skipped_jobs: int
    reports: list[FillReport] = field(default_factory=list)

@dataclass
class FillAction:
    field_name: str
    field_ref: str
    value: str
    method: str

# --- Config Loader ---
REQUIRED_FIELDS: tuple[str, ...] = ("first_name", "last_name", "email", "phone", "resume_path")

def load_config(path: Path) -> ApplicantConfig: ...
def serialize_config(config: ApplicantConfig) -> str: ...
def deserialize_config(json_str: str) -> ApplicantConfig: ...
def update_config_custom_answer(config_path: Path, pattern: str, answer: str) -> None: ...
```

### 2. Shared Field Matcher (`automation_platform/core/field_matcher.py`)

Extracted from `autofill_pw/matcher.py`. Identical logic, but imports `ApplicantConfig` and `FieldDescriptor` from the shared models layer.

```python
STANDARD_FIELD_MAP: dict[str, str] = {
    "first name": "first_name",
    "last name": "last_name",
    "email": "email",
    "phone": "phone",
    "city": "city",
    "state": "state",
    "province": "state",
    "zip": "postal_code",
    "postal": "postal_code",
    "address": "address_line1",
    "country": "country",
    "linkedin": "linkedin",
}

def match_standard_field(field_name: str, config: ApplicantConfig) -> str | None: ...
def resolve_custom_answer(field_label: str, custom_answers: dict[str, str]) -> str | None: ...
def match_field(field: FieldDescriptor, config: ApplicantConfig) -> tuple[str | None, str]: ...
```

### 3. Status Mapper (`automation_platform/core/status_mapper.py`)

Pure function mapping `autofill_pw` processing statuses to `job_search_os` pipeline stages.

```python
STATUS_TO_STAGE: dict[str, str] = {
    "direct_apply_completed": "applied",
    "direct_apply_failed": "saved",
    "sign_in_required": "saved",
    "account_creation_required": "saved",
    "no_apply_button": "saved",
    "timeout": "saved",
    "pending": "saved",
    "unknown": "saved",
}

def map_status_to_stage(processing_status: str) -> str:
    """Return the pipeline stage for a given processing status. Defaults to 'saved'."""
    return STATUS_TO_STAGE.get(processing_status, "saved")
```

### 4. DB Bridge (`autofill_pw/db_bridge.py`)

Optional integration layer. Conditionally imports SQLAlchemy. All public methods are no-ops when the DB is unavailable.

```python
class DBBridge:
    """Optional database bridge for autofill_pw.
    
    All methods are safe to call even when no DB is configured —
    they return None and log a warning.
    """
    def __init__(self, db_path: Path | None = None):
        self._session: Session | None = None
        self._available: bool = False
        # Attempt conditional import and connection
        ...

    @property
    def available(self) -> bool: ...

    def upsert_job(
        self, company: str, role: str, job_url: str,
        source: str = "linkedin", pipeline_stage: str = "saved",
    ) -> int | None:
        """Insert or return existing Job. Returns job.id or None if no DB."""
        ...

    def record_attempt(
        self, job_id: int, applicant_id: str, apply_type: str,
        status: str, **metadata,
    ) -> None:
        """Write an ApplicationAttempt record."""
        ...

    def close(self) -> None: ...
```

### 5. Sync Retry Wrapper (added to `automation_platform/core/retry.py`)

The existing `RetryHandler` is async-only. We add a synchronous `with_retry` function to the same module, matching the current `autofill_pw/retry.py` interface.

```python
# Added to automation_platform/core/retry.py

class ElementNotFoundError(Exception):
    """Raised when a target element cannot be found."""

def with_retry(
    fn: Callable[[], T],
    max_attempts: int = 3,
    backoff: float = 2.0,
    retryable: tuple[type[Exception], ...] = (TimeoutError, ElementNotFoundError),
) -> T:
    """Synchronous retry with exponential backoff."""
    ...
```

### 6. Re-Export Shims

Each existing `autofill_pw/` module becomes a thin re-export:

**`autofill_pw/models.py`:**
```python
"""Re-exports from the shared models layer. Backward-compatible."""
from automation_platform.core.shared_models import (
    VALID_STATUSES, FieldDescriptor, FillResult, FillReport,
    BatchSummary, FillAction,
)
__all__ = ["VALID_STATUSES", "FieldDescriptor", "FillResult", "FillReport", "BatchSummary", "FillAction"]
```

**`autofill_pw/config.py`:**
```python
"""Re-exports from the shared models layer. Backward-compatible."""
from automation_platform.core.shared_models import (
    ApplicantConfig, REQUIRED_FIELDS, load_config,
    serialize_config, deserialize_config, update_config_custom_answer,
)
__all__ = [...]
```

**`autofill_pw/matcher.py`:**
```python
"""Re-exports from the shared field matcher. Backward-compatible."""
from automation_platform.core.field_matcher import (
    STANDARD_FIELD_MAP, match_standard_field, resolve_custom_answer, match_field,
)
__all__ = [...]
```

**`autofill_pw/retry.py`:**
```python
"""Re-exports from the shared retry module. Backward-compatible."""
from automation_platform.core.retry import ElementNotFoundError, with_retry
__all__ = ["ElementNotFoundError", "with_retry"]
```

### 7. Deprecation Notices

**`autofill/__init__.py`:**
```python
"""DEPRECATED: This module is superseded by autofill_pw/ and automation_platform.core.shared_models.
Import from autofill_pw or automation_platform.core.shared_models instead."""
import warnings
warnings.warn(
    "autofill is deprecated. Use autofill_pw or automation_platform.core.shared_models.",
    DeprecationWarning, stacklevel=2,
)
```

**`pw_autofill/__init__.py`:**
```python
"""DEPRECATED: This module's logic has been consolidated into
automation_platform.workflows.linkedin and automation_platform.core.shared_models.
Import from those modules instead."""
import warnings
warnings.warn(
    "pw_autofill is deprecated. Use automation_platform.workflows.linkedin or automation_platform.core.shared_models.",
    DeprecationWarning, stacklevel=2,
)
```

## Data Models

### Shared Plain Dataclasses (no SQLAlchemy dependency)

| Class | Fields | Purpose |
|-------|--------|---------|
| `ApplicantConfig` | 24 fields (5 required, 19 optional with defaults) | Superset applicant profile for all pipelines |
| `FieldDescriptor` | `role`, `name`, `value`, `ref`, `field_type` | Form field metadata from accessibility snapshot |
| `FillResult` | `field_name`, `status`, `value_intended`, `value_actual`, `ref_used`, `error`, `attempts`, `source` | Outcome of a single field fill |
| `FillReport` | `job_url`, `job_title`, `timestamp`, `config_path`, `results` + computed properties | Aggregated results for one job application |
| `BatchSummary` | `total_jobs`, `succeeded_jobs`, `failed_jobs`, `skipped_jobs`, `reports` | Summary of a batch run |
| `FillAction` | `field_name`, `field_ref`, `value`, `method` | Planned fill action (dry-run mode) |

### Existing SQLAlchemy Models (unchanged)

| Model | Table | Owner Module |
|-------|-------|-------------|
| `Job` | `job` | `automation_platform/workflows/linkedin/models.py` |
| `ApplicationAttempt` | `application_attempt` | `automation_platform/workflows/linkedin/models.py` |
| `SubmissionLedgerEntry` | `submission_ledger_entry` | `automation_platform/workflows/linkedin/models.py` |

The DB bridge writes to `Job` and `ApplicationAttempt` using these existing models. No schema changes are needed.

### Status Mapping Table

| Processing Status (autofill_pw) | Pipeline Stage (job_search_os) |
|--------------------------------|-------------------------------|
| `direct_apply_completed` | `applied` |
| `direct_apply_failed` | `saved` |
| `sign_in_required` | `saved` |
| `account_creation_required` | `saved` |
| `no_apply_button` | `saved` |
| `timeout` | `saved` |
| `pending` | `saved` |
| `unknown` | `saved` |
| *(unrecognized)* | `saved` (default) |


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: ApplicantConfig serialization round-trip

*For any* valid `ApplicantConfig` instance (with arbitrary string values in all fields, arbitrary dict contents in `custom_answers`/`dropdown_answers`/`extra_answers`, and arbitrary valid integers for `retry_max`/`timeout`), serializing to JSON via `serialize_config` then deserializing via `deserialize_config` SHALL produce an `ApplicantConfig` equal to the original.

**Validates: Requirements 1.5**

### Property 2: FillReport computed properties partition results by status

*For any* list of `FillResult` objects with statuses drawn from `VALID_STATUSES`, constructing a `FillReport` with that list SHALL produce computed properties (`succeeded`, `failed`, `manual_attention`, `skipped`, `unmatched`, `learned`) that together contain every result exactly once, and each sub-list contains only results with the corresponding status.

**Validates: Requirements 2.3**

### Property 3: DB Bridge upsert idempotence

*For any* job data (company, role, job_url), calling `upsert_job` twice with the same `job_url` SHALL return the same `job.id` both times, and the database SHALL contain exactly one `Job` record with that `job_url`.

**Validates: Requirements 3.4, 7.3**

### Property 4: Unrecognized status defaults to "saved"

*For any* string that is not one of the recognized processing statuses (`direct_apply_completed`, `direct_apply_failed`, `sign_in_required`, `account_creation_required`, `no_apply_button`, `timeout`, `pending`, `unknown`), `map_status_to_stage` SHALL return `"saved"`.

**Validates: Requirements 5.9**

### Property 5: Field matcher longest-match-wins disambiguation

*For any* field name string that contains two or more keywords from `STANDARD_FIELD_MAP` as substrings, `match_standard_field` SHALL return the config attribute corresponding to the longest matching keyword.

**Validates: Requirements 6.2**

### Property 6: Field matcher fallback chain returns correct source

*For any* `FieldDescriptor` and `ApplicantConfig`, `match_field` SHALL return source `"standard"` if the field name matches a standard keyword, source `"custom"` if it does not match a standard keyword but matches a custom answer regex pattern, and source `"unmatched"` if it matches neither.

**Validates: Requirements 6.3, 6.4**

### Property 7: Config loader accepts valid JSON and ignores unknown keys

*For any* JSON object containing all five required fields (`first_name`, `last_name`, `email`, `phone`, `resume_path`) with non-empty string values, plus any number of additional unknown keys, `load_config` SHALL return an `ApplicantConfig` with the required fields set correctly and no attributes corresponding to the unknown keys.

**Validates: Requirements 8.2, 8.4**

### Property 8: Config loader rejects missing required fields

*For any* required field in (`first_name`, `last_name`, `email`, `phone`, `resume_path`), a JSON object missing that field SHALL cause `load_config` to raise an error whose message contains the name of the missing field.

**Validates: Requirements 8.5**

### Property 9: Config loader resolves relative resume_path

*For any* config file located at directory `D` and containing a relative `resume_path` value `R`, `load_config` SHALL resolve `resume_path` to the absolute path `D / R`.

**Validates: Requirements 8.3**

### Property 10: Sync retry respects max_attempts and retries on retryable exceptions

*For any* `max_attempts` value N ≥ 1 and a function that raises a retryable exception on the first K < N calls then succeeds, `with_retry` SHALL call the function exactly K + 1 times and return the successful result. If K ≥ N, it SHALL raise the last exception after exactly N calls.

**Validates: Requirements 9.3**

### Property 11: Pipeline tracker enforces same transitions regardless of job source

*For any* `Job` record in the database (regardless of whether it was created by the DB Bridge or the Async Pipeline), the pipeline tracker's `transition` function SHALL allow exactly the transitions defined in `VALID_TRANSITIONS` and reject all others with `InvalidStageTransitionError`.

**Validates: Requirements 13.3**

## Error Handling

### DB Bridge Errors

| Scenario | Behavior |
|----------|----------|
| SQLAlchemy not installed | `DBBridge.__init__` catches `ImportError`, sets `available = False`, logs warning |
| DB file path invalid or inaccessible | `DBBridge.__init__` catches `Exception`, sets `available = False`, logs warning |
| DB connection lost mid-operation | `upsert_job` / `record_attempt` catch `SQLAlchemyError`, log error, return `None` |
| Duplicate `job_url` (IntegrityError) | `upsert_job` catches `IntegrityError`, queries for existing record, returns it |
| Invalid `processing_status` | `map_status_to_stage` returns `"saved"` (no error) |

### Config Loader Errors

| Scenario | Behavior |
|----------|----------|
| Config file not found | `sys.exit` with descriptive message |
| Invalid JSON | `sys.exit` with parse error details |
| Missing required field | `sys.exit` listing all missing field names |
| Unknown keys in JSON | Silently ignored — only known fields passed to constructor |

### Field Matcher Errors

| Scenario | Behavior |
|----------|----------|
| Invalid regex in `custom_answers` | `resolve_custom_answer` catches `re.error`, logs warning, skips pattern |
| No match found | Returns `(None, "unmatched")` — caller decides how to handle |

### Retry Errors

| Scenario | Behavior |
|----------|----------|
| All attempts exhausted (sync) | `with_retry` raises the last caught exception |
| All attempts exhausted (async) | `RetryHandler.execute` returns `StepResult(status=FAILED)` |
| Non-retryable exception | Propagates immediately without retry |

## Testing Strategy

### Property-Based Tests (using Hypothesis)

The project uses Python with pytest. Property-based tests will use the [Hypothesis](https://hypothesis.readthedocs.io/) library.

Each property test must:
- Run a minimum of 100 iterations (`@settings(max_examples=100)`)
- Reference its design document property in a tag comment
- Use `@given` with appropriate strategies for input generation

| Property | Test Location | Key Strategies |
|----------|--------------|----------------|
| P1: ApplicantConfig round-trip | `tests/test_shared_models_props.py` | `builds(ApplicantConfig, ...)` with `text()`, `dictionaries()` |
| P2: FillReport partitioning | `tests/test_shared_models_props.py` | `lists(builds(FillResult, ...))` with `sampled_from(VALID_STATUSES)` |
| P3: DB Bridge upsert idempotence | `tests/test_db_bridge_props.py` | `text()` for company/role/url, in-memory SQLite fixture |
| P4: Unrecognized status default | `tests/test_status_mapper_props.py` | `text().filter(lambda s: s not in KNOWN_STATUSES)` |
| P5: Longest-match-wins | `tests/test_field_matcher_props.py` | Custom strategy generating field names with embedded keywords |
| P6: Fallback chain source | `tests/test_field_matcher_props.py` | `builds(FieldDescriptor, ...)`, `builds(ApplicantConfig, ...)` |
| P7: Config loader valid JSON | `tests/test_config_loader_props.py` | `fixed_dictionaries()` with required fields + `dictionaries()` for extras |
| P8: Config loader missing fields | `tests/test_config_loader_props.py` | `sampled_from(REQUIRED_FIELDS)` to pick which field to omit |
| P9: Config loader resume_path | `tests/test_config_loader_props.py` | `text()` for relative paths, `tmp_path` fixture |
| P10: Sync retry behavior | `tests/test_retry_props.py` | `integers(min_value=1, max_value=5)` for attempts, custom callables |
| P11: Pipeline tracker transitions | `tests/test_pipeline_tracker_props.py` | `sampled_from(VALID_TRANSITIONS.keys())` for stages, in-memory SQLite |

### Unit Tests (example-based)

| Area | Test Focus | Count |
|------|-----------|-------|
| Re-export identity | Verify `autofill_pw.X.Y is automation_platform.core.Z.Y` for all re-exported symbols | ~15 |
| Status mapper known values | Each of the 8 known mappings | 8 |
| Deprecation warnings | Import `autofill/` and `pw_autofill/`, verify `DeprecationWarning` | 2 |
| ApplicantConfig defaults | Construct with only required fields, verify optional defaults | 1 |
| DB Bridge no-DB mode | Instantiate without DB, call all methods, verify no exceptions | 3 |
| DB Bridge connection loss | Simulate connection failure mid-operation | 1 |

### Integration Tests

| Area | Test Focus |
|------|-----------|
| DB Bridge + Job model | Write Job via bridge, query via SQLAlchemy, verify fields |
| DB Bridge + ApplicationAttempt | Write attempt via bridge, verify record |
| Cross-pipeline visibility | Insert jobs via bridge and directly, query all, verify both appear |
| Existing test suite | Run all 467 autofill_pw tests — must pass with zero failures |
| Async pipeline imports | Verify async pipeline modules import without errors after consolidation |

### Test Configuration

- **PBT library**: Hypothesis (`pip install hypothesis`)
- **Minimum iterations**: 100 per property (`@settings(max_examples=100)`)
- **Tag format**: `# Feature: linkedin-consolidation, Property N: <property_text>`
- **Test runner**: `pytest` with `--tb=short` for property test failures
