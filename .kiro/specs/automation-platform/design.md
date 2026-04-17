# Design Document — Automation Platform

## 1. Executive Summary

This document defines the architecture for a modular Python automation platform that hosts 14 independent workflows inside a shared monorepo. The platform evolves the existing `pw_autofill/` LinkedIn job application tool into a proper platform architecture while adding workflows for book processing, NotebookLM artifact generation, Notion sync, daily synthesis, meeting capture, learning pipelines, job search management, weekly reviews, content capture, interview prep, environment bootstrapping, Notion maintenance, and a personal command center.

### Recommended Architecture

- **Monorepo with shared core + workflow plugins**: A single Python package (`automation_platform/`) containing a `core/` shared infrastructure package and a `workflows/` directory with one sub-package per workflow. Each workflow is independently runnable, testable, and deployable.
- **Database-mediated communication**: Workflows never import each other. Producer/consumer relationships flow through SQLAlchemy models in a shared SQLite database.
- **Layered configuration**: Pydantic Settings with four layers (static defaults → user profile → workflow-specific → learned runtime), secrets from env vars only.
- **Typer CLI**: Single entry point with subcommands per workflow and platform-level commands (`init`, `run`, `status`, `report`).
- **Standard contracts**: Every workflow implements a `WorkflowRunner` protocol with typed input/output, standard status codes, checkpoint-based resumability, and audit logging.

### Key Design Decisions

| Decision | Rationale |
|---|---|
| SQLite + SQLAlchemy ORM | Sufficient for single-user local automation; no server process; easy backup/migration; upgrade path to PostgreSQL if needed |
| Pydantic Settings over raw TOML/YAML | Type validation, env var override, nested models, secret isolation built-in |
| Typer over Click/argparse | Auto-generated help, type inference, subcommand groups, less boilerplate |
| Playwright (not Selenium) | Already proven in `pw_autofill/`; persistent contexts, trace recording, better async support |
| Database-mediated coupling over direct imports | Workflows stay independently testable; producer doesn't know about consumers; schema is the contract |

---

## 2. Proposed Project Architecture

### Repository Layout

```
automation-platform/
├── pyproject.toml                          # Single dependency manifest
├── README.md
├── alembic.ini                             # DB migration config
├── alembic/                                # Migration scripts
│   ├── env.py
│   └── versions/
├── config/
│   ├── platform.toml                       # Static platform defaults
│   └── profiles/                           # Per-user profile configs
│       ├── derrick.toml
│       └── andre.toml
├── automation_platform/
│   ├── __init__.py
│   ├── __main__.py                         # `python -m automation_platform`
│   ├── cli/
│   │   ├── __init__.py
│   │   ├── app.py                          # Typer app root
│   │   ├── platform_commands.py            # init, status, report, run-all-pending
│   │   ├── linkedin_commands.py
│   │   ├── books_commands.py
│   │   ├── notebooklm_commands.py
│   │   ├── notion_sync_commands.py
│   │   ├── daily_summary_commands.py
│   │   ├── meeting_commands.py
│   │   ├── learning_commands.py
│   │   ├── job_search_commands.py
│   │   ├── weekly_review_commands.py
│   │   ├── content_capture_commands.py
│   │   ├── interview_prep_commands.py
│   │   ├── bootstrap_commands.py
│   │   ├── notion_maintenance_commands.py
│   │   └── command_center_commands.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py                       # ConfigManager (Pydantic Settings)
│   │   ├── logging.py                      # Structured logger setup
│   │   ├── storage.py                      # StorageManager (path resolver)
│   │   ├── browser.py                      # BrowserManager (Playwright)
│   │   ├── reporting.py                    # ReportEngine (JSON, markdown, email)
│   │   ├── email.py                        # EmailService (SMTP)
│   │   ├── retry.py                        # RetryHandler + WorkflowStatus enum
│   │   ├── database.py                     # SQLAlchemy engine, session, base model
│   │   ├── models.py                       # Shared DB models (workflow_run, audit_log, notion_sync_state)
│   │   ├── notion.py                       # NotionPublisher
│   │   ├── summarizer.py                   # Summarizer (dedup, cluster, markdown)
│   │   ├── source_adapters/
│   │   │   ├── __init__.py
│   │   │   ├── base.py                     # SourceAdapter protocol + ActivityModel
│   │   │   ├── chatgpt.py
│   │   │   ├── kiro.py
│   │   │   ├── git.py
│   │   │   ├── gitlab.py
│   │   │   ├── github.py
│   │   │   └── jira.py
│   │   ├── provider_adapters/
│   │   │   ├── __init__.py
│   │   │   ├── base.py                     # ProviderAdapter protocol
│   │   │   ├── github.py
│   │   │   ├── gitlab.py
│   │   │   ├── jira.py
│   │   │   └── notion.py
│   │   ├── file_manager.py                 # Artifact registration + cleanup
│   │   ├── workflow_runner.py              # WorkflowRunner protocol + checkpoint logic
│   │   └── safety.py                       # Confirmation prompts, dry-run, encryption
│   └── workflows/
│       ├── __init__.py
│       ├── linkedin/
│       │   ├── __init__.py
│       │   ├── models.py                   # Job, ApplicationAttempt, LearnedFieldAnswer, SubmissionLedgerEntry
│       │   ├── runner.py                   # LinkedInWorkflowRunner
│       │   ├── scraper.py                  # Career site scraping (migrated from pw_autofill/scraper.py)
│       │   ├── filler.py                   # Form filling (migrated from pw_autofill/filler.py)
│       │   ├── fields.py                   # Field locators (migrated from pw_autofill/fields.py)
│       │   ├── linkedin_pipeline.py        # LinkedIn-specific pipeline (migrated from pw_autofill/linkedin.py)
│       │   ├── gate_detector.py            # Account gate detection
│       │   ├── field_memory.py             # LearnedFieldMemory persistence
│       │   ├── applicant.py                # ApplicantConfig + registry (migrated)
│       │   └── tests/
│       │       ├── __init__.py
│       │       ├── test_gap_analysis.py
│       │       ├── test_gate_detector.py
│       │       ├── test_field_memory.py
│       │       └── test_filler.py
│       ├── book_preparation/
│       │   ├── __init__.py
│       │   ├── models.py                   # ProcessedBook, BookChunk, BookManifest
│       │   ├── runner.py
│       │   ├── splitter.py                 # PDF splitting logic
│       │   ├── metadata.py                 # Title detection from PDF metadata
│       │   └── tests/
│       │       ├── __init__.py
│       │       ├── test_splitter.py
│       │       └── test_manifest.py
│       ├── notebooklm/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── browser_automation.py       # NotebookLM-specific Playwright logic
│       │   └── tests/
│       ├── notion_sync/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── sync_engine.py              # Incremental sync logic
│       │   └── tests/
│       ├── daily_synthesis/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── ingestion.py                # Source adapter orchestration
│       │   ├── normalizer.py               # Activity normalization
│       │   ├── composer.py                 # Summary/standup/Jira generation
│       │   └── tests/
│       ├── meeting_to_action/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── extractor.py               # Action item extraction
│       │   └── tests/
│       ├── learning_pipeline/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── study_generator.py          # Study unit generation
│       │   ├── progress_tracker.py         # Status transitions
│       │   └── tests/
│       ├── job_search_os/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── pipeline_tracker.py         # Stage transitions
│       │   ├── deduplicator.py
│       │   └── tests/
│       ├── weekly_review/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── aggregator.py              # Cross-workflow data aggregation
│       │   └── tests/
│       ├── content_capture/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── classifier.py              # Content type classification
│       │   └── tests/
│       ├── interview_prep/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── generator.py               # Prep brief generation
│       │   └── tests/
│       ├── bootstrap/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── setup_executor.py           # Clone, scaffold, install
│       │   └── tests/
│       ├── notion_maintenance/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── runner.py
│       │   ├── inspector.py               # Issue detection
│       │   ├── fixer.py                   # Issue remediation
│       │   └── tests/
│       └── command_center/
│           ├── __init__.py
│           ├── models.py
│           ├── runner.py
│           ├── aggregator.py              # Cross-workflow status aggregation
│           └── tests/
├── data/                                   # Runtime data (gitignored)
│   └── {workflow_name}/
│       ├── input/
│       └── output/
├── reports/                                # Generated reports
├── logs/                                   # Per-workflow log files
├── tests/
│   ├── conftest.py                         # Shared fixtures (in-memory DB, temp dirs)
│   ├── test_config.py
│   ├── test_storage.py
│   ├── test_retry.py
│   ├── test_reporting.py
│   ├── test_summarizer.py
│   ├── test_source_adapters.py
│   ├── test_file_manager.py
│   └── test_database.py
└── .env.example                            # Template for required env vars
```

### Why This Layout

- **`automation_platform/core/`** — Shared infrastructure consumed by all workflows. Changes here are rare and well-tested.
- **`automation_platform/workflows/{name}/`** — Each workflow is a self-contained package. A developer working on `daily_synthesis` never needs to read `linkedin/` code.
- **`automation_platform/cli/`** — CLI layer is separate from business logic. Each workflow's CLI module is a thin adapter that parses args and calls the runner.
- **`tests/`** — Top-level tests for core utilities. Workflow-specific tests live inside each workflow package for co-location.
- **`config/profiles/`** — User profiles (applicant configs) live outside the code package, versioned but not importable.

---

## 3. Shared Platform Components

### 3.1 ConfigManager (`core/config.py`)

Layered Pydantic Settings configuration with four priority levels.

```python
from pydantic_settings import BaseSettings
from pydantic import Field
from pathlib import Path
from typing import Any

class PlatformConfig(BaseSettings):
    """Top-level platform configuration."""
    model_config = {"env_prefix": "AUTOPLATFORM_"}

    db_path: Path = Field(default=Path("data/platform.db"))
    log_level: str = Field(default="INFO")
    log_dir: Path = Field(default=Path("logs"))
    data_dir: Path = Field(default=Path("data"))
    reports_dir: Path = Field(default=Path("reports"))
    config_dir: Path = Field(default=Path("config"))

    # Secrets — env vars only
    notion_api_key: str = Field(default="")
    smtp_host: str = Field(default="")
    smtp_port: int = Field(default=587)
    smtp_user: str = Field(default="")
    smtp_password: str = Field(default="")
    github_token: str = Field(default="")
    gitlab_token: str = Field(default="")
    jira_token: str = Field(default="")

class WorkflowConfig(BaseSettings):
    """Base for workflow-specific config sections."""
    enabled: bool = True
    log_level: str | None = None  # Override platform log level
    retry_max: int = 3
    retry_backoff: float = 2.0

class LinkedInConfig(WorkflowConfig):
    """LinkedIn workflow configuration."""
    max_pages: int = 3
    max_scan: int = 20
    max_apply: int = 5
    max_submit: int = 5
    submit_delay: float = 5.0
    headless: bool = False
    us_only: bool = False

class ConfigManager:
    """Loads and merges config layers: static → profile → workflow → learned."""

    def __init__(self, profile_name: str | None = None) -> None: ...
    def load(self) -> PlatformConfig: ...
    def workflow_config(self, workflow_name: str, config_cls: type[WorkflowConfig]) -> WorkflowConfig: ...
    def get_secret(self, key: str) -> str: ...
```

