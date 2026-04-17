# Design Document: LinkedIn Recon & Apply Pipeline

## Overview

This design extends the existing `pw_autofill/` Playwright-based job application system with a LinkedIn-specific pipeline. The pipeline scrapes LinkedIn recommended jobs, classifies apply type (Easy Apply vs external ATS), scans form fields, fills applications without submitting, handles account-creation gates on external ATS sites, and produces gap analysis reports.

The existing codebase already has partial LinkedIn recon in `linkedin.py` (data models, scraping, apply-type detection, modal scanning, external scanning, recon orchestration, JSON export). This design adds:

1. **Easy Apply form filling** — new `EasyApplyFiller` that fills modal fields step-by-step
2. **External application filling** — new `ExternalFiller` that delegates to `filler.py`'s `fill_application`
3. **Account creation gate handling** — new `AccountGateHandler` that detects registration walls, auto-fills, pauses for CAPTCHA/verification
4. **Gap analysis** — new `GapAnalyzer` that classifies fields as matched/unmatched and produces frequency-sorted summaries
5. **CLI integration** — `--linkedin`, `--linkedin-recon-only`, `--linkedin-max-pages/scan/apply` flags in `main.py`
6. **Type fix** — `scan_page_fields` accepts `Union[Page, Frame]`
7. **CLI command documentation** — `global-cli-commands.md` entries

The existing recon-only flow (`run_linkedin_recon`) remains the backbone. The new filling components plug in after recon completes, operating on the `ApplicationRecon` results.

## Architecture

```mermaid
graph TD
    CLI["main.py CLI<br/>--linkedin flags"] --> ORCH["run_linkedin_pipeline()<br/>linkedin.py"]
    ORCH --> RECON["run_linkedin_recon()<br/>(existing)"]
    RECON --> SCRAPE["scrape_all_pages()"]
    RECON --> DETECT["detect_apply_type()"]
    RECON --> SCAN_EA["scan_easy_apply_modal()"]
    RECON --> SCAN_EXT["scan_external_application()"]
    
    ORCH --> FILL_PHASE["Fill Phase<br/>(if not recon-only)"]
    FILL_PHASE --> EA_FILL["EasyApplyFiller<br/>fill_easy_apply()"]
    FILL_PHASE --> EXT_FILL["ExternalFiller<br/>fill_external()"]
    EXT_FILL --> GATE["AccountGateHandler<br/>handle_gate()"]
    EXT_FILL --> FILLER["filler.py<br/>fill_application()"]
    
    ORCH --> GAP["GapAnalyzer<br/>analyze_gaps()"]
    ORCH --> EXPORT["export_recon_report()"]
    
    EA_FILL --> FIELDS["fields.py primitives"]
    EA_FILL --> CONFIG["ApplicantConfig"]
    GATE --> CONFIG
```

### Data Flow

1. **CLI** parses `--linkedin` flags, loads `ApplicantConfig`, calls `run_linkedin_pipeline()`
2. **Recon phase** (existing `run_linkedin_recon`): scrape → detect apply type → scan fields → build `ReconReport`
3. **Fill phase** (new): iterate `ReconReport.applications`, fill up to `max_apply` jobs
   - Easy Apply: `fill_easy_apply()` opens modal, fills each step, stops at Submit
   - External: `fill_external()` opens new tab, checks for account gate, delegates to `fill_application()`
4. **Gap analysis**: `GapAnalyzer.analyze_gaps()` classifies all scanned fields, updates `ReconReport.field_gap_summary`
5. **Export**: `export_recon_report()` serializes to JSON

### Key Design Decisions

- **No new files for fillers** — `EasyApplyFiller` and `ExternalFiller` are functions in `linkedin.py`, not separate modules. The logic is LinkedIn-specific and tightly coupled to the iframe/modal DOM structure. Keeping it in `linkedin.py` avoids import cycles and keeps the module self-contained.
- **`AccountGateHandler` lives in `linkedin.py`** — It's only triggered from the LinkedIn external-apply flow. If other pipelines need gate handling later, it can be extracted.
- **`GapAnalyzer` is a set of functions, not a class** — The analysis is stateless: takes fields + config, returns classification. No need for class overhead.
- **Recon-then-fill architecture** — Recon runs first for all jobs, then fill runs on a subset. This lets the user review the recon report before committing to fills, and the `--linkedin-recon-only` flag naturally falls out.
- **Forms filled but NOT submitted** — Consistent with existing `filler.py` behavior. The user reviews and submits manually.

