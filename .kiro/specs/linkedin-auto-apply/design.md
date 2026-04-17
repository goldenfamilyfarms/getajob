# Design Document: LinkedIn Auto-Apply (Submission Extension)

## Overview

This design extends the existing LinkedIn recon-and-fill pipeline with actual submission capability. The current pipeline (`run_linkedin_pipeline` → `fill_easy_apply` / `fill_external`) fills forms but explicitly stops before clicking Submit. This feature adds:

1. **Submitter logic** — clicks Submit on Easy Apply modals and external ATS forms after filling
2. **Submission ledger** — persistent JSON file keyed by LinkedIn job ID to prevent duplicate applications
3. **Safety controls** — dry-run mode (default), per-job confirmation prompts, max-submit limit, post-submission cooldown
4. **FillReport extension** — `submit_status` and `submit_timestamp` fields for outcome tracking
5. **CLI flags** — `--live`, `--confirm`, `--no-confirm`, `--max-submit`, `--ledger-path`, `--submit-delay`
6. **Run summary** — console table and JSON export with submission status counts

The existing recon → fill flow remains unchanged. Submission is a new phase that runs after filling, gated by `--live`. Without `--live`, the pipeline behaves exactly as it does today (dry-run).

### Key Design Decisions

- **Submission lives in `linkedin.py`** — The submit logic is tightly coupled to the Easy Apply modal DOM and external ATS page structure. Keeping it in the same module as `fill_easy_apply` and `fill_external` avoids import cycles and keeps the browser interaction code co-located.
- **Ledger is a standalone module** — `pw_autofill/ledger.py`. Unlike the submitter, the ledger is pure data I/O with no browser dependency. Separating it enables clean unit/property testing and potential reuse by other pipelines.
- **Dry-run is the default** — The `--live` flag must be explicitly provided to enable submission. This prevents accidental applications.
- **Confirmation prompt is opt-in** — `--confirm` enables per-job prompts. Without it, live mode submits automatically (up to `--max-submit`). This supports both interactive and batch workflows.
- **Cooldown is per-submission, not per-job** — The delay only fires after an actual submit attempt (success or failure), not after skips or dry-run passes.

## Architecture

```mermaid
graph TD
    CLI["main.py CLI<br/>--live --confirm --max-submit<br/>--ledger-path --submit-delay"] --> ORCH["run_linkedin_pipeline()<br/>linkedin.py"]
    
    ORCH --> RECON["Phase 1: Recon<br/>run_linkedin_recon()"]
    ORCH --> FILL["Phase 2: Fill<br/>fill_easy_apply() / fill_external()"]
    ORCH --> SUBMIT["Phase 3: Submit<br/>(NEW)"]
    ORCH --> GAP["Phase 4: Gap Analysis"]
    ORCH --> EXPORT["Phase 5: Export + Summary"]
    
    SUBMIT --> LEDGER_CHECK{"Ledger check:<br/>already submitted?"}
    LEDGER_CHECK -->|yes| SKIP_DUP["skip + log duplicate"]
    LEDGER_CHECK -->|no| DRY_CHECK{"dry_run?"}
    DRY_CHECK -->|yes| DRY_LOG["log 'DRY RUN: would submit'<br/>set submit_status='dry_run'"]
    DRY_CHECK -->|no| CONFIRM_CHECK{"--confirm?"}
    CONFIRM_CHECK -->|yes| PROMPT["show prompt<br/>y/n/abort"]
    CONFIRM_CHECK -->|no| DO_SUBMIT["submit_easy_apply()<br/>or submit_external()"]
    PROMPT -->|y| DO_SUBMIT
    PROMPT -->|n| SKIP_USER["skip + submit_skipped_user"]
    PROMPT -->|abort| STOP["stop pipeline → summary"]
    
    DO_SUBMIT --> INCOMPLETE_CHECK{"any failed fields?"}
    INCOMPLETE_CHECK -->|yes| SKIP_INC["skip + submit_skipped_incomplete"]
    INCOMPLETE_CHECK -->|no| CLICK_SUBMIT["click Submit button"]
    CLICK_SUBMIT --> WAIT_CONFIRM["wait for confirmation<br/>10s Easy Apply / 15s external"]
    WAIT_CONFIRM -->|confirmed| RECORD_OK["submit_status='submitted'<br/>write ledger entry"]
    WAIT_CONFIRM -->|timeout| RECORD_FAIL["submit_status='submit_failed'"]
    RECORD_OK --> COOLDOWN["cooldown --submit-delay"]
    RECORD_FAIL --> COOLDOWN
    COOLDOWN --> MAX_CHECK{"reached --max-submit?"}
    MAX_CHECK -->|yes| STOP
    MAX_CHECK -->|no| NEXT["next job"]
    
    LEDGER["SubmissionLedger<br/>pw_autofill/ledger.py"] --- LEDGER_CHECK
    LEDGER --- RECORD_OK
```