**Validates: Requirements 2.1–2.6**

### 3.2 Logger (`core/logging.py`)

```python
import logging
from pathlib import Path

def setup_workflow_logger(
    workflow_name: str,
    log_dir: Path,
    level: str = "INFO",
    also_stdout: bool = True,
) -> logging.Logger:
    """Create a per-workflow logger writing to logs/{workflow_name}_{date}.log."""
    ...
```

**Validates: Requirements 3.1–3.5**

### 3.3 StorageManager (`core/storage.py`)

```python
from pathlib import Path

class StorageManager:
    """Centralized path resolver. All paths are absolute."""

    def __init__(self, base_dir: Path) -> None: ...
    def workflow_input(self, workflow_name: str) -> Path: ...
    def workflow_output(self, workflow_name: str) -> Path: ...
    def reports_dir(self) -> Path: ...
    def logs_dir(self) -> Path: ...
    def config_dir(self) -> Path: ...
    def ensure_dirs(self, workflow_name: str) -> None: ...
    def validate_path(self, path: Path, workflow_name: str) -> None:
        """Raise if path escapes the workflow's designated directory."""
        ...
```

**Validates: Requirements 4.1–4.5**

### 3.4 BrowserManager (`core/browser.py`)

```python
from playwright.async_api import BrowserContext, Page
from pathlib import Path

class BrowserManager:
    """Shared Playwright session management."""

    async def create_context(
        self,
        headless: bool = False,
        user_agent: str | None = None,
        profile_dir: Path | None = None,
    ) -> BrowserContext: ...

    async def screenshot(self, page: Page, workflow_name: str, label: str) -> Path: ...
    async def start_trace(self, context: BrowserContext) -> None: ...
    async def stop_trace(self, context: BrowserContext, output_path: Path) -> None: ...
```

**Validates: Requirements 5.1–5.5**

### 3.5 ReportEngine (`core/reporting.py`)

```python
from pathlib import Path
from dataclasses import dataclass
from typing import Any

class ReportEngine:
    """Shared reporting: JSON export, markdown generation, email delivery."""

    def export_json(self, data: Any, workflow_name: str, label: str = "") -> Path: ...
    def generate_markdown(self, data: dict, template_name: str) -> str: ...
    def export_markdown(self, content: str, workflow_name: str, label: str = "") -> Path: ...
    async def send_report(self, report_path: Path, recipients: list[str], subject: str) -> None: ...
```

**Validates: Requirements 6.1–6.5**

### 3.6 EmailService (`core/email.py`)

```python
from pathlib import Path
from automation_platform.core.retry import WorkflowStatus

class EmailService:
    """SMTP email delivery with attachment support."""

    def __init__(self, config: "PlatformConfig") -> None: ...
    def send(
        self,
        to: list[str],
        subject: str,
        body: str,
        html_body: str | None = None,
        attachments: list[Path] | None = None,
    ) -> WorkflowStatus: ...
```

**Validates: Requirements 7.1–7.5**

### 3.7 RetryHandler + WorkflowStatus (`core/retry.py`)

```python
import enum
from typing import Callable, TypeVar, Awaitable
from dataclasses import dataclass

class WorkflowStatus(str, enum.Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    RETRYABLE_FAILURE = "RETRYABLE_FAILURE"
    USER_INPUT_REQUIRED = "USER_INPUT_REQUIRED"
    SKIPPED = "SKIPPED"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"

@dataclass
class StepResult:
    status: WorkflowStatus
    message: str = ""
    data: dict | None = None
    attempts: int = 1
    error_details: list[str] | None = None

T = TypeVar("T")

class RetryHandler:
    """Retry with exponential backoff for RETRYABLE_FAILURE."""

    def __init__(self, max_retries: int = 3, backoff_base: float = 2.0) -> None: ...

    async def execute(
        self,
        operation: Callable[[], Awaitable[StepResult]],
        step_name: str,
    ) -> StepResult: ...
```

**Validates: Requirements 8.1–8.5**

### 3.8 Database (`core/database.py` + `core/models.py`)

```python
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from pathlib import Path

class Base(DeclarativeBase):
    pass

class DatabaseManager:
    """SQLAlchemy engine + session factory."""

    def __init__(self, db_path: Path) -> None: ...
    def create_tables(self) -> None: ...
    def get_session(self) -> Session: ...
    def migrate(self) -> None: ...
```

**Validates: Requirements 9.1–9.6**

### 3.9 NotionPublisher (`core/notion.py`)

```python
from typing import Any

class NotionPublisher:
    """Shared Notion API client with sync state tracking."""

    def __init__(self, api_key: str, db_session: "Session") -> None: ...
    async def create_page(self, parent_id: str, title: str, content_blocks: list[dict]) -> str: ...
    async def update_page(self, page_id: str, properties: dict) -> None: ...
    async def create_database_record(self, database_id: str, properties: dict) -> str: ...
    async def upload_file(self, page_id: str, file_path: "Path") -> None: ...
    def track_sync(self, item_id: str, notion_page_id: str) -> None: ...
    def is_synced(self, item_id: str) -> bool: ...
    def set_dry_run(self, enabled: bool) -> None: ...
```

**Validates: Requirements 10.1–10.6**

### 3.10 Summarizer (`core/summarizer.py`)

```python
from dataclasses import dataclass

class Summarizer:
    """Deduplication, clustering, and markdown summary generation."""

    def deduplicate(self, activities: list["ActivityModel"]) -> list["ActivityModel"]: ...
    def cluster_by_topic(self, activities: list["ActivityModel"]) -> dict[str, list["ActivityModel"]]: ...
    def generate_daily_summary(self, activities: list["ActivityModel"], date: str) -> str: ...
    def generate_standup(self, activities: list["ActivityModel"]) -> str: ...
    def generate_weekly_summary(self, daily_summaries: list[str], extras: dict) -> str: ...
```

**Validates: Requirements 11.1–11.5**

### 3.11 Source Adapters (`core/source_adapters/`)

```python
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

class ActivityType(str, Enum):
    CONVERSATION_ENTRY = "conversation_entry"
    CODING_ACTIVITY = "coding_activity"
    REPO_EVENT = "repo_event"
    MR_PR_EVENT = "mr_pr_event"
    JIRA_ACTIVITY = "jira_activity"

@dataclass
class ActivityModel:
    source: str
    activity_type: ActivityType
    content: str
    timestamp: datetime
    topic: str = ""
    project: str = ""
    dedup_hash: str = ""

class SourceAdapter(ABC):
    """Pluggable source ingestion interface."""

    @abstractmethod
    def ingest(self, config: dict, date_filter: str | None = None) -> list[ActivityModel]: ...
```

**Validates: Requirements 12.1–12.5**

### 3.12 Provider Adapters (`core/provider_adapters/`)

```python
from abc import ABC, abstractmethod

class ProviderAdapter(ABC):
    """Shared adapter for external services."""

    @abstractmethod
    def authenticate(self) -> None: ...
    @abstractmethod
    def execute_request(self, method: str, endpoint: str, **kwargs) -> dict: ...
    @abstractmethod
    def handle_rate_limit(self, response: dict) -> None: ...
```

**Validates: Requirements 13.1–13.5**

### 3.13 FileManager (`core/file_manager.py`)

```python
from pathlib import Path
from datetime import datetime

class FileManager:
    """Artifact registration, tracking, and cleanup."""

    def register(self, workflow_name: str, artifact_type: str, path: Path) -> None: ...
    def cleanup(self, max_age_days: int = 30, exclude_permanent: bool = True) -> int: ...
    def list_artifacts(self, workflow_name: str | None = None) -> list[dict]: ...
```

**Validates: Requirements 14.1–14.4**

### 3.14 WorkflowRunner Protocol (`core/workflow_runner.py`)

```python
from typing import Protocol, Any
from automation_platform.core.retry import StepResult, WorkflowStatus

class WorkflowRunner(Protocol):
    """Contract that every workflow must implement."""

    workflow_name: str

    async def run(self, config: Any) -> StepResult: ...
    async def resume(self, run_id: str) -> StepResult: ...
    def get_checkpoints(self, run_id: str) -> list[str]: ...
```

**Validates: Requirements 36.1–36.5, 37.1–37.5**

### 3.15 Safety Module (`core/safety.py`)

```python
class SafetyController:
    """User confirmation, dry-run, and encryption utilities."""

    def confirm_action(self, description: str, details: dict) -> bool: ...
    def encrypt_sensitive(self, value: str) -> str: ...
    def decrypt_sensitive(self, encrypted: str) -> str: ...
    def is_dry_run(self) -> bool: ...
```

**Validates: Requirements 39.1–39.6**

---

## 4. Workflow Architecture Pattern

Every workflow follows the same structural pattern. This ensures consistency and makes adding new workflows mechanical.

### Standard Workflow Structure

```
workflows/{workflow_name}/
├── __init__.py
├── models.py          # SQLAlchemy models + Pydantic schemas for this workflow
├── runner.py          # WorkflowRunner implementation
├── {helpers}.py       # Domain-specific logic (splitter, extractor, etc.)
└── tests/
    ├── __init__.py
    └── test_{workflow_name}.py
```

### WorkflowRunner Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Initialize: CLI invokes runner
    Initialize --> LoadCheckpoint: Check for prior run
    LoadCheckpoint --> ResumeStep: Checkpoint found
    LoadCheckpoint --> Step1: No checkpoint
    ResumeStep --> StepN: Jump to resume point
    Step1 --> Step2: SUCCESS
    Step2 --> StepN: SUCCESS
    StepN --> RecordResult: All steps done
    Step1 --> HandleFailure: FAILED / RETRYABLE
    Step2 --> HandleFailure: FAILED / RETRYABLE
    StepN --> HandleFailure: FAILED / RETRYABLE
    HandleFailure --> RetryStep: RETRYABLE_FAILURE
    HandleFailure --> RecordResult: FAILED (max retries)
    HandleFailure --> WaitForUser: USER_INPUT_REQUIRED
    WaitForUser --> StepN: User provides input
    RetryStep --> StepN: Retry with backoff
    RecordResult --> [*]: Write audit log + status