## Components and Interfaces

### 1. `scan_page_fields(page: Union[Page, Frame]) -> list[FieldInfo]` (modified)

**Change**: Update type annotation from `Page` to `Union[Page, Frame]`. No logic change needed — Playwright's `Frame.evaluate()` has the same API as `Page.evaluate()`.

```python
from playwright.async_api import Page, Frame

async def scan_page_fields(page: Page | Frame) -> list[FieldInfo]:
    """Scan all visible form fields. Works on both Page and Frame objects."""
```

### 2. `fill_easy_apply(page, context, job, config) -> FillReport`

Fills an Easy Apply modal step-by-step. Reuses `fields.py` primitives (`fill_text_field`, `select_dropdown`, `upload_file`) adapted for the LinkedIn modal DOM.

```python
async def fill_easy_apply(
    page: Page,
    context: BrowserContext,
    job: LinkedInJob,
    config: ApplicantConfig,
) -> FillReport:
```

**Behavior per modal step**:
1. Scan fields via `scan_page_fields(frame)`
2. For each field:
   - Match label → `ApplicantConfig` attribute via `classify_field()`
   - If no match, try `custom_answers` regex via `_match_custom()`
   - If resume/cv label, call `upload_file()`
   - If dropdown/combobox, call `select_dropdown()`
   - If text input, call `fill_text_field()`
   - If no match at all, record as `manual_attention`
3. Click Next/Continue/Review to advance
4. Stop when Submit button is detected (do NOT click)
5. Return `FillReport` with per-field results

### 3. `fill_external(context, job, config) -> FillReport`

Opens external URL in new tab, handles account gates, delegates to `fill_application()`.

```python
async def fill_external(
    context: BrowserContext,
    job: LinkedInJob,
    config: ApplicantConfig,
) -> FillReport:
```

**Flow**:
1. Open `job.external_url` in new tab
2. Wait for load, update ATS platform from final URL
3. Check for account-creation gate via `detect_account_gate(page)`
4. If gate detected, call `handle_account_gate(page, config)` — auto-fills registration, pauses for CAPTCHA/verification
5. Call `fill_application(page, config, job.external_url, job.ats_platform)`
6. Return `FillReport`
7. Leave tab open (filled but not submitted)

### 3b. `_click_through_apply_button(page, config, existing_fields) -> list[FieldInfo]`

Handles company career sites (amazon.jobs, careers.amd.com, etc.) that show a job description landing page with an "Apply Now" button before the actual application form.

```python
async def _click_through_apply_button(
    page: Page,
    config: ApplicantConfig | None,
    existing_fields: list[FieldInfo],
) -> list[FieldInfo]:
```

**Triggered by**: `scan_external_application` when the initial page scan finds ≤2 fields.

**Flow**:
1. Try a list of "Apply Now" button selectors (`_APPLY_BUTTON_SELECTORS`)
2. Click the first visible match
3. Wait for navigation/SPA transition
4. If the resulting page is an account-creation gate, attempt auto-fill via `_try_clear_gate_for_recon`
5. Scan the new page for fields
6. Return the new fields if more were found, otherwise the original list

**Button selectors** (tried in order):
- `a:has-text("Apply now")`, `button:has-text("Apply now")`
- `a:has-text("Apply for this job")`, `button:has-text("Apply for this job")`
- `a:has-text("Apply on company site")`
- `a[class*="apply"]:visible`, `button[class*="apply"]:visible`
- `[data-testid*="apply"]`

### 4. `detect_account_gate(page) -> bool`

Checks if the current page is a registration/login wall rather than an application form.

```python
async def detect_account_gate(page: Page) -> bool:
```

**Detection heuristics**:
- Presence of fields labeled "create password", "confirm password", "create account"
- Presence of "sign up", "register", "create account" buttons
- Absence of typical application fields (resume upload, cover letter)

### 5. `handle_account_gate(page, config) -> str`

