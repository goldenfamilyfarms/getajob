# Design Document: Andre Application Autofill

## Overview

This feature replaces the existing Selenium-based autofill system (`getajob/autofill/`) with a new implementation that uses the Playwright MCP server for browser automation. Instead of directly controlling a Chrome WebDriver, the new system issues Playwright MCP tool calls (`browser_navigate`, `browser_snapshot`, `browser_click`, `browser_type`, `browser_select_option`, etc.) to interact with job application forms on LinkedIn.

The system is profile-aware: each user maintains their own `{name}_applicant_config.json`, and the `--config` CLI argument determines which profile is active for the session. All reads, writes, and learned answers are scoped to the Active_Config_Path.

Key differences from the existing Selenium autofill:

| Aspect | Existing (Selenium) | New (Playwright MCP) |
|---|---|---|
| Browser control | Direct WebDriver API | MCP tool calls via `@playwright/mcp` |
| Form discovery | CSS/XPath selectors on DOM | Accessibility snapshots (structured tree) |
| Field interaction | `element.send_keys()`, `Select()` | `browser_type`, `browser_select_option`, `browser_click` |
| Company scope | Greenhouse ATS (Datadog, Grafana) | LinkedIn Easy Apply (any company) |
| Custom answers | `dropdown_answers` + `extra_answers` dicts | `custom_answers` dict with regex pattern keys |
| Learning | None | Interactive prompt → persist to config |
| Multi-user | Single config file | `--config` arg scopes all operations |
| Batch processing | Single job per run | Sequential queue from `data/job_urls.json` |

## Architecture

The system follows a pipeline architecture where each job application flows through a sequence of stages. The orchestrator drives the pipeline and handles error recovery between stages.

```mermaid
graph TD
    CLI["CLI Entry Point<br/>--config, --dry-run, --easy-only"]
    CL["Config Loader<br/>Read & validate Active_Config_Path"]
    JQ["Job Queue<br/>Read data/job_urls.json"]
    ORCH["Autofill Engine<br/>Orchestrator"]
    NAV["Navigator<br/>browser_navigate + find Apply button"]
    FS["Form Scanner<br/>browser_snapshot → field inventory"]
    FM["Field Matcher<br/>Standard mapping + regex custom answers"]
    FF["Field Filler<br/>browser_type / browser_select_option / browser_click"]
    IP["Interactive Prompt<br/>Console input for unmatched fields"]
    CU["Config Updater<br/>Persist learned answers to Active_Config_Path"]
    MP["Multi-Page Handler<br/>Next/Continue detection + loop guard"]
    RG["Report Generator<br/>JSON + console summary"]

    CLI --> CL
    CLI --> JQ
    CL --> ORCH
    JQ --> ORCH
    ORCH --> NAV
    NAV --> FS
    FS --> FM
    FM --> FF
    FM -->|unmatched| IP
    IP --> FF
    IP --> CU
    FF --> MP
    MP -->|more pages| FS
    MP -->|done| RG
    ORCH -->|next job| NAV
```

### Module Layout

All new code lives under `getajob/autofill_pw/` to keep it separate from the existing Selenium-based `getajob/autofill/`:

```
getajob/autofill_pw/
├── __init__.py
├── cli.py              # CLI entry point (argparse)
├── config.py           # Config loader + updater (Active_Config_Path scoped)
├── job_queue.py        # Job queue reader (data/job_urls.json)
├── navigator.py        # Page navigation + Apply button detection
├── scanner.py          # Accessibility snapshot → field inventory
├── matcher.py          # Standard field mapping + regex custom answer resolver
├── filler.py           # Field filling via Playwright MCP tools
├── prompt.py           # Interactive console prompt for unmatched fields
├── multipage.py        # Multi-page form handling + loop detection
├── report.py           # Fill report generation (JSON + console)
├── retry.py            # Generic retry with exponential backoff
└── models.py           # Shared data models (FieldDescriptor, FillResult, etc.)
```

### Design Decisions

1. **Separate package (`autofill_pw/`)**: The existing `autofill/` package is tightly coupled to Selenium (imports `selenium.*` throughout). Rather than refactoring it, we create a parallel package. This avoids breaking the existing system and allows side-by-side comparison.