```

### Adding a New Workflow (Checklist)

1. Create `workflows/{name}/` with `__init__.py`, `models.py`, `runner.py`, `tests/`
2. Define SQLAlchemy models in `models.py` — import `Base` from `core.database`
3. Implement `WorkflowRunner` protocol in `runner.py`
4. Register models in `core/database.py` model imports
5. Add CLI subcommand in `cli/{name}_commands.py`
6. Register subcommand in `cli/app.py`
7. Add workflow config class in `core/config.py` (if needed)
8. Write tests in `workflows/{name}/tests/`

No changes to other workflows or core infrastructure required.

---

## 5. Detailed Workflow Specs

### 5.1 LinkedIn Workflow

**Migration source:** `pw_autofill/` (main.py, linkedin.py, config.py, registry.py, filler.py, fields.py, scraper.py, report.py, ledger.py)

**Validates: Requirements 15, 16, 31**

#### Workflow States

```mermaid
stateDiagram-v2
    [*] --> DISCOVER_JOB: Scrape career sites / LinkedIn
    DISCOVER_JOB --> OPEN_JOB: Job found
    DISCOVER_JOB --> RecordResult: No more jobs
    OPEN_JOB --> CHECK_APPLICATION_TYPE: Page loaded
    CHECK_APPLICATION_TYPE --> HANDLE_AUTH: Login required
    CHECK_APPLICATION_TYPE --> START_APPLICATION: Easy Apply
    CHECK_APPLICATION_TYPE --> START_APPLICATION: External ATS
    HANDLE_AUTH --> HANDLE_ACCOUNT_CREATION: New account needed
    HANDLE_AUTH --> START_APPLICATION: Logged in
    HANDLE_ACCOUNT_CREATION --> START_APPLICATION: Account created
    START_APPLICATION --> FILL_FIELDS: Form detected
    FILL_FIELDS --> ATTACH_RESUME: Known fields filled
    ATTACH_RESUME --> PROMPT_FOR_UNKNOWN_FIELD: Unknown fields remain
    PROMPT_FOR_UNKNOWN_FIELD --> SAVE_FIELD_MEMORY: User provides answer
    SAVE_FIELD_MEMORY --> FILL_FIELDS: Continue filling
    ATTACH_RESUME --> REVIEW_BEFORE_SUBMIT: All fields handled
    FILL_FIELDS --> REVIEW_BEFORE_SUBMIT: All fields handled
    REVIEW_BEFORE_SUBMIT --> SUBMIT_OR_STOP: User approves
    REVIEW_BEFORE_SUBMIT --> RECORD_RESULT: User skips
    SUBMIT_OR_STOP --> RECORD_RESULT: Submitted or stopped
    RECORD_RESULT --> NEXT_JOB: More jobs
    NEXT_JOB --> OPEN_JOB: Continue
    NEXT_JOB --> [*]: Max reached or done
```

#### Migration Plan

| Existing Module | Target Location | Changes |
|---|---|---|
| `pw_autofill/main.py` | `cli/linkedin_commands.py` + `workflows/linkedin/runner.py` | Split CLI from orchestration |
| `pw_autofill/linkedin.py` | `workflows/linkedin/linkedin_pipeline.py` | Use core BrowserManager, ReportEngine |
| `pw_autofill/config.py` | `workflows/linkedin/applicant.py` | Migrate to Pydantic model |
| `pw_autofill/registry.py` | `workflows/linkedin/applicant.py` | Merge with config |
| `pw_autofill/filler.py` | `workflows/linkedin/filler.py` | Use core RetryHandler |
| `pw_autofill/fields.py` | `workflows/linkedin/fields.py` | Minimal changes |
| `pw_autofill/scraper.py` | `workflows/linkedin/scraper.py` | Use core BrowserManager |
| `pw_autofill/report.py` | `workflows/linkedin/models.py` + core ReportEngine | Split data models from rendering |
| `pw_autofill/ledger.py` | `workflows/linkedin/models.py` (DB-backed) | Migrate JSON → SQLAlchemy |

#### Key Interfaces

```python
# workflows/linkedin/applicant.py
from pydantic import BaseModel

class ApplicantConfig(BaseModel):
    """Typed applicant configuration — migrated from dataclass."""
    first_name: str
    last_name: str
    email: str
    phone: str
    resume_path: str
    location: str = ""
    country: str = ""
    linkedin: str = ""
    github: str = ""
    current_company: str = ""
    current_title: str = ""
    gate_email: str = ""
    gate_password: str = ""  # Encrypted at rest
    dropdown_answers: dict[str, str] = {}
    extra_answers: dict[str, str] = {}
    custom_answers: dict[str, str] = {}

class ApplicantProfile(BaseModel):
    """Registry entry mapping applicant name to assets."""
    name: str
    config_path: str
    resume_pdf_path: str
    profile_dir: str
    exclude_companies: frozenset[str] = frozenset()

# workflows/linkedin/field_memory.py
class LearnedFieldMemory:
    """Persistent field answer store backed by SQLAlchemy."""

    def __init__(self, session: "Session", applicant_id: str) -> None: ...
    def lookup(self, field_label: str) -> str | None: ...
    def store(self, field_label: str, answer: str, confidence: str = "high") -> None: ...
    def all_entries(self) -> list[dict]: ...
```

#### Backward Compatibility

The CLI module (`linkedin_commands.py`) will expose the same flags documented in `global-cli-commands.md`:
- `--linkedin`, `--linkedin-recon-only`, `--linkedin-max-pages`, `--linkedin-max-scan`, `--linkedin-max-apply`
- `--live`, `--confirm`, `--no-confirm`, `--max-submit`, `--ledger-path`, `--submit-delay`
- `--us-only`, `--headless`, `--report-dir`, `--applicant`

These will be mapped to the new Typer subcommand: `automation-platform linkedin run [OPTIONS]`

---

### 5.2 Book / Learning Material Preparation Workflow

**Validates: Requirements 17, 32**

#### Pipeline Steps

1. **Detect** — Scan `data/book_preparation/input/` for new PDFs
2. **Extract Metadata** — Read PDF metadata/filename for title
3. **Create Folder** — `data/book_preparation/output/{title}/`
4. **Split** — Chapter-based (bookmarks/TOC) or 50-page fallback
5. **Generate Manifest** — `BookManifest` with chunk list, page ranges, split mode
6. **Record** — Persist `ProcessedBook` + `BookChunk` records to DB

```python
# workflows/book_preparation/splitter.py
from pathlib import Path
from dataclasses import dataclass

@dataclass
class ChunkInfo:
    index: int
    page_start: int
    page_end: int
    file_path: Path
    title: str = ""

def split_by_chapters(pdf_path: Path, output_dir: Path) -> list[ChunkInfo] | None:
    """Split PDF by bookmarks/TOC. Returns None if no structure found."""
    ...

def split_by_pages(pdf_path: Path, output_dir: Path, chunk_size: int = 50) -> list[ChunkInfo]:
    """Fallback: split into fixed-size page chunks."""
    ...
```

---

### 5.3 NotebookLM Workflow

**Validates: Requirements 18**

#### Pipeline Steps

1. **Ingest** — Read processed books from DB (produced by book_preparation)
2. **Upload** — Upload full book + chunks to NotebookLM via Playwright
3. **Trigger Generation** — Request report, audio overview, infographic, slide deck
4. **Download** — Export generated artifacts to `data/notebooklm/output/{book_title}/`
5. **Sync** — Push artifacts to Notion via NotionPublisher
6. **Record** — Persist `NotebookGeneration` records to DB

#### Brittleness Isolation

All NotebookLM browser automation lives in `browser_automation.py`. If NotebookLM UI changes, only this file needs updating. The runner catches all browser errors and returns `RETRYABLE_FAILURE` with selector details.

---

### 5.4 Notion Sync Workflow

**Validates: Requirements 19**

#### Design

The Notion Sync workflow is a **generic sync engine** — it doesn't know about books, meetings, or jobs. It reads sync requests from a `notion_sync_queue` table and processes them.

```python
# workflows/notion_sync/models.py
class NotionSyncRequest(Base):
    __tablename__ = "notion_sync_queue"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_workflow: Mapped[str]          # "book_preparation", "daily_synthesis", etc.
    source_id: Mapped[str]                # ID of the source record
    sync_type: Mapped[str]                # "create_page", "update_page", "create_db_record", "upload_file"
    payload: Mapped[str]                  # JSON-serialized sync payload
    status: Mapped[str] = mapped_column(default="pending")  # pending, synced, failed
    notion_page_id: Mapped[str | None]
    last_synced: Mapped[datetime | None]
    error_message: Mapped[str | None]
```

Any workflow that needs to publish to Notion inserts a `NotionSyncRequest` row. The Notion Sync runner processes the queue, calling `NotionPublisher` methods and updating sync state.

---

### 5.5 Daily Synthesis Workflow

**Validates: Requirements 20, 33**

#### Pipeline Steps

1. **Configure** — Accept target date (default: today), load source adapter configs
2. **Ingest** — Call each `SourceAdapter.ingest()` with date filter; collect `ActivityModel` entries; log failures gracefully
3. **Normalize** — Deduplicate by content hash, cluster by topic/project
4. **Compose** — Generate: daily summary markdown, standup update, Jira-ready update, knowledge capture
5. **Publish** — Upsert Notion daily journal entry (idempotent on date)
6. **Record** — Persist `DailySummaryRun` + `NormalizedActivity` records

```mermaid
flowchart LR
    A[ChatGPT Export] --> N[Normalizer]
    B[Kiro History] --> N
    C[Git Log] --> N
    D[GitLab API] --> N
    E[GitHub API] --> N
    F[Jira API] --> N
    N --> Dedup[Deduplicator]
    Dedup --> Cluster[Clusterer]
    Cluster --> Compose[Composer]
    Compose --> MD[Markdown Summary]
    Compose --> SU[Standup Update]
    Compose --> JU[Jira Update]
    Compose --> KC[Knowledge Capture]
    MD --> Notion[Notion Publisher]
    MD --> DB[(Database)]