### Data Flow

1. **CLI** parses new flags (`--live`, `--confirm`, `--max-submit`, `--ledger-path`, `--submit-delay`), validates `--live` requires `--linkedin`, passes config to `run_linkedin_pipeline()`
2. **Recon phase** (unchanged): scrape → detect apply type → scan fields → build `ReconReport`
3. **Fill phase** (unchanged): iterate applications, fill up to `max_apply` jobs
4. **Submit phase** (new): for each filled job:
   - Check ledger → skip if duplicate
   - Check dry_run → log and skip if dry-run
   - Check `--confirm` → prompt user if enabled
   - Check fill completeness → skip if failed fields
   - Click Submit → wait for confirmation → record outcome → write ledger → cooldown
5. **Gap analysis** (unchanged)
6. **Export + Summary** (extended): include `submit_status`/`submit_timestamp` in JSON, print summary table

## Components and Interfaces

### 1. `SubmissionLedger` — `pw_autofill/ledger.py` (new file)

Pure data I/O class. No browser dependency. Manages the persistent JSON ledger.

```python
from __future__ import annotations
import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class LedgerEntry:
    """Single submission record."""
    job_id: str
    job_title: str
    company: str
    apply_type: str  # "easy_apply" | "external"
    job_url: str
    timestamp: str  # ISO 8601


class SubmissionLedger:
    """Persistent JSON ledger for tracking submitted applications."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._entries: dict[str, LedgerEntry] = {}
        self._load()

    def _load(self) -> None:
        """Load existing ledger from disk, or initialize empty."""
        if self._path.exists():
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            for job_id, entry_data in raw.items():
                self._entries[job_id] = LedgerEntry(**entry_data)

    def _save(self) -> None:
        """Write ledger to disk."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = {jid: asdict(entry) for jid, entry in self._entries.items()}
        self._path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def contains(self, job_id: str) -> bool:
        """Check if job_id has already been submitted."""
        return job_id in self._entries

    def record(self, job_id: str, job_title: str, company: str,
               apply_type: str, job_url: str) -> None:
        """Record a successful submission and persist immediately."""
        self._entries[job_id] = LedgerEntry(
            job_id=job_id,
            job_title=job_title,
            company=company,
            apply_type=apply_type,
            job_url=job_url,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        self._save()

    def all_entries(self) -> dict[str, LedgerEntry]:
        """Return all ledger entries (for testing/export)."""
        return dict(self._entries)
```

**Performance**: Ledger is loaded once at pipeline start, kept in memory as a `dict[str, LedgerEntry]`. Lookup is O(1). Save is called only on successful submissions (at most `--max-submit` times per run). For typical runs (5-20 submissions), this is negligible.

### 2. `submit_easy_apply(page, context, job, fill_report, config) -> str` (new function in `linkedin.py`)

Clicks the Submit button on an Easy Apply modal after `fill_easy_apply` has completed.

```python
async def submit_easy_apply(
    page: Page,
    context: BrowserContext,
    job: LinkedInJob,
    fill_report: FillReport,
    config: ApplicantConfig,
) -> str:
    """Click Submit on Easy Apply modal. Returns submit_status string."""
```