2. **Playwright MCP as external service**: The system does not import Playwright directly. It calls MCP tools through the Kiro MCP interface. This means the "browser" is an external process managed by the MCP server — the Python code sends tool requests and receives structured responses.

3. **Accessibility snapshots over DOM selectors**: Instead of CSS/XPath selectors, we use `browser_snapshot` which returns an accessibility tree. This is more resilient to DOM structure changes and works well with LinkedIn's dynamic React-based UI.

4. **Regex-based custom answer matching**: The `custom_answers` dict uses regex patterns as keys. This is more flexible than exact string matching and handles the variety of question phrasings across different job applications.

5. **Config file as learning store**: Learned answers are persisted directly to the active config JSON file. This keeps the system simple (no database) and makes answers portable and editable.

## Components and Interfaces

### 1. CLI (`cli.py`)

```python
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments: --config, --dry-run, --easy-only."""

def run(argv: list[str] | None = None) -> None:
    """Main orchestration: load config → load queue → process each job."""
```

Arguments:
- `--config PATH` — Path to applicant config file (default: `applicant_config.json`)
- `--dry-run` — Scan and match fields without filling; output planned actions
- `--easy-only` — Only process jobs where `isEasy` is true

### 2. Config Loader & Updater (`config.py`)

```python
@dataclass
class ApplicantConfig:
    """Applicant profile loaded from the Active_Config_Path."""
    first_name: str
    last_name: str
    email: str
    phone: str
    resume_path: str  # Resolved to absolute path
    location: str | None
    address_line1: str | None
    city: str | None
    state: str | None
    postal_code: str | None
    country: str | None
    linkedin: str | None
    current_company: str | None
    current_title: str | None
    how_did_you_hear: str | None
    custom_answers: dict[str, str]  # regex pattern → answer value
    retry_max: int
    retry_backoff: float
    timeout: int
    log_level: str
    report_path: str | None

def load_config(path: Path) -> ApplicantConfig:
    """Read, validate, and return config from the Active_Config_Path.
    
    Resolves resume_path relative to config file directory.
    Exits with descriptive error on missing file, invalid JSON, or missing required fields.
    """

def update_config_custom_answer(
    config_path: Path, 
    pattern: str, 
    answer: str,
) -> None:
    """Read-modify-write: add a new custom_answers entry to the config file.
    
    Reads current file contents, adds the pattern→answer pair,
    writes back preserving all existing data.
    """

def serialize_config(config: ApplicantConfig) -> str:
    """Serialize config to JSON string."""

def deserialize_config(json_str: str) -> ApplicantConfig:
    """Deserialize JSON string to ApplicantConfig."""
```

### 3. Job Queue (`job_queue.py`)

```python
@dataclass
class JobEntry:
    """A single job from data/job_urls.json."""
    id: str
    title: str
    is_easy: bool
    url: str  # Constructed: https://www.linkedin.com/jobs/view/{id}/

def load_job_queue(
    path: Path = Path("data/job_urls.json"),
    easy_only: bool = False,
) -> list[JobEntry]:
    """Read and parse job entries, construct URLs, optionally filter by isEasy."""
```

### 4. Navigator (`navigator.py`)

```python
async def navigate_to_job(job_url: str) -> dict:
    """Call browser_navigate to the job URL, return snapshot."""

async def find_and_click_apply_button(snapshot: dict) -> dict | None:
    """Find 'Easy Apply' or 'Apply' button in snapshot, click it, return new snapshot.
    
    Returns None if no apply button found.
    """
```

Note: The navigator functions are written as if they call MCP tools. In practice, these will be orchestrated by the Kiro agent calling the Playwright MCP tools. The Python code structures the logic and data flow; the actual browser interaction happens through MCP tool invocations.

### 5. Form Scanner (`scanner.py`)

