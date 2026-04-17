# Design Document: LinkedIn Job Discovery

## Overview

This feature replaces the static `data/job_urls.json` job queue in `autofill_pw` with live job discovery from LinkedIn search results. The system uses Playwright MCP browser tools to navigate LinkedIn search pages, extract job listings, follow external Apply links, and classify landing pages into three categories: Direct Apply, Sign-In Required, or Account Creation Required. Direct Apply jobs are handed off to the existing `autofill_pw` pipeline for form filling. Non-direct-apply jobs are recorded with their classification for later handling.

The design introduces three new modules within `autofill_pw` — a LinkedIn scraper, a site classifier, and an updated job queue — while reusing the existing scanner, matcher, filler, multipage handler, and report infrastructure unchanged.

### Key Design Decisions

1. **New modules live in `autofill_pw/`, not `automation_platform/workflows/linkedin/`**. The existing `automation_platform` LinkedIn workflow uses async Playwright directly. This feature extends the `autofill_pw` package which uses the synchronous Playwright MCP protocol (browser adapter pattern). Mixing the two would create coupling between incompatible browser abstractions.

2. **In-memory job queue with JSON export, not SQLAlchemy**. The `autofill_pw` package is intentionally lightweight — dataclasses and JSON files, no ORM dependency. The new `JobEntry` dataclass extends the existing pattern. A summary JSON file is written at the end of each run for persistence.

3. **Site classification uses accessibility snapshots, not DOM selectors**. Consistent with the existing `autofill_pw` approach (scanner.py, navigator.py), all page analysis works through Playwright MCP `browser_snapshot` accessibility trees. This is more robust than CSS selectors across different ATS platforms.

4. **Learned navigation actions stored in a separate JSON file**. Field answers continue to go into `custom_answers` in the applicant config (existing pattern). Navigation actions (click sequences for intermediate pages) go into a new `learned_actions.json` file keyed by URL pattern.

## Architecture

```mermaid
flowchart TD
    CLI["cli.py\n--search-url, --config, --max-pages"]
    SCRAPER["linkedin_scraper.py\nNavigate search pages\nExtract job cards"]
    QUEUE["job_queue.py\nLiveJobEntry dataclass\nFiltering & dedup"]
    RESOLVER["linkedin_scraper.py\nFollow Apply button\nCapture external URL"]
    CLASSIFIER["site_classifier.py\nSnapshot analysis\nCategory A/B/C detection"]
    LEARNED["learned_actions.json\nURL pattern → click sequence"]
    PIPELINE["Existing autofill_pw pipeline\nscanner → matcher → filler → multipage"]
    REPORT["report.py\nPer-job + batch summary"]
    CONFIG["ApplicantConfig\ncustom_answers, gate credentials"]

    CLI --> SCRAPER
    CLI --> CONFIG
    SCRAPER --> QUEUE
    QUEUE --> RESOLVER
    RESOLVER --> CLASSIFIER
    CLASSIFIER -->|"direct_apply"| PIPELINE
    CLASSIFIER -->|"sign_in / account_creation / unknown"| REPORT
    CLASSIFIER --> LEARNED
    PIPELINE --> REPORT
    CONFIG --> PIPELINE
    LEARNED --> CLASSIFIER
```

### Data Flow

1. **Discovery**: CLI provides a LinkedIn search URL → `linkedin_scraper` navigates pages, scrolls, extracts job cards → builds `LiveJobEntry` list in `job_queue`.
2. **URL Resolution**: For each external job, navigate to LinkedIn detail page → click Apply button → capture the external URL from the new tab/page.
3. **Classification**: Navigate to external URL → take snapshot → classify as direct_apply / sign_in_required / account_creation_required / unknown. Check `learned_actions.json` for known click sequences first.
4. **Processing**: Direct Apply jobs → existing `autofill_pw` pipeline (scan → match → fill → multipage). Other categories → record status and move on.
5. **Reporting**: Generate per-job reports and a batch summary with counts per classification category.

