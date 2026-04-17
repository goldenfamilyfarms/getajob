# Design Document: Applicant Selection

## Overview

This feature replaces the hardcoded single-applicant pipeline in `pw_autofill` with a registry-driven, CLI-selectable multi-applicant system. The operator passes `--applicant <name>` to select which profile drives the entire pipeline — config loading, resume attachment, browser profile isolation, LinkedIn credentials, and company exclusion filtering.

The design prioritizes minimal code changes: a new `registry.py` module holds the applicant registry, `main.py` gains one new CLI arg and a lookup step, and the scraper/LinkedIn pipeline each gain a company-exclusion filter. No changes to `config.py`'s `ApplicantConfig` dataclass or `load_config()` signature are required.

## Architecture

```mermaid
flowchart TD
    CLI["CLI: --applicant name"] --> REG["registry.py: APPLICANT_REGISTRY"]
    REG --> |"config_path, resume_path, profile_dir, exclusions"| MAIN["main.py: resolve_applicant()"]
    MAIN --> CFG["config.py: load_config(resume_path, overrides_path)"]
    MAIN --> |"profile_dir"| LI["linkedin.py: run_linkedin()"]
    MAIN --> |"exclusions"| SCRAPER["scraper.py: scrape_all_sites()"]
    MAIN --> |"exclusions"| LI
    CFG --> |"ApplicantConfig"| FILLER["filler.py: fill_application()"]
```

### Data Flow

1. `parse_args()` adds `--applicant` (default: `None`).
2. `main()` calls `resolve_applicant(args)` which:
   - If `--applicant` is provided: looks up the registry, returns `ApplicantProfile`.
   - If `--applicant` is omitted: falls back to legacy behavior using `--overrides` / `--resume-pdf` args and the default `.playwright-profile/` directory.
3. `load_config()` is called with the resolved resume and overrides paths (no signature change).
4. `scrape_all_sites()` receives an `exclude_companies` set and skips matching sites.
5. `run_linkedin()` receives `profile_dir` and `exclude_companies`, uses the per-applicant browser profile and filters jobs by company.

### Key Design Decisions

- **Registry as a Python dict, not a config file.** The registry is a small, static mapping (2 entries). A Python dict in `registry.py` is simpler than a YAML/JSON file, avoids a parsing step, and makes adding a new applicant a one-line change. If the registry grows beyond ~5 entries, migrating to a JSON file is straightforward.
- **No changes to `ApplicantConfig` or `load_config()`.** Company exclusions are a pipeline concern, not a config concern. They're stored in the registry and passed to scraper/LinkedIn functions directly.
- **Browser profile directory per applicant.** Each applicant gets an isolated Playwright user-data directory so LinkedIn sessions don't collide. The legacy `.playwright-profile/` is preserved for backward compatibility when `--applicant` is omitted.

## Components and Interfaces

### 1. `pw_autofill/registry.py` (NEW)

Central applicant registry module.

```python
from dataclasses import dataclass, field

@dataclass(frozen=True)
class ApplicantProfile:
    """Immutable record mapping an applicant name to their pipeline assets."""
    name: str
    config_path: str          # JSON overrides file
    resume_pdf_path: str      # PDF for upload fields
    profile_dir: str          # Playwright persistent browser profile
    exclude_companies: frozenset[str] = field(default_factory=frozenset)

APPLICANT_REGISTRY: dict[str, ApplicantProfile] = {
    "derrick": ApplicantProfile(
        name="derrick",
        config_path="applicant_config.json",
        resume_pdf_path="DGOLDEN-SSWE-.pdf",
        profile_dir=".playwright-profile-derrick",
        exclude_companies=frozenset({"Grafana Labs"}),
    ),
    "andre": ApplicantProfile(
        name="andre",
        config_path="andre_applicant_config.json",
        resume_pdf_path="Andre_Cormier_Resume_.pdf",
        profile_dir=".playwright-profile-andre",
        exclude_companies=frozenset(),
    ),
}

def get_applicant(name: str) -> ApplicantProfile:
    """Look up applicant by name (case-insensitive).
    
    Raises KeyError with valid names listed if not found.
    """
    key = name.strip().lower()
    if key not in APPLICANT_REGISTRY:
        valid = ", ".join(sorted(APPLICANT_REGISTRY.keys()))
        raise KeyError(f"Unknown applicant '{name}'. Valid names: {valid}")
    return APPLICANT_REGISTRY[key]
```