```python
@dataclass
class FieldDescriptor:
    """Metadata for a single form field extracted from accessibility snapshot."""
    role: str           # "textbox", "combobox", "listbox", "checkbox", "radio", "button"
    name: str           # Label text from accessibility tree
    value: str | None   # Current value if any
    ref: str            # Playwright ref identifier for interaction
    field_type: str     # "standard_field", "custom_question", "eeoc_field", "file_input"

@dataclass
class FieldInventory:
    """Categorized collection of form fields."""
    standard_fields: list[FieldDescriptor]
    custom_questions: list[FieldDescriptor]
    eeoc_fields: list[FieldDescriptor]
    file_inputs: list[FieldDescriptor]

EEOC_PATTERNS: list[str] = [
    "gender", "race", "ethnicity", "veteran", 
    "disability", "hispanic", "transgender",
]

def scan_form(snapshot: dict) -> FieldInventory:
    """Parse accessibility snapshot into categorized field inventory.
    
    Extracts interactive elements, classifies each as standard/custom/eeoc/file,
    returns FieldInventory.
    """

def classify_field(name: str) -> str:
    """Classify a field by its label text into standard_field, eeoc_field, 
    custom_question, or file_input."""
```

### 6. Field Matcher (`matcher.py`)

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

def match_standard_field(
    field_name: str, 
    config: ApplicantConfig,
) -> str | None:
    """Match a field label to a config value using case-insensitive substring matching.
    
    Returns the config value if matched, None otherwise.
    Uses longest-match-wins when multiple keywords match.
    """

def resolve_custom_answer(
    field_label: str, 
    custom_answers: dict[str, str],
) -> str | None:
    """Evaluate field label against regex pattern keys in custom_answers.
    
    Uses case-insensitive regex matching. Returns first match value.
    Returns None if no pattern matches.
    """

def match_field(
    field: FieldDescriptor, 
    config: ApplicantConfig,
) -> tuple[str | None, str]:
    """Try standard mapping first, then custom answer regex.
    
    Returns (value, source) where source is "standard", "custom", or "unmatched".
    """
```

### 7. Field Filler (`filler.py`)

```python
@dataclass  
class FillAction:
    """A planned fill action (used in dry-run mode)."""
    field_name: str
    field_ref: str
    value: str
    method: str  # "type", "select_option", "click", "upload"

def fill_text_field(ref: str, value: str) -> FillResult:
    """Click field ref to focus, then type value. Clear existing content first."""

def fill_dropdown(ref: str, value: str, snapshot: dict) -> FillResult:
    """Try browser_select_option first, fall back to click-snapshot-click."""

def fill_file_upload(ref: str, file_path: str) -> FillResult:
    """Click file input, provide file path via Playwright MCP."""

def fill_field(
    field: FieldDescriptor, 
    value: str, 
    retry_max: int = 3,
    retry_backoff: float = 2.0,
) -> FillResult:
    """Route to appropriate fill method based on field role, with retry."""
```

### 8. Interactive Prompt (`prompt.py`)

```python
def prompt_for_field(
    field: FieldDescriptor, 
    job_title: str,
) -> str | None:
    """Display field label with context, collect user input.
    
    Returns the user's text response, or None if they pressed Enter (skip).
    Format: "[{job_title}] ({field_type}) {field_label}: "
    """

def build_regex_pattern(field_label: str) -> str:
    """Convert a field label into a regex pattern.
    
    Escapes special regex characters, replaces whitespace sequences with '.*'.
    """
```

### 9. Multi-Page Handler (`multipage.py`)

```python
def detect_navigation_button(snapshot: dict) -> tuple[str | None, str | None]:
    """Find Next/Continue/Review/Submit button in snapshot.
    
    Returns (ref, button_type) where button_type is "next", "review", or "submit".
    Returns (None, None) if no navigation button found.
    """

def is_same_page(prev_snapshot: dict, curr_snapshot: dict) -> bool:
    """Compare two snapshots to detect navigation loops."""

def handle_multipage(
    fill_page_fn: Callable,
    max_pages: int = 10,
) -> list[FillResult]:
    """Orchestrate multi-page form filling with loop detection."""
```

### 10. Report Generator (`report.py`)

```python
@dataclass
class FillResult:
    """Outcome of a single field fill attempt."""
    field_name: str
    status: str  # "success", "failed", "skipped", "manual_attention", "unmatched", "learned"
    value_intended: str
    value_actual: str | None = None
    ref_used: str | None = None
    error: str | None = None
    attempts: int = 1
    source: str | None = None  # "standard", "custom", "learned", "manual"