## Components and Interfaces

### 1. `linkedin_scraper.py` (New Module)

Responsible for navigating LinkedIn search results and extracting job metadata.

```python
@dataclass
class ScrapedJobCard:
    """Raw job card data extracted from a LinkedIn search results page."""
    job_id: str
    title: str
    company: str
    location: str
    apply_type: str  # "easy_apply" or "external"
    linkedin_url: str  # https://www.linkedin.com/jobs/view/{job_id}/


class ScraperBrowserOps(Protocol):
    """Browser operations needed by the scraper."""
    def navigate(self, url: str) -> None: ...
    def click(self, ref: str) -> None: ...
    def type(self, ref: str, text: str) -> None: ...
    def snapshot(self) -> dict: ...
    def wait_for(self, *, time: float) -> None: ...
    def get_tabs(self) -> list[dict]: ...
    def select_tab(self, index: int) -> None: ...
    def close_tab(self) -> None: ...


def scrape_search_page(snapshot: dict) -> list[ScrapedJobCard]:
    """Extract job cards from a single search results page snapshot."""

def detect_login_wall(snapshot: dict) -> bool:
    """Return True if the snapshot shows a LinkedIn login wall instead of results."""

def find_pagination_next(snapshot: dict) -> str | None:
    """Find the 'Next' pagination button ref in the snapshot. Returns None if last page."""

def scroll_job_panel(*, browser: ScraperBrowserOps) -> dict:
    """Scroll the job listing panel to load all cards, return final snapshot."""

def scrape_linkedin_search(
    search_url: str,
    *,
    browser: ScraperBrowserOps,
    max_pages: int = 3,
) -> list[ScrapedJobCard]:
    """Full scrape: navigate → scroll → extract → paginate → deduplicate."""

def resolve_external_url(
    linkedin_url: str,
    *,
    browser: ScraperBrowserOps,
    timeout: int = 30000,
) -> str | None:
    """Navigate to job detail page, click Apply, capture external URL from new tab."""
```

### 2. `site_classifier.py` (New Module)

Classifies external application pages by analyzing accessibility snapshots.

```python
class PageClassification(str, Enum):
    DIRECT_APPLY = "direct_apply"
    SIGN_IN_REQUIRED = "sign_in_required"
    ACCOUNT_CREATION_REQUIRED = "account_creation_required"
    UNKNOWN = "unknown"


@dataclass
class ClassificationResult:
    """Result of classifying an external application page."""
    classification: PageClassification
    external_url: str
    confidence: str  # "high", "medium", "low"
    signals: list[str]  # Human-readable reasons for the classification


@dataclass
class LearnedNavAction:
    """A recorded navigation action for replay on similar pages."""
    url_pattern: str  # Regex pattern matching the page URL
    element_role: str  # Role of the element clicked
    element_name: str  # Name/label of the element clicked
    action: str  # "click", "dismiss"


class ClassifierBrowserOps(Protocol):
    """Browser operations needed by the classifier."""
    def navigate(self, url: str) -> None: ...
    def click(self, ref: str) -> None: ...
    def type(self, ref: str, text: str) -> None: ...
    def snapshot(self) -> dict: ...
    def select_option(self, ref: str, value: str) -> None: ...
    def triple_click(self, ref: str) -> None: ...


def classify_page(snapshot: dict) -> ClassificationResult:
    """Analyze a snapshot and return the page classification."""

def detect_cookie_banner(snapshot: dict) -> str | None:
    """Find a cookie consent dismiss button ref. Returns None if not found."""

def detect_captcha(snapshot: dict) -> bool:
    """Return True if a CAPTCHA/Turnstile challenge is detected."""

def detect_intermediate_page(snapshot: dict) -> str | None:
    """Find an 'Apply Now' button on an intermediate page. Returns ref or None."""

def load_learned_actions(path: Path) -> list[LearnedNavAction]:
    """Load learned navigation actions from JSON file."""

def save_learned_actions(actions: list[LearnedNavAction], path: Path) -> None:
    """Persist learned navigation actions to JSON file."""

def replay_learned_actions(
    url: str,
    actions: list[LearnedNavAction],
    *,
    browser: ClassifierBrowserOps,
) -> bool:
    """Replay matching learned actions for the given URL. Returns True if any matched."""

def classify_external_page(
    external_url: str,
    *,
    browser: ClassifierBrowserOps,
    learned_actions_path: Path | None = None,
    max_redirects: int = 3,
) -> ClassificationResult:
    """Full classification: navigate → dismiss banners → follow intermediates → classify."""

def attempt_sign_in(
    snapshot: dict,
    *,
    browser: ClassifierBrowserOps,
    gate_email: str,
    gate_password: str,
) -> dict | None:
    """Attempt to fill sign-in form with credentials. Returns new snapshot or None."""
```