Auto-fills registration fields and pauses for user intervention.  Uses
dedicated gate credentials (`config.gate_email` / `config.gate_password`)
when available, falling back to the primary email and a random password.

Before filling, attempts to switch to the sign-in form via
`_try_sign_in_on_gate` and dismisses cookie banners via
`_dismiss_cookie_banner`.

```python
async def handle_account_gate(page: Page, config: ApplicantConfig) -> str:
```

**Returns**: `"cleared"` if user signals gate is cleared, `"skipped"` if user skips.

**Behavior**:
1. Try clicking "Sign in" / "Log in" link to switch from registration to login form
2. Dismiss cookie banners
3. Fill email from `config.gate_email` (falls back to `config.email`)
4. Fill name fields from `config.first_name`, `config.last_name` (only if visible — registration forms)
5. Fill password from `config.gate_password` (falls back to random token)
6. If CAPTCHA detected (iframe with `captcha`, `recaptcha`, `hcaptcha` in src), print prompt and wait for user input
7. If email verification detected (page text contains "verify your email", "check your inbox"), print prompt and wait for user input
8. After user signals, return control to caller

### 5b. `_dismiss_cookie_banner(page) -> None`

Best-effort click on common cookie-consent accept buttons.  Called in
`scan_external_application` after page load, in `_click_through_apply_button`
after navigation, and in `handle_account_gate` before filling.

```python
async def _dismiss_cookie_banner(page: Page) -> None:
```

Tries selectors from `_COOKIE_ACCEPT_SELECTORS` in order, clicks the first
visible match, and returns.  Silently ignores failures.

### 5c. `_try_sign_in_on_gate(page) -> bool`

Clicks "Sign in" / "Log in" / "Already have an account" links on gate pages
that default to the registration form.  Returns `True` if a link was found
and clicked.

```python
async def _try_sign_in_on_gate(page: Page) -> bool:
```

### 5d. `_try_clear_gate_for_recon(page, config) -> bool`

Non-interactive gate clearing for recon scans.  Uses dedicated gate
credentials (`config.gate_email` / `config.gate_password`) and attempts
sign-in before registration.

```python
async def _try_clear_gate_for_recon(page: Page, config: ApplicantConfig) -> bool:
```

### 6. `analyze_gaps(fields, config) -> tuple[list[str], list[str], dict[str, int]]`

Classifies fields as matched/unmatched and builds frequency summary.

```python
def analyze_gaps(
    fields: list[FieldInfo],
    config: ApplicantConfig,
) -> tuple[list[str], list[str], dict[str, int]]:
    """Returns (matched_labels, unmatched_labels, gap_frequency_dict)."""
```

**Logic**:
1. For each field, extract best label (`label > aria_label > placeholder > name > id`)
2. Try `classify_field(label)` against `_KNOWN_FIELD_PATTERNS`
3. Try `_match_custom(label, config.custom_answers)`
4. If neither matches → unmatched, increment gap counter
5. Sort gap dict by frequency descending

### 7. `run_linkedin_pipeline(page, context, config, args) -> ReconReport`

Top-level orchestrator called from CLI. Coordinates recon → fill → gap analysis → export.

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
) -> ReconReport:
```

### 8. CLI additions in `main.py`

New arguments in `parse_args()`:

| Flag | Type | Default | Description |
|------|------|---------|-------------|
| `--linkedin` | `store_true` | `False` | Run LinkedIn pipeline |
| `--linkedin-recon-only` | `store_true` | `False` | Recon only, no filling |
| `--linkedin-max-pages` | `int` | `3` | Max LinkedIn result pages |
| `--linkedin-max-scan` | `int` | `20` | Max jobs to scan |
| `--linkedin-max-apply` | `int` | `5` | Max jobs to fill |

New function `run_linkedin(config, args)` in `main.py` that launches Playwright, navigates to LinkedIn jobs, calls `run_linkedin_pipeline()`.

## Data Models

### Existing (no changes)

- **`LinkedInJob`** — `title, company, location, url, apply_type, external_url, ats_platform`
- **`FieldInfo`** — `tag, field_type, label, name, id, placeholder, aria_label, role, required, options`
- **`ApplicationRecon`** — `job, fields, matched_fields, unmatched_fields, errors, timestamp`
- **`ReconReport`** — `total_jobs_found, total_scanned, easy_apply_count, external_count, applications, ats_platforms, field_gap_summary, timestamp`
- **`FillResult`** — `field_name, status, value_intended, value_actual, locator_used, error, attempts`
- **`FillReport`** — `job_url, site_name, timestamp, results`
- **`ApplicantConfig`** — `first_name, last_name, email, phone, resume_path, location, linkedin, current_company, current_title, gate_email, gate_password, dropdown_answers, extra_answers, custom_answers, retry_max, retry_delay, timeout`

### New additions

**`ReconReport` extended fields** (added to existing dataclass):

```python
@dataclass
class ReconReport:
    # ... existing fields ...
    fill_reports: list[FillReport] = field(default_factory=list)
    total_filled: int = 0