@dataclass
class FillReport:
    """Aggregated results for a single job application."""
    job_url: str
    job_title: str
    timestamp: str
    config_path: str  # Active_Config_Path used
    results: list[FillResult]

    @property
    def succeeded(self) -> list[FillResult]: ...
    @property
    def failed(self) -> list[FillResult]: ...
    @property
    def manual_attention(self) -> list[FillResult]: ...
    @property
    def skipped(self) -> list[FillResult]: ...
    @property
    def unmatched(self) -> list[FillResult]: ...
    @property
    def learned(self) -> list[FillResult]: ...

@dataclass
class BatchSummary:
    """Summary of all jobs processed in a batch run."""
    total_jobs: int
    succeeded_jobs: int
    failed_jobs: int
    skipped_jobs: int
    reports: list[FillReport]

def generate_report(job_url: str, job_title: str, config_path: str, results: list[FillResult]) -> FillReport:
    """Create a FillReport with timestamp."""

def export_report_json(report: FillReport, path: Path) -> None:
    """Write report as JSON to data/fill_reports/{job_id}_report.json."""

def print_report(report: FillReport) -> None:
    """Print human-readable summary to console."""

def print_batch_summary(summary: BatchSummary) -> None:
    """Print batch summary showing per-job outcomes."""

def serialize_report(report: FillReport) -> str:
    """Serialize FillReport to JSON string."""

def deserialize_report(json_str: str) -> FillReport:
    """Deserialize JSON string to FillReport."""
```

### 11. Retry (`retry.py`)

```python
def with_retry(
    fn: Callable[[], T],
    max_attempts: int = 3,
    backoff: float = 2.0,
    retryable: tuple[type[Exception], ...] = (TimeoutError, ElementNotFoundError),
) -> T:
    """Execute fn with exponential backoff retry on transient errors.
    
    Logs each retry attempt with attempt number, context, and error.
    Raises the last exception if all attempts exhausted.
    """
```

## Data Models

### ApplicantConfig (JSON)

The config file follows the existing format from `andre_applicant_config.json`:

```json
{
  "first_name": "Andre",
  "last_name": "Cormier",
  "email": "ajc0rmi3r@gmail.com",
  "phone": "4044325503",
  "resume_path": "./Andre_Cormier_Resume_.pdf",
  "location": "Cypress, TX",
  "country": "United States",
  "address_line1": "11603 Breezy Knoll Dr",
  "city": "Cypress",
  "state": "Texas",
  "postal_code": "77433",
  "linkedin": "",
  "current_company": "Comcast",
  "current_title": "Director of Sales and Marketing Operations",
  "how_did_you_hear": "LinkedIn",
  "retry_max": 5,
  "retry_backoff": 2.0,
  "timeout": 60000,
  "log_level": "INFO",
  "report_path": "./fill_report.json",
  "custom_answers": {
    "regex_pattern_key": "answer_value",
    "authorized.*work": "Yes",
    "salary.*expectation|compensation": "$170,000"
  }
}
```

Required fields: `first_name`, `last_name`, `email`, `phone`, `resume_path`

### JobEntry

```json
{
  "id": "4394482534",
  "title": "Telesales Agent",
  "isEasy": true
}
```

Constructed URL: `https://www.linkedin.com/jobs/view/4394482534/`

### FieldDescriptor

Internal model representing a form field extracted from an accessibility snapshot:

```python
@dataclass
class FieldDescriptor:
    role: str           # "textbox", "combobox", "listbox", "checkbox", "radio", "button"
    name: str           # Label text from accessibility tree
    value: str | None   # Current value
    ref: str            # Playwright ref for interaction
    field_type: str     # "standard_field", "custom_question", "eeoc_field", "file_input"
```

### FillResult

```python
@dataclass
class FillResult:
    field_name: str
    status: str         # "success" | "failed" | "skipped" | "manual_attention" | "unmatched" | "learned"
    value_intended: str
    value_actual: str | None = None
    ref_used: str | None = None
    error: str | None = None
    attempts: int = 1
    source: str | None = None  # "standard" | "custom" | "learned" | "manual"
```

### FillReport