### 2. `pw_autofill/main.py` (MODIFIED)

Changes:
- Add `--applicant` argument to `parse_args()`.
- Add `resolve_applicant(args)` function that returns `(config_path, resume_pdf_path, profile_dir, exclude_companies)`.
- Modify `main()` to use resolved values.
- Pass `profile_dir` to `run_linkedin()` instead of hardcoded `.playwright-profile`.
- Pass `exclude_companies` to `scrape_all_sites()` and `run_linkedin()`.

```python
# In parse_args():
parser.add_argument(
    "--applicant", default=None,
    help="Applicant name from registry (e.g. derrick, andre). "
         "Overrides --overrides and --resume-pdf.",
)

# New function:
def resolve_applicant(args: argparse.Namespace) -> tuple[Path, Path, Path, frozenset[str]]:
    """Resolve applicant profile from CLI args.
    
    Returns (overrides_path, resume_pdf_path, profile_dir, exclude_companies).
    """
    if args.applicant:
        from pw_autofill.registry import get_applicant
        profile = get_applicant(args.applicant)
        overrides = Path(profile.config_path)
        resume_pdf = Path(profile.resume_pdf_path)
        profile_dir = Path(profile.profile_dir)
        exclude = profile.exclude_companies
        # Validate config file exists and is non-empty
        if not overrides.exists() or overrides.stat().st_size == 0:
            sys.exit(f"Error: Config file '{overrides}' is missing or empty.")
        return overrides, resume_pdf, profile_dir, exclude
    else:
        # Legacy behavior
        overrides = Path(args.overrides) if args.overrides else Path("applicant_config.json")
        resume_pdf = Path(args.resume_pdf)
        profile_dir = Path(".playwright-profile")
        return overrides, resume_pdf, profile_dir, frozenset()
```

### 3. `pw_autofill/scraper.py` (MODIFIED)

Changes to `scrape_all_sites()`:
- Add `exclude_companies: frozenset[str] = frozenset()` parameter.
- Skip sites whose `name` matches any entry in `exclude_companies` (case-insensitive).

```python
async def scrape_all_sites(
    context: BrowserContext,
    exclude_companies: frozenset[str] = frozenset(),
) -> dict[str, list[JobMatch]]:
    excluded_lower = {c.lower() for c in exclude_companies}
    all_results: dict[str, list[JobMatch]] = {}

    for site in SITES:
        name = site["name"]
        if name.lower() in excluded_lower:
            print(f"\n[⊘] Skipping {name} (excluded for this applicant)")
            continue
        # ... rest unchanged
```

### 4. `pw_autofill/linkedin.py` (MODIFIED)

Changes to the LinkedIn pipeline entry point (called from `run_linkedin()` in `main.py`):
- `run_linkedin()` accepts `profile_dir: Path` and `exclude_companies: frozenset[str]`.
- Uses `profile_dir` for `launch_persistent_context()` instead of hardcoded `.playwright-profile`.
- Filters LinkedIn jobs by company name before processing.
- Displays applicant name in login prompt.

```python
# In run_linkedin():
async def run_linkedin(
    config: ApplicantConfig,
    args: argparse.Namespace,
    profile_dir: Path,
    exclude_companies: frozenset[str] = frozenset(),
) -> None:
    user_data_dir = profile_dir.resolve()
    user_data_dir.mkdir(parents=True, exist_ok=True)
    # ... launch_persistent_context(str(user_data_dir), ...)
    
    # Login prompt includes applicant name:
    if "login" in page.url:
        applicant_name = config.first_name or "the selected applicant"
        print(f"\n⚠️  Not logged into LinkedIn.")
        print(f"Please log in as {applicant_name} in the browser window.")
        # ...
```

Company exclusion filtering in the LinkedIn pipeline:

```python
# Before processing each job:
def _is_excluded_company(company: str, exclusions: frozenset[str]) -> bool:
    return company.strip().lower() in {c.lower() for c in exclusions}
```

## Data Models

### ApplicantProfile (NEW — `registry.py`)

| Field | Type | Description |
|---|---|---|
| `name` | `str` | Lowercase applicant identifier |
| `config_path` | `str` | Relative path to JSON overrides file |
| `resume_pdf_path` | `str` | Relative path to resume PDF |
| `profile_dir` | `str` | Relative path to Playwright browser profile directory |
| `exclude_companies` | `frozenset[str]` | Company names to skip (case-insensitive matching) |

### ApplicantConfig (UNCHANGED — `config.py`)

No changes. The existing `ApplicantConfig` dataclass continues to hold all form-fill data. Company exclusions are not part of the config — they're a pipeline routing concern stored in the registry.

### Andre's Config JSON Structure (`andre_applicant_config.json`)

Populated from `andre_resume.md` (the source of truth for Andre's personal details). Follows the same schema as `applicant_config.json`:

```json
{
  "first_name": "Andre",
  "last_name": "Cormier",
  "full_name": "Andre Cormier",
  "email": "ajc0rmi3r@gmail.com",
  "phone": "4044325503",
  "resume_path": "./Andre_Cormier_Resume_.pdf",
  "location": "Cypress, TX",
  "country": "United States",
  "linkedin": "",
  "gate_email": "ajc0rmi3r@gmail.com",
  "gate_password": "[password — must be provided by operator]",
  "current_company": "Comcast",
  "current_title": "Director of Sales and Marketing Operations",
  "country_timezone": "United States, CST",
  "custom_answers": {
    "located.*USA|work.*from.*USA": "Yes",
    "eligible.*work.*country|authorized.*work": "Yes",
    "visa.*sponsor|require.*visa|require.*immigration.*sponsor": "No",
    "programming.*language.*choice|language.*of.*choice": "N/A",
    "how.*hear|how.*did.*you.*hear": "Job Board",
    "gender.*identity|what.*gender|^gender$": "[gender — must be provided by operator]",
    "gender.*pronoun|pronoun": "[pronoun — must be provided by operator]",
    "preferred.*name": "Andre Cormier",
    "education.*institution|education.*school|education.*university": "University of Houston",
    "degree.*type|degree.*level": "Some College (No Degree)",
    "field.*study|major.*study": "Business Management",
    "hispanic.*latino": "[must be provided by operator]",
    "race|ethnicity": "[must be provided by operator]",
    "transgender": "[must be provided by operator]",
    "veteran": "[must be provided by operator]",
    "disability": "[must be provided by operator]",
    "salary.*expectation|compensation": "[must be provided by operator]",
    "start.*date|earliest.*start": "Immediately",
    "willing.*relocate|live.*in.*one.*of.*the.*location|relocate.*to.*the.*job": "Yes",
    "acknowledge|confirm.*terms|agree.*terms": "true",
    "anything.*else|additional.*info": "Strategic leader with expertise in sales, marketing, and project management within technology sectors. Proven track record in developing high-performing teams and executing effective sales strategies.",
    "best.*describes.*you|which.*following.*describes": "I am a human being",
    "cover.*letter": "",
    "referred.*by|referral": "",
    "non.?compete": "No"
  }
}
```

**Source mapping from `andre_resume.md`:**
- `first_name`, `last_name`, `full_name` → parsed from header line "Andre Cormier"
- `email`, `gate_email` → `ajc0rmi3r@gmail.com` from header
- `phone` → `404-432-5503` from header (digits only)
- `location` → `Cypress, TX 77433` from header
- `current_company` → "Comcast" (most recent employer from Experience section)
- `current_title` → "Director of Sales and Marketing Operations" (most recent title)
- `education` fields → "University of Houston", "Business Management", "Some College (No Degree)"
- `anything_else` → derived from Summary section

Fields marked `[must be provided by operator]` are demographic/sensitive data not present in the resume and require manual input.


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Case-insensitive registry lookup

*For any* applicant profile in the registry and *for any* case variation of that applicant's name (uppercase, lowercase, mixed), `get_applicant()` SHALL return the correct `ApplicantProfile` for that applicant.

**Validates: Requirements 1.1, 2.4**

### Property 2: Unknown applicant names produce descriptive errors

*For any* string that is not a case variation of a registered applicant name, `get_applicant()` SHALL raise a `KeyError` whose message contains all valid applicant names.

**Validates: Requirements 1.3**

### Property 3: Registry values take precedence over CLI args

*For any* valid applicant name and *for any* arbitrary `--overrides` and `--resume-pdf` CLI argument values, when `--applicant` is provided, `resolve_applicant()` SHALL return the registry's `config_path` and `resume_pdf_path`, not the CLI argument values.

**Validates: Requirements 1.4**

### Property 4: Company exclusion filter is case-insensitive and correct

*For any* company name string and *for any* exclusion set, the company exclusion filter SHALL return `True` if and only if the company name (case-insensitive) matches an entry in the exclusion set (case-insensitive).

**Validates: Requirements 6.4, 6.5**

## Error Handling

| Scenario | Behavior | Exit Code |
|---|---|---|
| `--applicant` value not in registry | Print error with valid names, exit | 1 |
| Applicant's config JSON file missing | Print error identifying the file, exit | 1 |
| Applicant's config JSON file empty (0 bytes) | Print error identifying the file, exit | 1 |
| Applicant's config JSON is malformed | `json.loads` raises `JSONDecodeError`, propagates naturally | 1 |
| Resume PDF missing | Existing behavior — `fill_application` logs warning when upload field can't find file | N/A (continues) |
| Browser profile dir doesn't exist | `mkdir(parents=True, exist_ok=True)` creates it | N/A (continues) |

Error messages must include the applicant name and the problematic file path so the operator can fix the issue without reading code.

## Testing Strategy

### Unit Tests (example-based)

| Test | Validates |
|---|---|
| `get_applicant("derrick")` returns correct profile | Req 2.2 |
| `get_applicant("andre")` returns correct profile | Req 2.3 |
| All registry entries have non-empty config_path, resume_pdf_path, profile_dir | Req 2.1 |
| `APPLICANT_REGISTRY["derrick"].exclude_companies` contains "Grafana Labs" | Req 6.2 |
| `APPLICANT_REGISTRY["andre"].exclude_companies` is empty | Req 6.3 |
| `resolve_applicant` with `applicant=None` returns legacy paths | Req 8.1, 8.3 |
| `resolve_applicant` with `applicant=None` and custom `--overrides` uses that path | Req 8.2 |
| Missing config file triggers sys.exit | Req 3.3 |
| Empty config file triggers sys.exit | Req 3.3 |
| Andre config loads with all required fields populated | Req 7.1, 7.4 |
| Andre config resume_path references correct PDF | Req 7.3 |

### Property-Based Tests (Hypothesis)

Library: [Hypothesis](https://hypothesis.readthedocs.io/) — the standard PBT library for Python.

Each property test runs a minimum of 100 iterations.

| Property | Tag | Validates |
|---|---|---|
| Case-insensitive registry lookup | `Feature: applicant-selection, Property 1: Case-insensitive registry lookup` | Req 1.1, 2.4 |
| Unknown names produce descriptive errors | `Feature: applicant-selection, Property 2: Unknown applicant names produce descriptive errors` | Req 1.3 |
| Registry values override CLI args | `Feature: applicant-selection, Property 3: Registry values take precedence over CLI args` | Req 1.4 |
| Company exclusion filter correctness | `Feature: applicant-selection, Property 4: Company exclusion filter is case-insensitive and correct` | Req 6.4, 6.5 |

### Integration Tests

| Test | Validates |
|---|---|
| Full pipeline: select "derrick" → load config → verify ApplicantConfig fields | Req 3.1, 3.2 |
| Full pipeline: select "andre" → load config → verify ApplicantConfig fields | Req 3.1, 3.2 |
| `scrape_all_sites` with exclusions skips correct sites (mocked browser) | Req 6.4 |
| `run_linkedin` receives correct profile_dir per applicant | Req 4.1, 4.3, 4.4 |