### 3. `job_queue.py` (Extended)

The existing `job_queue.py` is extended with a new `LiveJobEntry` dataclass and builder function. The existing `JobEntry` and `load_job_queue` remain for backward compatibility.

```python
@dataclass
class LiveJobEntry:
    """A job discovered from live LinkedIn search."""
    id: str
    title: str
    company: str
    location: str
    apply_type: str  # "easy_apply" or "external"
    linkedin_url: str
    external_url: str  # Populated after URL resolution
    status: str  # "pending", "direct_apply_completed", "direct_apply_failed",
                 # "sign_in_required", "account_creation_required",
                 # "unknown", "no_apply_button", "timeout"


def build_live_queue(
    scraped_cards: list[ScrapedJobCard],
    *,
    easy_only: bool = False,
    external_only: bool = False,
) -> list[LiveJobEntry]:
    """Convert scraped cards to LiveJobEntry list with optional filtering."""

def export_queue_summary(queue: list[LiveJobEntry], path: Path) -> None:
    """Write queue state as JSON for persistence/debugging."""
```

### 4. `cli.py` (Extended)

New CLI arguments and orchestration logic added to the existing CLI module.

```python
# New arguments:
#   --search-url <url>    LinkedIn job search URL
#   --max-pages <n>       Max search result pages (default: 3)
#   --external-only       Only process external jobs

def run_discovery(
    argv: list[str] | None = None,
    *,
    browser: BrowserAdapter | None = None,
) -> None:
    """Discovery-mode orchestration: scrape → resolve → classify → fill/record."""
```

### 5. Existing Modules (Unchanged)

These modules are consumed as-is by the new orchestration:

| Module | Role in Discovery Pipeline |
|--------|---------------------------|
| `scanner.py` | `scan_form()` on Direct Apply pages |
| `matcher.py` | `match_field()` for field→config mapping |
| `filler.py` | `fill_field()` for form filling |
| `multipage.py` | `handle_multipage()` for multi-step forms |
| `navigator.py` | Not used directly — scraper handles navigation |
| `config.py` | `load_config()`, `update_config_custom_answer()` |
| `prompt.py` | `prompt_for_field()`, `build_regex_pattern()` |
| `report.py` | `generate_report()`, `print_report()`, `print_batch_summary()` |
| `retry.py` | `with_retry()` for transient error handling |

## Data Models

### ScrapedJobCard

```python
@dataclass
class ScrapedJobCard:
    job_id: str          # LinkedIn numeric job ID
    title: str           # Job title from the card
    company: str         # Company name from the card
    location: str        # Location text from the card
    apply_type: str      # "easy_apply" | "external"
    linkedin_url: str    # https://www.linkedin.com/jobs/view/{job_id}/
```

### LiveJobEntry

Extends the concept of the existing `JobEntry` with richer metadata and status tracking.