```python
@dataclass
class FillReport:
    job_url: str
    job_title: str
    timestamp: str          # ISO 8601 UTC
    config_path: str        # Active_Config_Path
    results: list[FillResult]
```

Serialized to `data/fill_reports/{job_id}_report.json`.

### BatchSummary

```python
@dataclass
class BatchSummary:
    total_jobs: int
    succeeded_jobs: int
    failed_jobs: int
    skipped_jobs: int
    reports: list[FillReport]
```

### Accessibility Snapshot Structure

The `browser_snapshot` MCP tool returns a tree of accessibility nodes. Each interactive element has:

```
- role: "textbox" | "combobox" | "listbox" | "checkbox" | "radio" | "button" | ...
- name: "First Name" (label text)
- value: "current value" or ""
- ref: "e123" (unique identifier for browser_click/browser_type)
```

The Form Scanner traverses this tree to extract `FieldDescriptor` instances.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Config serialization round-trip

*For any* valid ApplicantConfig containing arbitrary top-level string fields and a `custom_answers` dictionary with regex pattern keys and string values, serializing the config to JSON and then deserializing it back SHALL produce an equivalent ApplicantConfig with all fields — including every `custom_answers` entry — preserved exactly.

**Validates: Requirements 1.4, 1.5, 14.11**

### Property 2: Resume path resolution

*For any* relative `resume_path` string and *any* config file directory path, resolving the resume path relative to the config file directory SHALL produce an absolute path equal to `config_dir / resume_path`.

**Validates: Requirements 1.6**

### Property 3: Missing required field error reporting

*For any* non-empty subset of the required fields (`first_name`, `last_name`, `email`, `phone`, `resume_path`) that are missing or empty in a config dict, the Config_Loader error message SHALL list exactly those missing fields and no others.

**Validates: Requirements 1.8**

### Property 4: Invalid config error reporting

*For any* string that is not valid JSON, attempting to load it as a config SHALL produce an error message that contains both the file path and a description of the parse failure.

**Validates: Requirements 1.7**

### Property 5: Job entry parsing and URL construction

*For any* valid job entry with an `id` string, a `title` string, and an `isEasy` boolean, parsing the entry and constructing the URL SHALL produce a JobEntry where the `url` field equals `https://www.linkedin.com/jobs/view/{id}/` and the `title` and `is_easy` fields match the original values.

**Validates: Requirements 2.2, 2.3**

### Property 6: Job queue isEasy filter invariant

*For any* list of job entries with mixed `isEasy` values, applying the easy-only filter SHALL return a list where every entry has `is_easy == True`, and every entry in the original list with `is_easy == True` appears in the filtered result.

**Validates: Requirements 2.4**

### Property 7: Form field extraction from accessibility snapshot

*For any* accessibility snapshot containing interactive elements (textbox, combobox, listbox, checkbox, radio, file input), the Form Scanner SHALL extract a FieldDescriptor for each interactive element, and each descriptor SHALL contain the element's role, name, value, and ref from the snapshot.

**Validates: Requirements 4.2, 4.3**

### Property 8: Field classification by label

*For any* field label text, the classifier SHALL return `"eeoc_field"` if and only if the label contains (case-insensitive) any of the EEOC patterns ("gender", "race", "ethnicity", "veteran", "disability", "hispanic", "transgender"), and SHALL return `"file_input"` for file upload roles, and `"standard_field"` or `"custom_question"` otherwise.

**Validates: Requirements 4.4, 4.5**

### Property 9: Standard field matching — case-insensitive longest match

*For any* field label string and *any* ApplicantConfig with populated fields, the Field_Matcher SHALL return the config value corresponding to the longest matching keyword found (case-insensitive substring) in the label, or None if no keyword matches. The matching SHALL be case-insensitive: for any label `L` and any case transformation `T`, `match(L, config) == match(T(L), config)`.

**Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 5.10, 5.11, 5.12**

### Property 10: Custom answer regex resolution — case-insensitive first match

*For any* field label string and *any* ordered dictionary of regex pattern keys with string values, the Custom_Answer_Resolver SHALL return the value of the first pattern (in iteration order) that matches the label using case-insensitive regex search, or None if no pattern matches. For any label `L` and case transformation `T`, `resolve(L, answers) == resolve(T(L), answers)`.