**Behavior**:
1. Check `fill_report` for any field with status `"failed"` or `"manual_attention"` → return `"submit_skipped_incomplete"`
2. Locate Submit button: `button:has-text("Submit application")`, `button[aria-label="Submit application"]`
3. Click the button
4. Wait up to 10s for confirmation: success toast, "Application submitted" text, or modal dismissal
5. If confirmed → return `"submitted"`
6. If timeout → return `"submit_failed"`

### 3. `submit_external(page, job, fill_report) -> str` (new function in `linkedin.py`)

Clicks the Submit/Apply button on an external ATS page after `fill_external` has completed.

```python
async def submit_external(
    page: Page,
    job: LinkedInJob,
    fill_report: FillReport,
) -> str:
    """Click Submit on external ATS form. Returns submit_status string."""
```

**Platform-specific selectors** (tried in order based on `job.ats_platform`):

| Platform | Selector |
|----------|----------|
| greenhouse | `button:has-text("Submit Application")`, `input[type="submit"][value*="Submit"]` |
| lever | `button:has-text("Submit application")`, `button[type="submit"]` |
| workday | `button:has-text("Submit")`, `button[data-automation-id="bottom-navigation-next-button"]` |
| generic | `button[type="submit"]`, `input[type="submit"]`, `button:has-text("Submit")`, `button:has-text("Apply")` |

**Behavior**:
1. Check `fill_report` for any field with status `"failed"` → return `"submit_skipped_incomplete"`
2. Locate submit button using platform-specific selectors, falling back to generic
3. Click the button
4. Wait up to 15s for confirmation: URL change to thank-you/confirmation page, success message text, or form disappearance
5. If confirmed → return `"submitted"`
6. If timeout → return `"submit_failed"`

### 4. `prompt_user_confirm(job, fill_report) -> str` (new function in `linkedin.py`)

Interactive CLI prompt before submission.

```python
def prompt_user_confirm(job: LinkedInJob, fill_report: FillReport) -> str:
    """Show job details and prompt for y/n/abort. Returns 'y', 'n', or 'abort'."""
```

**Output format**:
```
─────────────────────────────────────
Submit: Senior Dev at Acme Corp (easy_apply)
Fill success: 8/10 fields (80%)
Proceed? [y]es / [n]o / [a]bort:
```

**Input handling**: Reads from stdin. Accepts `y`, `yes`, `n`, `no`, `a`, `abort` (case-insensitive). Invalid input re-prompts.

### 5. `print_run_summary(report, ledger_path, live_mode) -> None` (new function in `linkedin.py`)

Prints the end-of-run summary table.

```python
def print_run_summary(
    report: ReconReport,
    ledger_path: Path | None,
    live_mode: bool,
) -> None:
    """Print submission summary table to console."""
```

**Output format**:
```
══════════════════════════════════════
  PIPELINE RUN SUMMARY
══════════════════════════════════════
  Jobs scanned:              25
  Jobs filled:               10
  Submitted:                  5
  Submit failed:              1
  Skipped (duplicate):        2
  Skipped (incomplete):       1
  Skipped (user):             0
  Dry run:                    0
══════════════════════════════════════
  Ledger: reports/submission_ledger.json
══════════════════════════════════════
```

### 6. Modified: `run_linkedin_pipeline()` — new parameters

```python
async def run_linkedin_pipeline(
    page: Page,
    context: BrowserContext,
    config: ApplicantConfig,
    max_pages: int = 3,
    max_scan: int = 20,
    max_apply: int = 5,
    us_only: bool = True,
    recon_only: bool = False,
    report_dir: Path = Path("reports"),
    # --- NEW PARAMETERS ---
    live_mode: bool = False,
    confirm: bool = False,
    max_submit: int = 5,
    ledger_path: Path = Path("reports/submission_ledger.json"),
    submit_delay: float = 5.0,
) -> ReconReport:
```

The new submit phase is inserted between the existing fill phase and gap analysis. The fill loop remains unchanged — it fills forms and appends `FillReport` objects. The submit phase iterates over `fill_reports` and attempts submission for each.

### 7. Modified: CLI in `main.py` — new flags