```python
@dataclass
class LiveJobEntry:
    id: str              # LinkedIn job ID
    title: str           # Job title
    company: str         # Company name
    location: str        # Location
    apply_type: str      # "easy_apply" | "external"
    linkedin_url: str    # LinkedIn job detail URL
    external_url: str    # Resolved external application URL (empty until resolved)
    status: str          # Processing status (see valid values below)

VALID_JOB_STATUSES = (
    "pending",
    "direct_apply_completed",
    "direct_apply_failed",
    "sign_in_required",
    "account_creation_required",
    "unknown",
    "no_apply_button",
    "timeout",
)
```

### ClassificationResult

```python
@dataclass
class ClassificationResult:
    classification: PageClassification  # Enum: direct_apply, sign_in_required, etc.
    external_url: str                   # The URL that was classified
    confidence: str                     # "high", "medium", "low"
    signals: list[str]                  # Reasons for the classification
```

### LearnedNavAction

```python
@dataclass
class LearnedNavAction:
    url_pattern: str    # Regex matching the page URL
    element_role: str   # Accessibility role of the clicked element
    element_name: str   # Name/label of the clicked element
    action: str         # "click" or "dismiss"
```

### Classification Signal Patterns

The classifier uses keyword-based heuristics on accessibility snapshot labels:

| Category | Positive Signals | Negative Signals |
|----------|-----------------|-----------------|
| Direct Apply | "first name", "last name", "email", "phone", "resume", "upload" form fields present | Sign-in/account fields present |
| Sign-In Required | "sign in", "log in", "email" + "password" (without "verify password") | Application form fields present |
| Account Creation | "create account", "register", "sign up", "verify password" | Application form fields present |
| Unknown | None of the above patterns match | — |

### Learned Actions JSON Schema

```json
{
  "actions": [
    {
      "url_pattern": "careers\\.familydollar\\.com",
      "element_role": "button",
      "element_name": "Apply Now",
      "action": "click"
    }
  ]
}
```

### Queue Summary JSON Schema

```json
{
  "search_url": "https://www.linkedin.com/jobs/search/?keywords=...",
  "scraped_at": "2026-04-17T12:00:00Z",
  "total_discovered": 25,
  "jobs": [
    {
      "id": "12345",
      "title": "Software Engineer",
      "company": "Acme Corp",
      "location": "Remote",
      "apply_type": "external",
      "linkedin_url": "https://www.linkedin.com/jobs/view/12345/",
      "external_url": "https://acme.wd5.myworkdayjobs.com/...",
      "status": "direct_apply_completed"
    }
  ],
  "summary": {
    "pending": 0,
    "direct_apply_completed": 8,
    "direct_apply_failed": 2,
    "sign_in_required": 5,
    "account_creation_required": 3,
    "unknown": 4,
    "no_apply_button": 2,
    "timeout": 1
  }
}
```


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Job card extraction preserves metadata and classifies apply type

*For any* accessibility snapshot containing job card nodes, `scrape_search_page` SHALL extract every job card with its `job_id`, `title`, `company`, and `location` fields populated, AND SHALL set `apply_type` to `"easy_apply"` if and only if the card contains an Easy Apply badge, otherwise `"external"`.

**Validates: Requirements 2.1, 2.2, 2.3**

### Property 2: Deduplication removes duplicates without losing unique entries

*For any* list of `ScrapedJobCard` instances where some share the same `job_id`, the deduplicated output SHALL contain exactly one entry per unique `job_id`, AND the set of unique `job_id` values in the output SHALL equal the set of unique `job_id` values in the input.

**Validates: Requirements 2.5**

### Property 3: Queue building preserves data and filters correctly

*For any* list of unique `ScrapedJobCard` instances and any combination of `easy_only` and `external_only` filters, `build_live_queue` SHALL:
- Return `LiveJobEntry` instances where `id`, `title`, `company`, `location`, `apply_type`, and `linkedin_url` match the source `ScrapedJobCard` fields.
- When `external_only=True`, return only entries with `apply_type == "external"`.
- When `easy_only=True`, return only entries with `apply_type == "easy_apply"`.
- Set `status` to `"pending"` for all entries, which is a member of `VALID_JOB_STATUSES`.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 7.4**

### Property 4: Page classification correctness