**Validates: Requirements 6.1, 6.2, 6.3, 6.4**

### Property 11: Dropdown option matching — case-insensitive substring

*For any* target value string and *any* list of option strings, the option matcher SHALL return an exact case-insensitive match if one exists, otherwise the first case-insensitive substring match, otherwise None. The matching SHALL be case-insensitive: for any target `V` and case transformation `T`, `match(V, options) == match(T(V), options)`.

**Validates: Requirements 8.3**

### Property 12: FillReport serialization round-trip

*For any* valid FillReport containing a job URL, job title, timestamp, config path, and a list of FillResults with various statuses, serializing to JSON and deserializing back SHALL produce an equivalent FillReport with all fields and all FillResults preserved.

**Validates: Requirements 11.6**

### Property 13: FillReport categorization invariant

*For any* FillReport with a list of FillResults, the union of `succeeded`, `failed`, `manual_attention`, `skipped`, `unmatched`, and `learned` lists SHALL equal the full `results` list (no results lost or duplicated), and each result SHALL appear in exactly the category matching its `status` field.

**Validates: Requirements 11.1, 11.2**

### Property 14: Regex pattern construction from field labels

*For any* field label string, the `build_regex_pattern` function SHALL produce a pattern where all regex special characters from the original label are escaped, all whitespace sequences are replaced with `.*`, and the resulting pattern matches the original label when used with `re.search` (case-insensitive).

**Validates: Requirements 14.6**

### Property 15: Learned answer auto-resolution

*For any* field label and non-empty answer string, after `build_regex_pattern(label)` produces a pattern `P` and the pair `(P, answer)` is added to `custom_answers`, calling `resolve_custom_answer` with the original label and the updated `custom_answers` SHALL return the answer without requiring interactive input.

**Validates: Requirements 14.9**

### Property 16: Retry logic respects max attempts

*For any* `retry_max` value (1–10) and a function that always raises a retryable exception, `with_retry` SHALL call the function exactly `retry_max` times before raising the exception. The total number of invocations SHALL equal `retry_max`.

**Validates: Requirements 12.1**

### Property 17: Batch job counting invariant

*For any* sequence of job processing outcomes (succeeded, failed, skipped), the batch summary counts SHALL satisfy: `total_jobs == succeeded_jobs + failed_jobs + skipped_jobs`, and each count SHALL equal the number of jobs with that outcome in the sequence.

**Validates: Requirements 13.3**

### Property 18: Page loop detection

*For any* sequence of accessibility snapshots where two consecutive snapshots are identical, the loop detector SHALL identify the loop and return True. For any sequence where all consecutive snapshots differ, the loop detector SHALL return False.

**Validates: Requirements 10.3, 10.5**

## Error Handling

### Config Loading Errors

| Error | Behavior |
|---|---|
| Config file not found | Exit with message: "Config error: file not found — {path}" |
| Invalid JSON | Exit with message: "Config error ({path}): failed to parse — {details}" |
| Missing required fields | Exit with message listing each missing field |
| Resume file not found | Exit with message: "resume file not found at {path}" |

### Job Queue Errors

| Error | Behavior |
|---|---|
| `data/job_urls.json` not found | Exit with descriptive error |
| Invalid JSON in job file | Exit with descriptive error |
| Empty queue after filtering | Log message "no jobs matched filter criteria", exit cleanly |

### Browser Automation Errors

| Error | Behavior |
|---|---|
| Page load timeout (>30s) | Record FillResult(status="failed", error="page load timeout"), skip job |
| No apply button found | Record FillResult(status="skipped", error="no apply button found"), skip job |
| Field fill failure (transient) | Retry up to `retry_max` times with exponential backoff |
| All retries exhausted (field) | Record FillResult(status="failed"), continue to next field |
| All retries exhausted (navigation) | Record job as "failed", continue to next job |
| Form navigation loop detected | Record FillResult(status="failed", error="form navigation loop detected"), stop form |
| Unexpected exception during job | Catch, record in FillReport, continue to next job |

### File Upload Errors

| Error | Behavior |
|---|---|
| Resume file not found at path | Record FillResult(status="failed", error="resume file not found at {path}") |
| Upload mechanism unavailable | Record FillResult(status="manual_attention", error="file upload requires manual intervention") |