| Flag | Type | Default | Description |
|------|------|---------|-------------|
| `--live` | `store_true` | `False` | Enable live submission mode |
| `--confirm` | `store_true` | `False` | Enable per-job confirmation prompts |
| `--no-confirm` | `store_true` | `False` | Explicitly disable confirmation (clarity) |
| `--max-submit` | `int` | `5` | Max successful submissions per run |
| `--ledger-path` | `str` | `reports/submission_ledger.json` | Ledger file path |
| `--submit-delay` | `float` | `5.0` | Cooldown seconds between submissions |

**Validation**: `--live` without `--linkedin` → error message + `sys.exit(1)`.


## Data Models

### Modified: `FillReport` in `pw_autofill/report.py`

Two new fields added to the existing dataclass:

```python
@dataclass
class FillReport:
    """Aggregated results for a form-fill run."""
    job_url: str
    site_name: str
    timestamp: str
    results: list[FillResult] = field(default_factory=list)
    # --- NEW FIELDS ---
    submit_status: str = "not_attempted"
    # Possible values: "not_attempted", "submitted", "submit_failed",
    #   "submit_skipped_incomplete", "submit_skipped_duplicate",
    #   "submit_skipped_user", "dry_run"
    submit_timestamp: str = ""
    # ISO 8601 timestamp of submission attempt, empty when not attempted
```

The existing `succeeded`, `failed`, `manual_attention` properties are unchanged. The `submit_status` field is orthogonal to per-field fill status.

### New: `LedgerEntry` in `pw_autofill/ledger.py`

```python
@dataclass
class LedgerEntry:
    job_id: str
    job_title: str
    company: str
    apply_type: str   # "easy_apply" | "external"
    job_url: str
    timestamp: str    # ISO 8601
```

### Ledger JSON format

```json
{
  "12345678": {
    "job_id": "12345678",
    "job_title": "Senior Developer",
    "company": "Acme Corp",
    "apply_type": "easy_apply",
    "job_url": "https://www.linkedin.com/jobs/view/12345678",
    "timestamp": "2025-01-15T10:30:00+00:00"
  }
}
```

Keyed by LinkedIn job ID (extracted via `_extract_job_id(url)`). Each entry is a flat dict matching `LedgerEntry` fields.

### Modified: `ReconReport` in `linkedin.py`

New fields for submission summary counts:

```python
@dataclass
class ReconReport:
    # ... existing fields ...
    fill_reports: list[FillReport] = field(default_factory=list)
    total_filled: int = 0
    # --- NEW FIELDS ---
    total_submitted: int = 0
    total_submit_failed: int = 0
    total_skipped_duplicate: int = 0
    total_skipped_incomplete: int = 0
    total_skipped_user: int = 0
    total_dry_run: int = 0
```

### Modified: `export_recon_report()` in `linkedin.py`

The export function includes the new summary counts and per-report `submit_status`/`submit_timestamp` in the JSON output. Since `FillReport` is already serialized via `asdict()`, the new fields are included automatically. The summary counts are added as top-level keys.

### Submit confirmation detection patterns

```python
# Easy Apply confirmation indicators
_EA_CONFIRM_SELECTORS: list[str] = [
    'text="Application submitted"',
    'text="Your application was sent"',
    '[class*="artdeco-toast"]',  # LinkedIn toast notification
]

# External ATS confirmation indicators
_EXT_CONFIRM_PATTERNS: list[str] = [
    "thank you",
    "application received",
    "application submitted",
    "successfully submitted",
    "we received your application",
]

# External ATS submit button selectors (by platform)
_EXT_SUBMIT_SELECTORS: dict[str, list[str]] = {
    "greenhouse": [
        'button:has-text("Submit Application")',
        'input[type="submit"][value*="Submit"]',
    ],
    "lever": [
        'button:has-text("Submit application")',
        'button[type="submit"]',
    ],
    "workday": [
        'button:has-text("Submit")',
        'button[data-automation-id="bottom-navigation-next-button"]',
    ],
    "_generic": [
        'button[type="submit"]',
        'input[type="submit"]',
        'button:has-text("Submit")',
        'button:has-text("Apply")',
    ],
}
```