*For any* accessibility snapshot, `classify_page` SHALL return:
- `"direct_apply"` if the snapshot contains form fields with standard application labels (first name, last name, email, phone) and does not contain sign-in or account creation signals.
- `"sign_in_required"` if the snapshot contains sign-in signals (sign in, log in, email + password without verify password) and does not contain application form fields.
- `"account_creation_required"` if the snapshot contains account creation signals (create account, register, sign up, verify password) and does not contain application form fields.
- `"unknown"` if none of the above patterns match.

**Validates: Requirements 5.2, 5.3, 5.4, 5.6**

### Property 5: Login wall detection

*For any* accessibility snapshot, `detect_login_wall` SHALL return `True` if and only if the snapshot contains LinkedIn login wall indicators (sign-in form, "Join now" prompt, session expiry message) and does not contain job search result elements.

**Validates: Requirements 1.3**

### Property 6: Summary counts match actual status distribution

*For any* list of `LiveJobEntry` instances with various `status` values, the summary report counts SHALL equal the actual count of entries per status category, and the sum of all category counts SHALL equal the total number of entries.

**Validates: Requirements 7.5**

### Property 7: LearnedNavAction serialization round-trip

*For any* list of valid `LearnedNavAction` instances, serializing to JSON and deserializing back SHALL produce an equivalent list of `LearnedNavAction` instances with identical field values.

**Validates: Requirements 9.3, 9.4**

### Property 8: URL pattern matching for learned actions

*For any* URL string and list of `LearnedNavAction` instances, `replay_learned_actions` SHALL match an action if and only if the action's `url_pattern` regex matches the URL. Actions with non-matching patterns SHALL not be replayed.

**Validates: Requirements 9.5**

### Property 9: Summary table contains all job information

*For any* list of processed `LiveJobEntry` instances, the printed summary table SHALL contain the `title`, `company`, classification, and `status` of every entry in the list.

**Validates: Requirements 10.6**

## Error Handling

### LinkedIn Scraper Errors

| Error Condition | Handling Strategy | User Impact |
|----------------|-------------------|-------------|
| LinkedIn login wall detected | Report error with message "LinkedIn login required — please log in via browser before running" | Run aborts with clear instructions |
| Search page fails to load (timeout) | Retry with `with_retry` (3 attempts, exponential backoff). If all fail, abort with error. | Run aborts after retries |
| Pagination button not found | Stop scraping, proceed with jobs collected so far | Partial results — logged as warning |
| Job card missing required fields (no ID) | Skip the card, log warning | Card omitted from queue |
| External Apply button not found | Record job status as `"no_apply_button"`, continue to next job | Job skipped, recorded in summary |
| New tab fails to open after Apply click | Record job status as `"timeout"`, continue to next job | Job skipped, recorded in summary |
| External page load timeout | Record job status as `"timeout"`, continue to next job | Job skipped, recorded in summary |

### Site Classifier Errors

| Error Condition | Handling Strategy | User Impact |
|----------------|-------------------|-------------|
| Snapshot is empty or malformed | Classify as `"unknown"`, log warning | Job recorded for manual review |
| CAPTCHA/Turnstile detected | Classify as `"unknown"`, record URL | Job recorded for manual review |
| Cookie banner dismiss fails | Log warning, proceed with classification anyway | May affect classification accuracy |
| Intermediate page redirect loop (>3) | Stop following redirects, classify current page | May classify intermediate page |
| Sign-in attempt fails | Record as `"sign_in_required"`, log the failure | Job remains in sign-in category |
| `learned_actions.json` missing or corrupt | Log warning, proceed without learned actions | No replay, fresh classification |

### Autofill Pipeline Errors

Existing error handling in `autofill_pw` modules applies unchanged:
- `fill_field` retries with exponential backoff on transient errors
- `handle_multipage` detects navigation loops and stops
- Unmatched fields trigger `prompt_for_field` for manual input
- Submit buttons trigger `manual_attention` status for user review

### CLI Errors