### Config Update Errors

| Error | Behavior |
|---|---|
| Write failure (permission, disk) | Log warning with error details, continue with in-memory answer |

### Retry Strategy

- **Retryable errors**: Timeout, element not found, element not interactable
- **Non-retryable errors**: File not found, invalid config, permission denied
- **Max attempts**: Configurable via `retry_max` in config (default: 5)
- **Backoff**: Exponential starting at `retry_backoff` seconds (default: 2.0)
- **Formula**: `delay = retry_backoff * (2 ** (attempt - 1))`

## Testing Strategy

### Property-Based Tests

Property-based testing is appropriate for this feature because it contains multiple pure functions with clear input/output behavior (config parsing, field matching, regex resolution, report serialization, pattern construction) and universal properties that should hold across a wide input space.

**Library**: [Hypothesis](https://hypothesis.readthedocs.io/) (Python)

**Configuration**: Minimum 100 iterations per property test.

**Tag format**: `# Feature: andre-application-autofill, Property {N}: {title}`

Each correctness property from the design document maps to a single property-based test:

| Property | Test Target | Generator Strategy |
|---|---|---|
| 1: Config round-trip | `serialize_config` / `deserialize_config` | Random strings for all fields, random dict for custom_answers |
| 2: Resume path resolution | `resolve_resume_path` | Random relative paths + random directory paths |
| 3: Missing field errors | `load_config` validation | Random subsets of required fields to omit |
| 4: Invalid config errors | `load_config` error path | Random non-JSON strings |
| 5: Job entry parsing + URL | `load_job_queue` | Random id strings, titles, booleans |
| 6: isEasy filter | `load_job_queue(easy_only=True)` | Random lists of JobEntry with mixed isEasy |
| 7: Field extraction | `scan_form` | Random accessibility snapshot trees |
| 8: Field classification | `classify_field` | Random labels with/without EEOC keywords |
| 9: Standard field matching | `match_standard_field` | Random labels with embedded keywords, random configs |
| 10: Custom answer regex | `resolve_custom_answer` | Random labels, random regex patterns |
| 11: Dropdown option matching | `match_option` | Random target strings, random option lists |
| 12: FillReport round-trip | `serialize_report` / `deserialize_report` | Random FillReports with various statuses |
| 13: Report categorization | FillReport category properties | Random FillResults with all status types |
| 14: Regex pattern construction | `build_regex_pattern` | Random strings with special chars and whitespace |
| 15: Learned answer resolution | `build_regex_pattern` + `resolve_custom_answer` | Random labels and answers |
| 16: Retry logic | `with_retry` | Random retry_max (1-10), always-failing functions |
| 17: Batch counting | BatchSummary construction | Random sequences of job outcomes |
| 18: Loop detection | `is_same_page` | Random snapshot pairs (identical and different) |

### Unit Tests (Example-Based)

Unit tests cover specific examples, edge cases, and integration points:

- **CLI argument parsing**: `--config`, `--dry-run`, `--easy-only` flags
- **Config defaults**: Missing `--config` defaults to `applicant_config.json`
- **Active_Config_Path persistence**: Stored and passed to all components
- **Empty snapshot**: Returns empty FieldInventory
- **No apply button**: Returns skipped FillResult
- **Page load timeout**: Returns failed FillResult
- **Dropdown fallback**: Click-snapshot-click when select_option fails
- **Multi-select**: Sequential value selection
- **File upload errors**: Missing file, upload failure
- **Submit button safety**: Not auto-clicked
- **Interactive prompt**: Empty input → skip, non-empty → fill + learn
- **Config write failure**: Warning logged, processing continues
- **Dry-run mode**: No fill operations called

### Integration Tests

Integration tests verify the end-to-end flow with mocked Playwright MCP tools:

- **Single job flow**: Navigate → scan → match → fill → report
- **Multi-page form**: Fill page 1 → click Next → fill page 2
- **Batch processing**: Process 3 jobs sequentially
- **Learning flow**: Unmatched field → prompt → learn → auto-resolve on next job
- **Error recovery**: Transient failure → retry → success