```

---

### 5.6 Meeting-to-Action Workflow

**Validates: Requirements 21, 33**

#### Pipeline Steps

1. **Ingest** — Read transcript/notes from input directory + optional metadata
2. **Extract** — Parse summary, decisions, action items (owner, deadline), blockers, follow-ups
3. **Generate** — Meeting summary, task list, Jira updates, Notion page, standup snippets
4. **Merge** — If rerun with appended notes, merge new extractions with existing
5. **Record** — Persist `Meeting` + `MeetingActionItem` records

#### Extraction Interface

```python
# workflows/meeting_to_action/extractor.py
@dataclass
class ActionItem:
    description: str
    owner: str = ""
    deadline: str = ""
    status: str = "open"

@dataclass
class MeetingExtraction:
    summary: str
    decisions: list[str]
    action_items: list[ActionItem]
    blockers: list[str]
    follow_ups: list[str]

def extract_from_transcript(text: str, metadata: dict | None = None) -> MeetingExtraction: ...
```

---

### 5.7 Learning Pipeline Workflow

**Validates: Requirements 22, 32**

#### Pipeline Steps

1. **Ingest** — Read processed books, NotebookLM outputs, manual notes from DB
2. **Generate Study Units** — Create `StudyUnit` records from chunks/chapters
3. **Generate Reading Plan** — Order study units by dependency/chapter sequence
4. **Generate Quizzes** — Create quiz questions and flashcard candidates per unit
5. **Sync** — Push study tracker to Notion
6. **Track Progress** — Record status transitions with validation

#### Study Unit State Machine

```mermaid
stateDiagram-v2
    [*] --> unread
    unread --> in_progress: Start studying
    in_progress --> reviewed: Complete first pass
    in_progress --> skipped: Skip for now
    reviewed --> mastered: Confident
    reviewed --> revisit_later: Need more review
    revisit_later --> in_progress: Resume study
    skipped --> in_progress: Resume study
```

Valid transitions are enforced in code — `unread` cannot jump to `mastered`.

---

### 5.8 Job Search Operating System Workflow

**Validates: Requirements 23, 31**

#### Pipeline Stage State Machine

```mermaid
stateDiagram-v2
    [*] --> saved
    saved --> shortlisted: Interested
    shortlisted --> applied: Application sent
    applied --> recruiter_contact: Recruiter responds
    applied --> rejected: Rejection received
    recruiter_contact --> interview_scheduled: Interview set
    recruiter_contact --> rejected: Rejected
    interview_scheduled --> interviewing: Interview started
    interviewing --> rejected: Rejected
    interviewing --> offer: Offer received
    offer --> declined: Declined offer
    offer --> archived: Accepted
    rejected --> archived: Archive
    declined --> archived: Archive
    saved --> archived: No longer interested
    shortlisted --> archived: No longer interested