```

These track the fill results when running in full pipeline mode (not recon-only).

### Registration gate detection constants

```python
_GATE_FIELD_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"create\s+password", re.I),
    re.compile(r"confirm\s+password", re.I),
    re.compile(r"create\s+account", re.I),
    re.compile(r"sign\s+up", re.I),
    re.compile(r"register", re.I),
]

_CAPTCHA_PATTERNS: list[str] = ["captcha", "recaptcha", "hcaptcha"]

_COOKIE_ACCEPT_SELECTORS: list[str] = [
    'button:has-text("Accept all")',
    'button:has-text("Accept All")',
    'button:has-text("Accept cookies")',
    'button:has-text("Accept")',
    'button:has-text("I agree")',
    'button:has-text("OK")',
    'button:has-text("Got it")',
    # ... plus id/class/data-testid cookie selectors
]

_SIGN_IN_LINK_SELECTORS: list[str] = [
    'a:has-text("Sign in")',
    'a:has-text("Log in")',
    'a:has-text("Already have an account")',
    'button:has-text("Sign in")',
    'button:has-text("Log in")',
    # ... etc.
]
```

### JSON serialization

`export_recon_report()` already uses `dataclasses.asdict()` for nested serialization. The new `fill_reports` field (list of `FillReport`) serializes the same way since `FillReport` is a dataclass. No changes to the export function beyond including the new fields in the output dict.


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Field extraction preservation

*For any* raw job card dict where the `company` field is a non-empty string, the resulting `LinkedInJob` object SHALL have a non-empty `company` attribute; and likewise *for any* raw job card dict where the `location` field is a non-empty string, the resulting `LinkedInJob` SHALL have a non-empty `location` attribute.

**Validates: Requirements 1.1, 1.2**

### Property 2: Job ID deduplication

*For any* list of raw job card dicts (possibly containing duplicate LinkedIn job IDs), the output of `scrape_job_cards` SHALL contain at most one `LinkedInJob` per unique job ID. Equivalently: the set of job IDs in the output has the same cardinality as the output list.

**Validates: Requirements 1.4**

### Property 3: ATS platform detection

*For any* URL string containing a known ATS domain pattern (greenhouse.io, lever.co, myworkday, icims.com, etc.), `detect_ats_platform(url)` SHALL return the corresponding platform name. *For any* URL string that does not contain any known ATS domain pattern, `detect_ats_platform(url)` SHALL return `"unknown"`.

**Validates: Requirements 2.3**

### Property 4: Field classification partitioning

*For any* field label string, `classify_field(label)` SHALL return a known config key (from `_KNOWN_FIELD_PATTERNS`) if and only if the label matches one of the known regex patterns; otherwise it SHALL return `"UNKNOWN"`. The classification is exhaustive and mutually exclusive: every label maps to exactly one result.

**Validates: Requirements 5.1, 8.1, 8.2, 8.3**

### Property 5: Custom answers regex matching

*For any* field label string and *any* dict of regex-pattern keys, `_match_custom(label, custom_answers)` SHALL return `True` if and only if at least one regex key in `custom_answers` matches the label (case-insensitive). It SHALL return `False` otherwise.

**Validates: Requirements 5.4**

### Property 6: Account gate detection

*For any* set of field labels, the account-gate detector SHALL return `True` if and only if at least one label matches a registration-specific pattern (e.g., "create password", "confirm password", "create account"). *For any* set of field labels containing only typical application fields (first name, email, resume, etc.) and no registration patterns, the detector SHALL return `False`.

**Validates: Requirements 7.1**

### Property 7: Gap summary frequency sorting

*For any* gap summary dict mapping field labels to occurrence counts, the sorted output SHALL be ordered by count descending. Formally: for consecutive pairs `(label_i, count_i)` and `(label_{i+1}, count_{i+1})` in the sorted output, `count_i >= count_{i+1}`.

**Validates: Requirements 8.4**

### Property 8: ReconReport serialization round-trip

*For any* valid `ReconReport` instance (including nested `LinkedInJob`, `FieldInfo`, and `ApplicationRecon` objects), serializing to JSON via `export_recon_report` and parsing the resulting JSON back into Python dicts SHALL produce data equivalent to `dataclasses.asdict(report)`.

**Validates: Requirements 11.1, 11.3**

## Error Handling

### Scraping Errors

- **Job card extraction failure**: If `frame.evaluate()` throws inside `scrape_job_cards`, catch the exception, log a warning, and return whatever jobs were collected so far. Do not abort the entire pipeline.
- **Missing fields on job cards**: If company or location is absent from the DOM, set to empty string and log a warning (Req 1.3). Never raise on missing optional fields.
- **Pagination failure**: If clicking the next-page button fails or times out, stop pagination and return jobs collected so far.

### Apply Type Detection Errors

`detect_apply_type` uses a 4-strategy fallback chain to capture external URLs. Each strategy only fires if the previous one left `external_url` empty:

1. **New-tab interception with retry** (2 attempts, 15s timeout each): Clicks Apply, intercepts the new tab via `context.expect_page()`. Rejects `about:blank` and `linkedin.com` URLs. Cleans up all extra tabs between retries via `_close_extra_tabs()`.
2. **Same-tab navigation**: If LinkedIn navigated the main page instead of opening a tab, captures the current URL and navigates back.
3. **href extraction**: Reads `href` from the Apply button element or its parent/child `<a>` tags.
4. **DOM scraping** (`_extract_external_url_from_dom`): Searches the detail panel HTML for external links via 5 sub-strategies:
   - `<a>` with apply-button class pointing off-site
   - `<a>` inside detail panel matching known ATS/careers domains (greenhouse, lever, workday, icims, taleo, ashby, bamboohr, smartrecruiters, jobvite, oraclecloud, phenom, rippling, careers, jobs, apply)
   - LinkedIn tracking redirect links (`/redir/redirect?url=...`, `externalApply`)
   - `data-*`/`onclick` attributes on Apply buttons
   - Any off-site `<a>` in the detail panel (broadest fallback)

**Stale-tab prevention**: `_close_extra_tabs(context, main_page)` closes all browser tabs except the main LinkedIn page. It is called:
- At the top of `detect_apply_type()` before any strategy runs (prevents stale tabs from previous jobs being captured by `expect_page`)
- Inside Strategy 1's retry loop between attempts
- After each job scan in `run_linkedin_recon()` (belt-and-suspenders cleanup)

If all 4 strategies fail, `external_url` stays empty, `apply_type` is set to `"external"`, and a warning is logged. `scan_external_application` will bail early (`if not url: return []`) and the job will appear in the report with 0 fields.

### Easy Apply Modal Errors

- **Modal fails to open**: If the Easy Apply button click doesn't produce a modal within 5s, log error, return empty field list (Req 3.5).
- **Step navigation failure**: If Next/Continue button click fails, stop scanning, return fields collected so far.
- **Modal dismiss failure**: If Dismiss/Discard button is not found, try pressing Escape as fallback.

### External Application Errors

- **Page load timeout**: If external URL doesn't load within `config.timeout` ms, log error, close tab, return empty field list (Req 4.5).
- **Redirect loop**: If the page redirects more than 5 times, abort and return empty field list.
- **Apply button click-through failure**: If the landing page has ≤2 fields and no "Apply Now" button is found (or click fails), return whatever fields were found on the landing page. This is a best-effort enhancement — it does not abort the scan.

### Account Gate Errors

- **Gate detection false positive**: If the detector incorrectly identifies an application form as a registration gate, the user can skip the gate prompt. No data loss.
- **CAPTCHA/verification timeout**: The system waits indefinitely for user input. If the user closes the terminal, the browser context is cleaned up by the `finally` block.

### Form Filling Errors

- **Field fill failure**: If `fill_text_field`, `select_dropdown`, or `upload_file` raises, catch the exception, record the field as `"failed"` in `FillResult`, continue to next field. Never abort the entire form on a single field failure.
- **Custom answer regex compilation failure**: If a custom_answers key is an invalid regex, catch `re.error`, log a warning, skip that pattern. Do not crash.

### Export Errors

- **JSON serialization failure**: If `dataclasses.asdict()` fails on a nested object (shouldn't happen with standard dataclasses), catch and log. Write a partial report with an error note.
- **File write failure**: If the report directory doesn't exist, create it with `mkdir(parents=True)`. If write fails (permissions), log error and print report to stdout as fallback.

## Testing Strategy

### Property-Based Testing

**Library**: [Hypothesis](https://hypothesis.readthedocs.io/) — the standard PBT library for Python.

**Configuration**: Each property test runs a minimum of 100 examples (`@settings(max_examples=100)`).

**Tag format**: Each test includes a docstring comment: `Feature: linkedin-recon-apply, Property {N}: {title}`

Each correctness property maps to exactly one Hypothesis test:

| Property | Test Function | Generators |
|----------|--------------|------------|
| 1: Field extraction preservation | `test_field_extraction_preservation` | `st.text(min_size=1)` for company/location strings |
| 2: Job ID deduplication | `test_job_id_deduplication` | `st.lists(st.fixed_dictionaries({...}))` with repeated job IDs |
| 3: ATS platform detection | `test_ats_platform_detection` | `st.sampled_from(_ATS_PATTERNS)` + `st.text()` for URL construction |
| 4: Field classification partitioning | `test_field_classification` | `st.text()` for labels, plus labels constructed from known patterns |
| 5: Custom answers regex matching | `test_custom_answers_matching` | `st.dictionaries(st.from_regex(...), st.text())` for custom_answers, `st.text()` for labels |
| 6: Account gate detection | `test_account_gate_detection` | `st.lists(st.text())` for field labels, with/without gate patterns |
| 7: Gap summary frequency sorting | `test_gap_summary_sorting` | `st.dictionaries(st.text(min_size=1), st.integers(min_value=1))` |
| 8: ReconReport round-trip | `test_recon_report_round_trip` | Composite strategy building random `ReconReport` instances |

### Unit Tests

Unit tests complement property tests for specific examples, edge cases, and integration points:

- **CLI argument parsing**: Verify `--linkedin`, `--linkedin-recon-only`, `--linkedin-max-pages`, `--linkedin-max-scan`, `--linkedin-max-apply` parse correctly with defaults (Reqs 9.1–9.5, 9.7)
- **scan_page_fields type annotation**: Verify function signature accepts `Union[Page, Frame]` (Req 10.1)
- **Report filename format**: Verify filename contains `"linkedin_recon"` and a timestamp (Req 11.2)
- **Edge cases**: Empty job card list, empty field list, empty custom_answers dict, invalid regex in custom_answers, job card with missing company/location (Req 1.3)
- **classify_field specific examples**: Known labels like "First Name", "email", "resume" map to correct keys
- **detect_ats_platform specific examples**: Known URLs like "https://boards.greenhouse.io/company/jobs/123" → "greenhouse"
- **_is_us_role filtering**: US locations pass, non-US locations fail, ambiguous locations handled

### Test File Organization

```
tests/
  test_linkedin_properties.py    # All 8 Hypothesis property tests
  test_linkedin_unit.py          # Unit tests for pure functions + CLI
```

### Integration Testing (Manual)

The browser-interaction-heavy requirements (Reqs 3, 4, 5, 6, 7 modal/tab operations) are not amenable to automated property or unit testing. These should be validated via manual integration testing against a live LinkedIn session:

- Easy Apply modal scan + fill flow
- External tab open/scan/fill/close flow
- Account gate detection + CAPTCHA pause flow
- End-to-end `--linkedin` CLI run