| Error Condition | Handling Strategy |
|----------------|-------------------|
| `--search-url` not provided | Exit with usage error |
| Config file not found | Exit with descriptive error (existing behavior) |
| Browser adapter not provided | Exit with error (existing behavior) |
| Empty queue after filtering | Exit with descriptive error |

## Testing Strategy

### Property-Based Testing

This feature is suitable for property-based testing. The core logic modules (`linkedin_scraper.py` extraction functions, `site_classifier.py` classification functions, `job_queue.py` queue building/filtering) are pure functions operating on structured data (accessibility snapshot dicts, dataclass lists) with large input spaces.

**Library**: [Hypothesis](https://hypothesis.readthedocs.io/) (already in `pyproject.toml` dev dependencies as `hypothesis>=6.100,<7`)

**Configuration**: Minimum 100 iterations per property test.

**Tag format**: Each property test includes a comment referencing the design property:
```python
# Feature: linkedin-job-discovery, Property 1: Job card extraction preserves metadata and classifies apply type
```

**Properties to implement** (9 total, from Correctness Properties section above):

1. **Job card extraction** — Generate random snapshot trees with job card nodes, verify extraction correctness and apply_type classification.
2. **Deduplication** — Generate lists with duplicate job IDs, verify unique output preserves all unique entries.
3. **Queue building and filtering** — Generate ScrapedJobCard lists, verify LiveJobEntry field preservation and filter correctness.
4. **Page classification** — Generate snapshots with various signal combinations, verify correct category assignment.
5. **Login wall detection** — Generate snapshots with/without login wall indicators, verify boolean result.
6. **Summary counts** — Generate LiveJobEntry lists with random statuses, verify count accuracy.
7. **LearnedNavAction round-trip** — Generate random LearnedNavAction lists, verify serialization/deserialization identity.
8. **URL pattern matching** — Generate URLs and LearnedNavAction lists, verify correct pattern matching.
9. **Summary table completeness** — Generate processed job lists, verify all info appears in output.

### Unit Testing (Example-Based)

Unit tests complement property tests for specific scenarios, edge cases, and integration points:

- **CLI argument parsing**: Verify `--search-url`, `--max-pages`, `--external-only` are parsed correctly with defaults.
- **Pagination stopping**: Mock browser with N pages, verify scraper stops at `max_pages`.
- **Timeout handling**: Mock browser that raises `TimeoutError`, verify status is `"timeout"`.
- **Cookie banner dismissal**: Snapshot with cookie banner elements, verify detection and dismiss.
- **CAPTCHA detection**: Snapshot with Turnstile/CAPTCHA elements, verify detection.
- **Intermediate page click-through**: Mock browser with intermediate → form page sequence.
- **Max redirect limit**: Mock browser with 4+ intermediate pages, verify stop at 3.
- **Empty queue error**: Build queue with filters that exclude everything, verify error.
- **Sign-in with credentials**: Mock browser with sign-in form, verify fill attempt.
- **Sign-in without credentials**: Verify recording of sign-in URL and fields.

### Integration Testing

Integration tests verify the orchestration wiring with mock browser adapters:

- **Full discovery flow**: Mock browser returning search results → job detail → external page → form. Verify end-to-end pipeline from scrape to fill.
- **Mixed classification flow**: Queue with direct_apply, sign_in, and unknown jobs. Verify each is handled correctly.
- **Learned actions replay**: Write learned_actions.json, run classifier on matching URL, verify actions are replayed.
- **Existing pipeline integration**: Verify `scan_form`, `match_field`, `fill_field`, `handle_multipage` are called correctly for direct_apply jobs.

### Test File Organization

```
autofill_pw/tests/
├── test_linkedin_scraper.py      # Unit + property tests for scraper
├── test_site_classifier.py       # Unit + property tests for classifier
├── test_job_queue.py             # Extended with LiveJobEntry tests
├── test_cli.py                   # Extended with discovery CLI tests
└── test_discovery_integration.py # End-to-end integration tests
```