```

#### Deduplication

Jobs are deduplicated by `(company_normalized, role_normalized, url_domain)`. LinkedIn Workflow application records are linked by matching job URL.

---

### 5.9 Weekly Review Workflow

**Validates: Requirements 24, 33**

#### Pipeline Steps

1. **Ingest** — Query DB for: daily summaries (target week), repo activity, study progress, tasks, meeting notes
2. **Group** — Cluster by theme/project
3. **Generate** — Weekly summary, wins, blockers, carryover, next-week priorities, reflection
4. **Publish** — Upsert Notion weekly review page (idempotent on week)
5. **Email** — Optionally send digest via EmailService

---

### 5.10 Content Capture and Reuse Workflow

**Validates: Requirements 25, 34**

#### Pipeline Steps

1. **Ingest** — Read voice notes, markdown, ChatGPT exports, study notes from input dir
2. **Classify** — Assign type (knowledge-base, post draft, mentoring note, prompt library, study card, technical explanation) and topic
3. **Deduplicate** — Hash content; skip if hash exists in DB
4. **Structure** — Generate structured knowledge-base entry
5. **Sync** — Push to Notion with tags
6. **Record** — Persist `ContentCapture` record

---

### 5.11 Interview Prep Pipeline Workflow

**Validates: Requirements 26, 34**

#### Pipeline Steps

1. **Ingest** — Read job description, recruiter notes, company notes, resume, prior feedback from DB (linked to Job_Search_OS record)
2. **Generate** — Prep brief, topic areas, STAR stories, technical checklist, mock prompts, cheat sheet, follow-up templates
3. **Sync** — Push to Notion, linked to Job_Search_OS record
4. **Record** — Persist `InterviewPrep` records with artifact types

---

### 5.12 Environment / Bootstrap Workflow

**Validates: Requirements 27, 34**

#### Pipeline Steps

1. **Load Profile** — Read setup profile by name from config
2. **Execute Steps** — Clone repos, create folders, generate starter files, init directories, create `.env.example`, install/document deps
3. **Handle Failures** — Continue on step failure, record as PARTIAL_SUCCESS
4. **Report** — Generate bootstrap report via ReportEngine
5. **Record** — Persist `BootstrapRun` record

#### Safety

- Never overwrites existing files/directories unless `--force` flag is set
- Each step is independently checkpointed

---

### 5.13 Notion Maintenance Workflow

**Validates: Requirements 28, 34**

#### Pipeline Steps

1. **Inspect** — Scan configured Notion pages/databases for issues (stale, duplicate, incomplete, inconsistent)
2. **Plan** — Generate remediation plan (dedup, status update, archive, property repair, template append)
3. **Execute** — Apply fixes (or log-only in dry-run mode)
4. **Report** — Generate maintenance summary
5. **Audit** — Record all actions in Audit_Log

#### Dry-Run Guarantee

In dry-run mode, the inspection and planning phases run identically to live mode. The execution phase logs all planned actions but makes zero Notion API calls. The report is identical except actions show "planned" instead of "applied".

---

### 5.14 Personal Command Center Workflow

**Validates: Requirements 29, 34**

#### Pipeline Steps

1. **Aggregate** — Query DB for: open tasks, calendar items, study status (Learning_Pipeline), job pipeline status (Job_Search_OS), reminders, unfinished work (Weekly_Review)
2. **Prioritize** — Generate today's priorities, deep work suggestions, recommended next actions
3. **Compose** — Build command-center page content
4. **Publish** — Upsert Notion command-center page (idempotent on date)
5. **Email** — Optionally send morning digest

#### Loose Coupling

The command center reads only from the database. It imports zero workflow modules. If a producer workflow hasn't run yet, the corresponding section shows "No data available."

---

## 6. Data Model / Persistence Design

### Entity Relationship Diagram

```mermaid
erDiagram
    WORKFLOW_RUN {
        int id PK
        string workflow_name
        datetime start_time
        datetime end_time
        string status
        string input_params_hash
        string error_details
    }

    AUDIT_LOG {
        int id PK
        string workflow_name
        int run_id FK
        string action_type
        string target_entity
        datetime timestamp
        string outcome
        text file_paths
        text user_prompts
        text source_inputs
        text notion_pages
        string pipeline_stage
    }

    NOTION_SYNC_STATE {
        int id PK
        string item_id UK
        string notion_page_id
        string sync_status
        datetime last_synced
    }

    NOTION_SYNC_QUEUE {
        int id PK
        string source_workflow
        string source_id
        string sync_type
        text payload
        string status
        string notion_page_id
        string error_message
    }

    JOB {
        int id PK
        string company
        string role
        string job_url UK
        string source
        string work_mode
        date discovery_date
        string pipeline_stage
    }

    APPLICATION_ATTEMPT {
        int id PK
        int job_id FK
        string applicant_id
        string apply_type
        datetime timestamp
        string status
        string failure_reason
        bool login_required
        bool account_created
        bool resume_attached
        text notes
        string screenshot_path
    }

    LEARNED_FIELD_ANSWER {
        int id PK
        string applicant_id
        string field_label_pattern
        string answer_value
        string confidence
        datetime created_at
        datetime last_used
    }

    SUBMISSION_LEDGER {
        int id PK
        string job_id FK
        string job_title
        string company
        string apply_type
        string job_url
        datetime timestamp
    }

    PROCESSED_BOOK {
        int id PK
        string title
        string original_filename
        string split_mode
        string processing_status
        string downstream_sync_status
    }

    BOOK_CHUNK {
        int id PK
        int book_id FK
        int chunk_index
        int page_start
        int page_end
        string file_path
        string processing_status
    }

    NOTEBOOK_GENERATION {
        int id PK
        int book_id FK
        string artifact_type
        string generation_status
        string output_file_path
        string notion_sync_status
    }

    STUDY_UNIT {
        int id PK
        string source_type
        int source_id
        string unit_type
        text content_summary
        string progress_status
    }

    STUDY_PROGRESS {
        int id PK
        int study_unit_id FK
        string from_status
        string to_status
        datetime timestamp
    }

    DAILY_SUMMARY_RUN {
        int id PK
        date target_date UK
        datetime run_timestamp
        string status
        text adapters_used
        text adapters_failed
        text artifact_paths
    }

    NORMALIZED_ACTIVITY {
        int id PK
        int run_id FK
        string source_adapter
        string activity_type
        text content
        datetime timestamp
        string topic
        string project
        string dedup_hash UK
    }

    MEETING {
        int id PK
        string title
        date meeting_date
        text attendees
        string meeting_type
        string project
        string source_path
        string processing_status
    }

    MEETING_ACTION_ITEM {
        int id PK
        int meeting_id FK
        text description
        string owner
        date deadline
        string status
        text follow_up_notes
    }

    WEEKLY_REVIEW {
        int id PK
        string target_week
        datetime run_timestamp
        string status
        text artifact_paths
    }

    CONTENT_CAPTURE {
        int id PK
        string source_type
        string topic
        string classification
        string content_hash UK
        string notion_page_id
        datetime created_at
    }

    INTERVIEW_PREP {
        int id PK
        int job_id FK
        string artifact_type
        datetime generated_at
        string file_path
        string notion_sync_status
    }

    BOOTSTRAP_RUN {
        int id PK
        string profile_name
        string target_env
        datetime run_timestamp
        int steps_completed
        int steps_failed
        string report_path
    }

    NOTION_MAINTENANCE_RUN {
        int id PK
        datetime run_timestamp
        string mode
        int issues_detected
        int actions_applied
        string summary_report_path
    }

    COMMAND_CENTER_OUTPUT {
        int id PK
        date target_date
        datetime generated_at
        string notion_page_id
        string email_status
    }

    WORKFLOW_RUN ||--o{ AUDIT_LOG : "has"
    JOB ||--o{ APPLICATION_ATTEMPT : "has"
    JOB ||--o{ SUBMISSION_LEDGER : "has"
    JOB ||--o{ INTERVIEW_PREP : "has"
    PROCESSED_BOOK ||--o{ BOOK_CHUNK : "has"
    PROCESSED_BOOK ||--o{ NOTEBOOK_GENERATION : "has"
    STUDY_UNIT ||--o{ STUDY_PROGRESS : "has"
    DAILY_SUMMARY_RUN ||--o{ NORMALIZED_ACTIVITY : "has"
    MEETING ||--o{ MEETING_ACTION_ITEM : "has"
```

### SQLAlchemy Model Example

```python
# core/models.py
from sqlalchemy import String, Integer, DateTime, Text, ForeignKey, Date
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime
from automation_platform.core.database import Base

class WorkflowRun(Base):
    __tablename__ = "workflow_run"

    id: Mapped[int] = mapped_column(primary_key=True)
    workflow_name: Mapped[str] = mapped_column(String(100), index=True)
    start_time: Mapped[datetime] = mapped_column(DateTime)
    end_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(30))
    input_params_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)

    audit_entries: Mapped[list["AuditLog"]] = relationship(back_populates="run")

class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    workflow_name: Mapped[str] = mapped_column(String(100), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("workflow_run.id"))
    action_type: Mapped[str] = mapped_column(String(50))
    target_entity: Mapped[str | None] = mapped_column(String(200), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    outcome: Mapped[str] = mapped_column(String(30))
    file_paths: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_prompts: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_inputs: Mapped[str | None] = mapped_column(Text, nullable=True)
    notion_pages: Mapped[str | None] = mapped_column(Text, nullable=True)
    pipeline_stage: Mapped[str | None] = mapped_column(String(50), nullable=True)

    run: Mapped["WorkflowRun"] = relationship(back_populates="audit_entries")
```

---

## 7. Filesystem / Storage Design

### Directory Structure (Runtime)

```
automation-platform/
├── data/
│   ├── linkedin/
│   │   ├── input/                          # (unused — LinkedIn reads from web)
│   │   └── output/
│   │       ├── screenshots/
│   │       └── traces/
│   ├── book_preparation/
│   │   ├── input/                          # Drop PDFs here
│   │   └── output/
│   │       └── {book_title}/
│   │           ├── original.pdf
│   │           ├── chunk_001.pdf
│   │           ├── chunk_002.pdf
│   │           └── manifest.json
│   ├── notebooklm/
│   │   ├── input/                          # (reads from DB — book_preparation output)
│   │   └── output/
│   │       └── {book_title}/
│   │           ├── report.md
│   │           ├── audio_overview.mp3
│   │           ├── infographic.png
│   │           └── slide_deck.pdf
│   ├── daily_synthesis/
│   │   ├── input/
│   │   │   ├── chatgpt_exports/            # ChatGPT JSON exports
│   │   │   └── kiro_history/               # Kiro IDE history files
│   │   └── output/
│   │       └── {date}/
│   │           ├── daily_summary.md
│   │           ├── standup.md
│   │           └── jira_update.md
│   ├── meeting_to_action/
│   │   ├── input/                          # Transcripts, notes, markdown
│   │   └── output/
│   │       └── {meeting_date}_{title}/
│   │           ├── summary.md
│   │           ├── action_items.md
│   │           └── jira_updates.md
│   ├── learning_pipeline/
│   │   ├── input/                          # Manual notes
│   │   └── output/
│   │       └── {book_title}/
│   │           ├── reading_plan.md
│   │           ├── quiz.md
│   │           └── flashcards.md
│   ├── job_search_os/
│   │   ├── input/                          # Manual job saves, recruiter notes
│   │   └── output/
│   │       └── pipeline_report.md
│   ├── weekly_review/
│   │   ├── input/                          # (reads from DB)
│   │   └── output/
│   │       └── week_{iso_week}/
│   │           └── weekly_review.md
│   ├── content_capture/
│   │   ├── input/                          # Voice notes, markdown, exports
│   │   └── output/
│   │       └── entries/
│   ├── interview_prep/
│   │   ├── input/                          # (reads from DB — job_search_os)
│   │   └── output/
│   │       └── {company}_{role}/
│   │           ├── prep_brief.md
│   │           ├── star_stories.md
│   │           ├── tech_checklist.md
│   │           └── mock_prompts.md
│   ├── bootstrap/
│   │   ├── input/                          # Setup profiles
│   │   └── output/
│   │       └── bootstrap_report.md
│   ├── notion_maintenance/
│   │   ├── input/                          # (reads from Notion API)
│   │   └── output/
│   │       └── maintenance_report.md
│   └── command_center/
│       ├── input/                          # (reads from DB)
│       └── output/
│           └── {date}_command_center.md
├── reports/                                # Cross-workflow reports
│   ├── linkedin_recon_20250101_120000.json
│   ├── daily_synthesis_20250101.json
│   └── weekly_review_2025_W01.json
├── logs/
│   ├── linkedin_20250101.log
│   ├── daily_synthesis_20250101.log
│   └── platform_20250101.log
└── config/
    ├── platform.toml
    └── profiles/
        ├── derrick.toml
        └── andre.toml
```

### StorageManager Path Resolution

```python
class StorageManager:
    def workflow_input(self, workflow_name: str) -> Path:
        return self._base / "data" / workflow_name / "input"

    def workflow_output(self, workflow_name: str) -> Path:
        return self._base / "data" / workflow_name / "output"

    def validate_path(self, path: Path, workflow_name: str) -> None:
        allowed = self._base / "data" / workflow_name
        if not path.resolve().is_relative_to(allowed.resolve()):
            raise PermissionError(
                f"Path {path} escapes {workflow_name}'s directory boundary"
            )
```

---

## 8. Config Design

### Config Layers (Priority: highest wins)

```
Layer 4: Learned Runtime Data     ← DB-backed (field memory, cached answers)
Layer 3: Workflow-Specific Config  ← config/profiles/{user}.toml [workflow sections]
Layer 2: User Profile Config       ← config/profiles/{user}.toml [global sections]
Layer 1: Static Platform Defaults  ← config/platform.toml
Layer 0: Pydantic Field Defaults   ← Code defaults in Pydantic models
```

### Environment Variable Overrides

All Pydantic Settings fields support env var override with prefix `AUTOPLATFORM_`:

```bash
export AUTOPLATFORM_DB_PATH=/custom/path/platform.db
export AUTOPLATFORM_NOTION_API_KEY=secret-xxx
export AUTOPLATFORM_SMTP_PASSWORD=secret-yyy
export AUTOPLATFORM_GITHUB_TOKEN=ghp_xxx
```

### Secrets Policy

Secrets are **never** stored in config files. They are resolved exclusively from:
1. Environment variables (primary)
2. `.env` file loaded by Pydantic Settings (development convenience)

The `.env` file is gitignored. `.env.example` documents required variables.

### Profile Config Example (`config/profiles/derrick.toml`)

```toml
[user]
name = "derrick"
email = "goldenderrick24@gmail.com"

[linkedin]
max_pages = 3
max_scan = 20
max_apply = 5
us_only = true
headless = false
resume_pdf_path = "DGOLDEN-SSWE-.pdf"
profile_dir = ".playwright-profile-derrick"
exclude_companies = ["Grafana Labs"]

[linkedin.custom_answers]
"located.*USA" = "Yes"
"visa.*sponsor" = "No"
"salary.*expectation" = "$170,000"

[daily_synthesis]
sources = ["chatgpt", "git", "gitlab", "github"]

[weekly_review]
email_digest = true
email_recipients = ["goldenderrick24@gmail.com"]
```

---

## 9. Reporting Design

### Report Types

| Report Type | Format | Delivery | Workflows |
|---|---|---|---|
| Workflow Run Summary | JSON | File | All |
| LinkedIn Recon Report | JSON + Markdown | File, Email | LinkedIn |
| Daily Summary | Markdown | File, Notion, Email | Daily Synthesis |
| Weekly Review | Markdown | File, Notion, Email | Weekly Review |
| Meeting Summary | Markdown | File, Notion | Meeting-to-Action |
| Book Manifest | JSON | File | Book Preparation |
| Maintenance Report | Markdown | File, Notion | Notion Maintenance |
| Command Center | Markdown | Notion, Email | Command Center |
| Bootstrap Report | Markdown | File | Bootstrap |
| Pipeline Report | Markdown | File, Notion | Job Search OS |
| Audit Export | JSON | File | Platform |

### ReportEngine Implementation

```python
class ReportEngine:
    def __init__(self, storage: StorageManager, email_service: EmailService | None = None):
        self._storage = storage
        self._email = email_service

    def export_json(self, data: Any, workflow_name: str, label: str = "") -> Path:
        """Serialize to JSON with consistent formatting."""
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"{workflow_name}_{label}_{ts}.json" if label else f"{workflow_name}_{ts}.json"
        path = self._storage.reports_dir() / filename
        path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        return path

    def generate_markdown(self, data: dict, template_name: str) -> str:
        """Generate markdown from structured data using simple template substitution."""
        # Templates are embedded as string constants — no Jinja dependency needed
        ...

    async def send_report(self, report_path: Path, recipients: list[str], subject: str) -> None:
        if self._email:
            self._email.send(
                to=recipients,
                subject=subject,
                body=f"Report attached: {report_path.name}",
                attachments=[report_path],
            )
```

### Report Naming Convention

`{workflow_name}_{optional_label}_{timestamp}.{format}`

Examples:
- `linkedin_recon_20250115_143022.json`
- `daily_synthesis_20250115.md`
- `weekly_review_2025_W03.md`
- `notion_maintenance_dryrun_20250115_090000.md`

---

## 10. Error Handling and Observability Design

### Standard Status Codes

```python
class WorkflowStatus(str, enum.Enum):
    SUCCESS = "SUCCESS"                     # All steps completed
    FAILED = "FAILED"                       # Unrecoverable failure
    RETRYABLE_FAILURE = "RETRYABLE_FAILURE" # Transient failure, retry may help
    USER_INPUT_REQUIRED = "USER_INPUT_REQUIRED"  # Blocked on user action
    SKIPPED = "SKIPPED"                     # Step intentionally skipped
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"     # Some steps failed, others succeeded
```

### Error Categories and Handling

| Error Category | Examples | Default Handling |
|---|---|---|
| Browser Timeout | Page load timeout, selector not found | RETRYABLE_FAILURE (3 retries) |
| Selector Change | NotebookLM UI changed, ATS form restructured | RETRYABLE_FAILURE → FAILED after retries |
| API Failure | Notion 500, GitHub rate limit | RETRYABLE_FAILURE with backoff |
| Missing Config | Required field not set, secret not found | FAILED immediately with descriptive error |
| Network Error | DNS failure, connection refused | RETRYABLE_FAILURE (3 retries) |
| File System Error | Permission denied, disk full | FAILED immediately |
| User Input Needed | Unknown field, CAPTCHA, email verification | USER_INPUT_REQUIRED (pause workflow) |
| Partial Failure | 3/5 source adapters failed | PARTIAL_SUCCESS (continue with available) |

### Retry Strategy

```python
class RetryHandler:
    async def execute(self, operation, step_name: str) -> StepResult:
        for attempt in range(1, self._max_retries + 1):
            result = await operation()
            if result.status != WorkflowStatus.RETRYABLE_FAILURE:
                return result
            delay = self._backoff_base ** attempt
            logger.warning(
                "Retry %d/%d for %s (delay: %.1fs): %s",
                attempt, self._max_retries, step_name, delay, result.message,
            )
            await asyncio.sleep(delay)
        return StepResult(
            status=WorkflowStatus.FAILED,
            message=f"Exhausted {self._max_retries} retries for {step_name}",
            error_details=[r.message for r in attempt_results],
        )
```

### Checkpoint-Based Resumability

```python
class CheckpointManager:
    """Records completed steps in the DB for resume support."""

    def __init__(self, session: Session, run_id: int) -> None: ...

    def record_checkpoint(self, step_name: str, data: dict | None = None) -> None:
        """Mark a step as completed."""
        ...

    def get_last_checkpoint(self) -> str | None:
        """Return the name of the last completed step, or None."""
        ...

    def should_skip(self, step_name: str) -> bool:
        """True if this step was already completed in a prior run."""
        ...
```

### Observability

- **Structured logging**: Every log entry includes `workflow_name`, `run_id`, `step_name`, `timestamp`
- **Audit trail**: Every significant action recorded in `audit_log` table
- **Per-workflow log files**: `logs/{workflow_name}_{date}.log`
- **Console output**: Structured logs also emitted to stdout for interactive use
- **Error context**: All errors include workflow name, step name, error type, and stack trace

---

## 11. Notion Integration Design

### Notion Database Architecture

The platform uses Notion as a **read-friendly dashboard layer** — the database is the source of truth, Notion is a view.

| Notion Database | Populated By | Content |
|---|---|---|
| Daily Journal | Daily Synthesis | Daily summaries, standup updates |
| Weekly Reviews | Weekly Review | Weekly summaries, wins, blockers |
| Book Library | Book Preparation + NotebookLM | Books, chunks, generated artifacts |
| Study Tracker | Learning Pipeline | Study units, progress, reading plans |
| Job Pipeline | Job Search OS | Jobs by stage, applications, outcomes |
| Meeting Notes | Meeting-to-Action | Meeting summaries, action items |
| Knowledge Base | Content Capture | Tagged knowledge entries |
| Interview Prep | Interview Prep | Prep briefs linked to jobs |
| Command Center | Command Center | Daily prioritized view |

### Sync Strategy

1. **Queue-based**: Workflows insert `NotionSyncRequest` rows; Notion Sync workflow processes the queue
2. **Incremental**: `NotionSyncState` tracks last-synced timestamp per item; only changed items are synced
3. **Idempotent**: Upsert by unique key (date for daily/weekly, content hash for content capture, job URL for pipeline)
4. **Dry-run**: All sync payloads can be generated and logged without sending to Notion

### NotionPublisher Page Structure

```python
# Example: Creating a daily summary page
async def publish_daily_summary(self, date: str, summary: str, standup: str) -> str:
    blocks = [
        {"type": "heading_2", "text": f"Daily Summary — {date}"},
        {"type": "paragraph", "text": summary},
        {"type": "divider"},
        {"type": "heading_3", "text": "Standup Update"},
        {"type": "paragraph", "text": standup},
    ]
    page_id = await self.notion.create_page(
        parent_id=self.daily_journal_db_id,
        title=f"Daily Summary — {date}",
        content_blocks=blocks,
    )
    self.notion.track_sync(item_id=f"daily_{date}", notion_page_id=page_id)
    return page_id
```

### Cross-Workflow Notion Usage

```mermaid
flowchart TD
    BP[Book Preparation] -->|sync request| Q[(Notion Sync Queue)]
    NLM[NotebookLM] -->|sync request| Q
    DS[Daily Synthesis] -->|sync request| Q
    MTA[Meeting-to-Action] -->|sync request| Q
    LP[Learning Pipeline] -->|sync request| Q
    JSO[Job Search OS] -->|sync request| Q
    WR[Weekly Review] -->|sync request| Q
    CC[Content Capture] -->|sync request| Q
    IP[Interview Prep] -->|sync request| Q
    CMD[Command Center] -->|sync request| Q
    NM[Notion Maintenance] -->|direct API| Notion[Notion API]
    Q --> NS[Notion Sync Workflow]
    NS -->|API calls| Notion
```

---

## 12. CLI and Operational Design

### Typer App Structure

```python
# cli/app.py
import typer

app = typer.Typer(name="autoplatform", help="Personal Automation Platform")

# Platform commands
app.add_typer(platform_app, name="platform")

# Workflow subcommands
app.add_typer(linkedin_app, name="linkedin")
app.add_typer(books_app, name="books")
app.add_typer(notebooklm_app, name="notebooklm")
app.add_typer(notion_sync_app, name="notion-sync")
app.add_typer(daily_summary_app, name="daily-summary")
app.add_typer(meeting_app, name="meeting")
app.add_typer(learning_app, name="learning")
app.add_typer(job_search_app, name="job-search")
app.add_typer(weekly_review_app, name="weekly-review")
app.add_typer(content_capture_app, name="content-capture")
app.add_typer(interview_prep_app, name="interview-prep")
app.add_typer(bootstrap_app, name="bootstrap")
app.add_typer(notion_maintenance_app, name="notion-maintenance")
app.add_typer(command_center_app, name="command-center")
```

### Command Examples

```bash
# Platform commands
autoplatform platform init                    # Initialize DB + directories
autoplatform platform status                  # Show workflow run history
autoplatform platform report --workflow linkedin --last 5
autoplatform platform run-all-pending         # Run all workflows with pending work

# LinkedIn (backward-compatible flags)
autoplatform linkedin run --applicant derrick --us-only
autoplatform linkedin run --applicant derrick --recon-only
autoplatform linkedin run --applicant derrick --live --confirm --max-submit 5

# Daily synthesis
autoplatform daily-summary run                # Today
autoplatform daily-summary run --date 2025-01-14

# Weekly review
autoplatform weekly-review run                # Current week
autoplatform weekly-review run --week 2025-W03 --email

# Books
autoplatform books process                    # Process all new PDFs in input/
autoplatform books status                     # Show processing status

# Notion maintenance
autoplatform notion-maintenance run           # Dry-run (default)
autoplatform notion-maintenance run --live    # Apply fixes

# Command center
autoplatform command-center generate          # Today
autoplatform command-center generate --email

# Bootstrap
autoplatform bootstrap run --profile default
```

### CLI Design Principles

1. **Subcommand per workflow** — Each workflow gets its own Typer group
2. **Typed arguments** — Typer infers types from Python annotations
3. **Auto-generated help** — `--help` on any command shows usage
4. **Consistent flags** — `--dry-run`, `--email`, `--date`, `--applicant` used consistently
5. **Backward compatibility** — LinkedIn flags map to the same behavior as `pw_autofill`
6. **`global-cli-commands.md` updates** — Per operating policy, all reusable commands are documented

---

## 13. Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Round-Trip Properties

These properties verify that serialization/deserialization cycles preserve data integrity across the platform's key data types.

### Property 1: Configuration Round-Trip

*For any* valid `PlatformConfig` or `WorkflowConfig` object, serializing to dict via `.model_dump()` then reconstructing via the model constructor SHALL produce an object equivalent to the original.

**Validates: Requirements 2.6**

### Property 2: Report JSON Round-Trip

*For any* report data structure produced by a workflow, serializing to JSON via `ReportEngine.export_json()` then parsing back with `json.loads()` SHALL produce data equivalent to the original report.

**Validates: Requirements 6.4**

### Property 3: ActivityModel Round-Trip

*For any* `ActivityModel` entry with valid activity type, content, timestamp, topic, and project, serializing to dict then reconstructing SHALL produce an equivalent entry.

**Validates: Requirements 12.5**

### Property 4: Learned Field Memory Round-Trip

*For any* `(field_label, answer)` pair written to `LearnedFieldMemory`, reading back by the same normalized field label key SHALL return the original answer value.

**Validates: Requirements 16.6**

### Property 5: PDF Split Round-Trip

*For any* valid multi-page PDF, splitting into chunks (by chapters or by page count) then concatenating the chunks in page order SHALL produce page content equivalent to the original PDF.

**Validates: Requirements 17.6**

### Property 6: Workflow Run DB Round-Trip

*For any* `WorkflowRun` record with valid workflow name, timestamps, status, and error details, persisting to the database then reading back by run ID SHALL return all original fields unchanged.

**Validates: Requirements 30.5**

---

### State Machine Properties

These properties verify that state transitions are enforced correctly and invalid transitions are rejected.

### Property 7: Study Unit Valid Transitions Only

*For any* `StudyUnit` and *any* sequence of status transition attempts, the system SHALL accept only transitions that follow the valid state machine (unread→in_progress, in_progress→reviewed, in_progress→skipped, reviewed→mastered, reviewed→revisit_later, revisit_later→in_progress, skipped→in_progress) and reject all others, leaving the status unchanged on rejection.

**Validates: Requirements 22.6**

### Property 8: Pipeline Stage Valid Transitions Only

*For any* job record and *any* sequence of `PipelineStage` transition attempts, the system SHALL accept only transitions that follow the valid state machine (saved→shortlisted, shortlisted→applied, applied→recruiter_contact, applied→rejected, etc.) and reject all others, leaving the stage unchanged on rejection.

**Validates: Requirements 23.7**

---

### Deduplication Properties

These properties verify that deduplication logic correctly eliminates duplicates without losing unique entries.

### Property 9: Activity Deduplication Invariant

*For any* list of `ActivityModel` entries (including intentional duplicates), after deduplication by content hash, the output list SHALL contain no two entries with the same `dedup_hash`, and the output size SHALL be less than or equal to the input size.

**Validates: Requirements 11.1**

### Property 10: Job Deduplication Invariant

*For any* list of job records (including duplicates), after deduplication by `(company_normalized, role_normalized, url_domain)`, the output list SHALL contain no two jobs with the same deduplication key, and the output size SHALL be less than or equal to the input size.

**Validates: Requirements 23.3**

### Property 11: Content Hash Deduplication Invariant

*For any* list of content capture entries (including duplicates), after deduplication by content hash, the output list SHALL contain no two entries with the same hash, and duplicates SHALL be logged and skipped without error.

**Validates: Requirements 25.5, 25.6**

### Property 12: Submission Ledger Prevents Duplicates

*For any* job ID already recorded in the `SubmissionLedger`, attempting to apply to that job again SHALL be skipped, and the ledger size SHALL not increase.

**Validates: Requirements 15.10**

---

### Clustering and Grouping Properties

### Property 13: Activity Clustering Correctness

*For any* list of `ActivityModel` entries with assigned topics, clustering by topic SHALL produce groups where every entry in a group shares the same topic key, and the total count of entries across all groups SHALL equal the deduplicated input count.

**Validates: Requirements 11.2**

---

### Security and Boundary Properties

### Property 14: Storage Path Containment

*For any* workflow name and *any* requested path (including path traversal attempts with `../`, absolute paths, and symbolic link targets), the `StorageManager.validate_path()` SHALL reject all paths that resolve outside the workflow's designated `data/{workflow_name}/` directory.

**Validates: Requirements 4.5**

---

### Metamorphic Properties

### Property 15: Meeting Action Item Extraction Does Not Fabricate

*For any* meeting transcript containing a known number of actionable statement markers, the extraction function SHALL produce an action item count less than or equal to the number of markers in the input.

**Validates: Requirements 21.6**

---

### Idempotence Properties

### Property 16: Daily Synthesis Rerun Idempotence

*For any* set of source activities and target date, running the Daily Synthesis workflow twice for the same date SHALL not create duplicate entries in the database — the record count for that date SHALL remain the same after the second run.

**Validates: Requirements 20.5**

### Property 17: Notion Maintenance Dry-Run Detection Equivalence

*For any* set of Notion database entries (mocked), running the maintenance inspection in dry-run mode SHALL produce the same issue detection report as running in live mode — the detected issues list SHALL be identical regardless of mode.

**Validates: Requirements 28.6**

---

### Structural Properties

### Property 18: Log Entry Structure Completeness

*For any* workflow name and log message, the structured log output SHALL contain a valid ISO timestamp, the log level, the workflow name, and the message text.

**Validates: Requirements 3.1**

---

## 14. Testing Strategy

### Testing Framework

- **pytest** as the test runner (Requirement 41.1)
- **Hypothesis** for property-based testing (Python's standard PBT library)
- **pytest-asyncio** for async test support
- **In-memory SQLite** for database tests (fast, isolated)
- **unittest.mock** for external service mocking (Notion API, SMTP, Playwright)

### Test Organization

```
tests/                                      # Core utility tests
├── conftest.py                             # Shared fixtures: in-memory DB, temp dirs, mock configs
├── test_config.py                          # ConfigManager unit + property tests
├── test_storage.py                         # StorageManager unit + property tests
├── test_retry.py                           # RetryHandler unit tests
├── test_reporting.py                       # ReportEngine unit + property tests
├── test_summarizer.py                      # Summarizer unit + property tests
├── test_source_adapters.py                 # SourceAdapter unit + property tests
├── test_file_manager.py                    # FileManager unit tests
├── test_database.py                        # DB round-trip property tests
├── test_email.py                           # EmailService unit tests (mocked SMTP)
└── test_safety.py                          # Encryption round-trip, confirmation logic

automation_platform/workflows/
├── linkedin/tests/
│   ├── test_gap_analysis.py                # analyze_gaps unit tests (migrated)
│   ├── test_gate_detector.py               # detect_account_gate unit tests (migrated)
│   ├── test_field_memory.py                # LearnedFieldMemory property tests
│   ├── test_filler.py                      # Form filler unit tests
│   └── test_ledger.py                      # SubmissionLedger property tests
├── book_preparation/tests/
│   ├── test_splitter.py                    # PDF split round-trip property tests
│   └── test_manifest.py                    # BookManifest serialization tests
├── daily_synthesis/tests/
│   ├── test_normalizer.py                  # Activity normalization + dedup property tests
│   ├── test_composer.py                    # Summary generation unit tests
│   └── test_idempotence.py                 # Rerun idempotence property tests
├── meeting_to_action/tests/
│   ├── test_extractor.py                   # Action item extraction metamorphic property tests
│   └── test_merge.py                       # Rerun merge unit tests
├── learning_pipeline/tests/
│   ├── test_progress_tracker.py            # StudyUnit state machine property tests
│   └── test_study_generator.py             # Study unit generation unit tests
├── job_search_os/tests/
│   ├── test_pipeline_tracker.py            # PipelineStage state machine property tests
│   └── test_deduplicator.py                # Job dedup property tests
├── content_capture/tests/
│   └── test_dedup.py                       # Content hash dedup property tests
├── notion_maintenance/tests/
│   └── test_dry_run.py                     # Dry-run equivalence property tests
└── ... (other workflows follow same pattern)
```

### Property-Based Testing Configuration

Each property test uses **Hypothesis** with a minimum of 100 examples:

```python
from hypothesis import given, settings, strategies as st

@settings(max_examples=100)
@given(
    workflow_name=st.text(min_size=1, max_size=50, alphabet=st.characters(whitelist_categories=("L", "N"))),
    status=st.sampled_from(["SUCCESS", "FAILED", "PARTIAL_SUCCESS"]),
    error_details=st.text(max_size=500) | st.none(),
)
def test_workflow_run_db_round_trip(workflow_name, status, error_details, db_session):
    """Feature: automation-platform, Property 6: Workflow Run DB Round-Trip"""
    ...
```

### Property Test Tag Format

Every property test includes a docstring tag:

```
Feature: automation-platform, Property {N}: {property_title}
```

### Dual Testing Approach

| Test Type | Purpose | Coverage |
|---|---|---|
| **Unit tests** | Specific examples, edge cases, error conditions | Error paths, integration points, specific scenarios |
| **Property tests** | Universal properties across all valid inputs | Round-trips, invariants, state machines, dedup, metamorphic |

**Unit tests** focus on:
- Error handling paths (missing config, DB failures, API errors)
- Specific integration scenarios (LinkedIn Easy Apply vs external ATS)
- Edge cases (empty inputs, boundary values)
- Migrated tests from `tests/test_linkedin_unit.py`

**Property tests** focus on:
- All 18 correctness properties defined above
- Comprehensive input coverage through Hypothesis generators
- Catching edge cases that example-based tests miss

### Test Execution

```bash
# Run all tests
pytest

# Run only property tests
pytest -m property

# Run specific workflow tests
pytest automation_platform/workflows/linkedin/tests/

# Run core utility tests
pytest tests/

# Run with verbose output
pytest -v --tb=short
```

---

## 15. Incremental Implementation Plan

### Phase 1: Foundational Platform Infrastructure (Priority 1)

**Goal:** Shared core package that all workflows depend on.

1. Create `pyproject.toml` with all dependencies
2. Implement `core/config.py` — ConfigManager with Pydantic Settings
3. Implement `core/logging.py` — Structured per-workflow logger
4. Implement `core/storage.py` — StorageManager with path validation
5. Implement `core/retry.py` — WorkflowStatus enum + RetryHandler
6. Implement `core/database.py` + `core/models.py` — SQLAlchemy base + shared models
7. Implement `core/workflow_runner.py` — WorkflowRunner protocol + CheckpointManager
8. Implement `core/safety.py` — Confirmation prompts, dry-run, encryption
9. Implement `core/file_manager.py` — Artifact registration
10. Set up Alembic for migrations
11. Write core utility tests
12. Implement `cli/app.py` + `cli/platform_commands.py` — `init`, `status`

### Phase 2: LinkedIn Workflow Migration (Priority 2)

**Goal:** Migrate `pw_autofill/` into the platform as the first workflow.

1. Create `workflows/linkedin/` package structure
2. Migrate `ApplicantConfig` to Pydantic model (`applicant.py`)
3. Migrate `ApplicantProfile` + registry (`applicant.py`)
4. Migrate `fields.py` (minimal changes)
5. Migrate `filler.py` → use core RetryHandler
6. Migrate `scraper.py` → use core BrowserManager
7. Migrate `linkedin.py` → `linkedin_pipeline.py`
8. Migrate `ledger.py` → DB-backed SubmissionLedger
9. Implement `field_memory.py` — LearnedFieldMemory
10. Implement `gate_detector.py` — Account gate detection
11. Define LinkedIn DB models (`models.py`)
12. Implement `runner.py` — LinkedInWorkflowRunner
13. Implement `cli/linkedin_commands.py` — Backward-compatible flags
14. Migrate `tests/test_linkedin_unit.py`
15. Write property tests for field memory and ledger round-trips

### Phase 3: Reporting and Persistence (Priority 3)

**Goal:** Shared reporting and email delivery.

1. Implement `core/reporting.py` — ReportEngine (JSON, markdown)
2. Implement `core/email.py` — EmailService (SMTP)
3. Implement `core/browser.py` — BrowserManager
4. Write report round-trip property tests
5. Write email unit tests (mocked SMTP)

### Phase 4: Book Preparation (Priority 4)

**Goal:** PDF processing pipeline.

1. Create `workflows/book_preparation/` package
2. Implement `splitter.py` — Chapter-based + page-based splitting
3. Implement `metadata.py` — Title detection
4. Define BookManifest, ProcessedBook, BookChunk models
5. Implement `runner.py`
6. Implement `cli/books_commands.py`
7. Write PDF split round-trip property tests

### Phase 5: NotebookLM Scaffolding (Priority 5)

**Goal:** Browser automation for NotebookLM (brittle — isolated).

1. Create `workflows/notebooklm/` package
2. Implement `browser_automation.py` — Upload, trigger, download
3. Define NotebookGeneration models
4. Implement `runner.py` with RETRYABLE_FAILURE handling
5. Implement `cli/notebooklm_commands.py`

### Phase 6: Notion Sync Foundations (Priority 6)

**Goal:** Generic Notion sync engine.

1. Implement `core/notion.py` — NotionPublisher
2. Create `workflows/notion_sync/` package
3. Define NotionSyncRequest, NotionSyncState models
4. Implement `sync_engine.py` — Queue processing
5. Implement `runner.py`
6. Implement `cli/notion_sync_commands.py`

### Phase 7: Daily Synthesis (Priority 7-8)

**Goal:** Source ingestion, normalization, summary generation.

1. Implement `core/source_adapters/` — Base + concrete adapters
2. Implement `core/summarizer.py` — Dedup, cluster, markdown
3. Create `workflows/daily_synthesis/` package
4. Implement ingestion, normalizer, composer
5. Define DailySummaryRun, NormalizedActivity models
6. Implement `runner.py` with graceful degradation
7. Write dedup and clustering property tests
8. Write idempotence property tests

### Phase 8: Weekly Review + Meeting-to-Action (Priority 9)

**Goal:** Cross-workflow aggregation and meeting processing.

1. Create `workflows/weekly_review/` and `workflows/meeting_to_action/`
2. Implement aggregator, extractor
3. Define Meeting, MeetingActionItem, WeeklyReview models
4. Implement runners
5. Write extraction metamorphic property tests

### Phase 9: Learning Pipeline (Priority 10)

**Goal:** Study system with progress tracking.

1. Create `workflows/learning_pipeline/` package
2. Implement study_generator, progress_tracker
3. Define StudyUnit, StudyProgress models
4. Implement state machine with valid transition enforcement
5. Write state machine property tests

### Phase 10: Job Search OS + Interview Prep (Priority 11)

**Goal:** Job pipeline management and interview preparation.

1. Create `workflows/job_search_os/` and `workflows/interview_prep/`
2. Implement pipeline_tracker, deduplicator, generator
3. Define Job, ApplicationAttempt models (shared with LinkedIn)
4. Implement runners
5. Write pipeline stage property tests and job dedup property tests

### Phase 11: Content Capture + Command Center (Priority 12)

**Goal:** Knowledge management and daily dashboard.

1. Create `workflows/content_capture/` and `workflows/command_center/`
2. Implement classifier, aggregator
3. Define ContentCapture, CommandCenterOutput models
4. Implement runners
5. Write content dedup property tests

### Phase 12: Notion Maintenance (Priority 13)

**Goal:** Automated Notion workspace cleanup.

1. Create `workflows/notion_maintenance/` package
2. Implement inspector, fixer
3. Define NotionMaintenanceRun models
4. Implement runner with dry-run default
5. Write dry-run equivalence property tests

### Phase 13: Bootstrap (Priority 14)

**Goal:** Environment setup automation.

1. Create `workflows/bootstrap/` package
2. Implement setup_executor
3. Define BootstrapRun models
4. Implement runner with PARTIAL_SUCCESS handling

### Phase 14: Hardening (Priority 15)

**Goal:** Production readiness.

1. Implement `core/provider_adapters/` — GitHub, GitLab, Jira, Notion
2. Add checkpoint-based resumability to all workflows
3. Add encryption for sensitive data (veteran/disability status)
4. Comprehensive error handling audit
5. Performance profiling for large datasets
6. Update `global-cli-commands.md` with all new commands
7. Final integration testing across producer/consumer chains

---

## 16. Risks and Tradeoffs

### High-Risk Areas

| Risk | Impact | Mitigation |
|---|---|---|
| **NotebookLM UI brittleness** | Browser automation breaks on any UI change | Isolate in `browser_automation.py`; RETRYABLE_FAILURE with selector details; screenshot on failure |
| **LinkedIn rate limiting / detection** | Account suspension, IP blocking | Configurable delays, submission caps, persistent profiles, user confirmation before submit |
| **Notion API rate limits** | Sync failures during bulk operations | Queue-based sync with backoff; batch operations; incremental sync |
| **PDF splitting accuracy** | Chapter detection fails on poorly structured PDFs | Fallback to page-based splitting; manual override via manifest editing |
| **Source adapter fragility** | ChatGPT export format changes, API changes | Graceful degradation (skip failed adapters); adapter versioning |
| **SQLite concurrency** | Write contention if multiple workflows run simultaneously | WAL mode; short transactions; read-heavy design; upgrade path to PostgreSQL |
| **Scope creep** | 14 workflows is a lot of surface area | Strict phase ordering; each workflow independently shippable; skip non-critical workflows |

### Design Tradeoffs

| Decision | Benefit | Cost |
|---|---|---|
| SQLite over PostgreSQL | Zero ops, single file, easy backup | Limited concurrency, no server-side features |
| Monorepo over multi-repo | Single dependency manifest, shared types, atomic changes | Larger checkout, all-or-nothing CI |
| Database-mediated coupling over events | Simple, debuggable, queryable | Polling instead of push; no real-time reactivity |
| Typer over Click | Less boilerplate, type inference | Smaller ecosystem, fewer plugins |
| Queue-based Notion sync over direct publish | Decoupled, retryable, auditable | Extra indirection, slight latency |
| Pydantic Settings over dotenv | Type validation, nested models, env override | Learning curve, more verbose config classes |

### Fragile Integration Points

1. **LinkedIn → Job Search OS**: Application records must match by job URL. URL normalization is critical.
2. **Book Preparation → NotebookLM → Learning Pipeline**: Three-workflow chain. If book_preparation output format changes, downstream breaks.
3. **Daily Synthesis → Weekly Review → Command Center**: Three-level aggregation. Missing daily summaries produce incomplete weekly reviews.
4. **All workflows → Notion Sync**: Sync queue is a shared bottleneck. Queue processing order matters for dependent pages.

### Isolation Strategy

- Each workflow's browser automation is in a dedicated file (not shared)
- External API calls are behind provider adapters with consistent error handling
- Database schema changes use Alembic migrations — never manual DDL
- Notion sync is queue-based — workflow code never calls Notion API directly (except Notion Maintenance which needs direct inspection access)

---

## 17. Initial Skeleton Output

### Proposed Folder Tree (First Commit)

```
automation-platform/
├── pyproject.toml
├── README.md
├── alembic.ini
├── .env.example
├── .gitignore
├── alembic/
│   ├── env.py
│   └── versions/
│       └── 001_initial_schema.py
├── config/
│   ├── platform.toml
│   └── profiles/
│       ├── derrick.toml
│       └── andre.toml
├── automation_platform/
│   ├── __init__.py
│   ├── __main__.py
│   ├── cli/
│   │   ├── __init__.py
│   │   ├── app.py
│   │   └── platform_commands.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── logging.py
│   │   ├── storage.py
│   │   ├── retry.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── workflow_runner.py
│   │   ├── safety.py
│   │   └── file_manager.py
│   └── workflows/
│       ├── __init__.py
│       └── linkedin/
│           ├── __init__.py
│           ├── models.py
│           ├── runner.py
│           ├── applicant.py
│           ├── fields.py
│           ├── filler.py
│           ├── scraper.py
│           ├── linkedin_pipeline.py
│           ├── gate_detector.py
│           ├── field_memory.py
│           └── tests/
│               ├── __init__.py
│               ├── test_gap_analysis.py
│               └── test_gate_detector.py
├── tests/
│   ├── conftest.py
│   ├── test_config.py
│   ├── test_storage.py
│   ├── test_retry.py
│   └── test_database.py
├── data/
├── reports/
├── logs/
└── config/
```

### Initial Schema / Table List

**Phase 1 tables (core):**
1. `workflow_run` — Workflow execution records
2. `audit_log` — Action audit trail
3. `notion_sync_state` — Notion sync tracking
4. `notion_sync_queue` — Notion sync request queue
5. `file_artifact` — Registered file artifacts

**Phase 2 tables (LinkedIn):**
6. `job` — Job records
7. `application_attempt` — Application outcomes
8. `learned_field_answer` — Field memory
9. `submission_ledger` — Submission tracking

**Phase 4 tables (Books):**
10. `processed_book` — Book processing records
11. `book_chunk` — Book chunk records

**Phase 5 tables (NotebookLM):**
12. `notebook_generation` — Generated artifact records

**Phase 7 tables (Daily Synthesis):**
13. `daily_summary_run` — Daily synthesis runs
14. `normalized_activity` — Normalized activity entries

**Phase 8 tables (Meetings + Weekly):**
15. `meeting` — Meeting records
16. `meeting_action_item` — Extracted action items
17. `weekly_review` — Weekly review records

**Phase 9 tables (Learning):**
18. `study_unit` — Study units
19. `study_progress` — Progress transitions

**Phase 11 tables (Content + Command Center):**
20. `content_capture` — Content entries
21. `command_center_output` — Command center outputs

**Phase 10 tables (Interview + Bootstrap):**
22. `interview_prep` — Interview prep artifacts
23. `bootstrap_run` — Bootstrap execution records

**Phase 12 tables (Notion Maintenance):**
24. `notion_maintenance_run` — Maintenance run records

### Suggested Implementation Order

1. `core/retry.py` (WorkflowStatus enum — zero dependencies)
2. `core/config.py` (ConfigManager — depends on Pydantic Settings only)
3. `core/logging.py` (Logger — depends on config)
4. `core/storage.py` (StorageManager — depends on config)
5. `core/database.py` + `core/models.py` (DB — depends on config)
6. `core/workflow_runner.py` (Protocol — depends on retry, database)
7. `core/safety.py` (Safety — depends on config)
8. `core/file_manager.py` (FileManager — depends on database, storage)
9. `cli/app.py` + `cli/platform_commands.py` (CLI — depends on all core)
10. `workflows/linkedin/` (First workflow — depends on core)
11. `core/reporting.py` (ReportEngine — depends on storage, email)
12. `core/email.py` (EmailService — depends on config)
13. `core/browser.py` (BrowserManager — depends on config, storage)
14. Remaining workflows in phase order

### Dependencies (`pyproject.toml` excerpt)

```toml
[project]
name = "automation-platform"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "typer>=0.12.0",
    "pydantic>=2.5.0",
    "pydantic-settings>=2.1.0",
    "sqlalchemy>=2.0.0",
    "alembic>=1.13.0",
    "playwright>=1.40.0",
    "pandas>=2.1.0",
    "openpyxl>=3.1.0",
    "pypdf>=3.17.0",
    "pymupdf>=1.23.0",
    "requests>=2.31.0",
    "httpx>=0.25.0",
    "tomli>=2.0.0;python_version<'3.11'",
]

[project.optional-dependencies]
dev = [
    "pytest>=7.4.0",
    "pytest-asyncio>=0.23.0",
    "hypothesis>=6.92.0",
    "pytest-cov>=4.1.0",
]

[project.scripts]
autoplatform = "automation_platform.cli.app:app"
```
