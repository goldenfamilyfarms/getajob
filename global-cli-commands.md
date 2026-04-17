# Global CLI Commands

Reusable CLI commands for the `pw_autofill` job application pipeline.

---

## LinkedIn Pipeline Commands

### 1. LinkedIn Recon Only

**Command:**

```bash
python -m pw_autofill.main --linkedin --linkedin-recon-only
```

**Context:** LOCAL

**Purpose:** Run the LinkedIn recon pipeline without filling any forms. Scrapes recommended jobs, classifies apply type (Easy Apply vs external ATS), scans form fields, and exports a JSON report. Useful for reviewing field coverage before committing to auto-fill.

**Flags:**

| Flag | Description |
|------|-------------|
| `--linkedin` | Activates the LinkedIn pipeline instead of the default multi-site scraper |
| `--linkedin-recon-only` | Runs recon only — scrapes, scans, and reports without filling any forms |

**Optional flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--linkedin-max-pages N` | `3` | Max LinkedIn result pages to scrape |
| `--linkedin-max-scan N` | `20` | Max jobs to scan for fields |
| `--headless` | off | Run browser in headless mode |
| `--report-dir DIR` | `reports` | Directory for JSON report output |
| `--resume PATH` | `resume.md` | Path to resume markdown file |
| `--overrides PATH` | `applicant_config.json` | Path to JSON config overrides |

**Preconditions:**

- Active LinkedIn session cookies in the browser profile (user must be logged in)
- `resume.md` exists at the specified path (or default)
- `applicant_config.json` exists at the specified path (or default)
- Python environment with `playwright` and project dependencies installed

**Expected Result:**

- Console output showing scraped jobs, apply types, and field scan summaries
- JSON report written to `reports/` (or `--report-dir`) with filename containing `linkedin_recon` and a timestamp
- No forms are filled or submitted
- Browser closes after recon completes

---

### 2. LinkedIn Recon and Fill

**Command:**

```bash
python -m pw_autofill.main --linkedin
```

**Context:** LOCAL

**Purpose:** Run the full LinkedIn pipeline: recon (scrape, classify, scan) followed by auto-filling up to `max_apply` applications. Easy Apply jobs are filled via the modal; external jobs are filled via `filler.py` delegation. Forms are filled but NOT submitted — the user reviews and submits manually.

**Flags:**

| Flag | Description |
|------|-------------|
| `--linkedin` | Activates the LinkedIn pipeline instead of the default multi-site scraper |

**Optional flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--linkedin-max-pages N` | `3` | Max LinkedIn result pages to scrape |
| `--linkedin-max-scan N` | `20` | Max jobs to scan for fields |
| `--linkedin-max-apply N` | `5` | Max jobs to auto-fill after recon |
| `--headless` | off | Run browser in headless mode |
| `--report-dir DIR` | `reports` | Directory for JSON report output |
| `--resume PATH` | `resume.md` | Path to resume markdown file |
| `--overrides PATH` | `applicant_config.json` | Path to JSON config overrides |

**Preconditions:**

- Active LinkedIn session cookies in the browser profile (user must be logged in)
- `resume.md` exists at the specified path (or default)
- `applicant_config.json` exists at the specified path (or default)
- Python environment with `playwright` and project dependencies installed

**Expected Result:**

- Recon phase: scrapes jobs, classifies apply types, scans fields
- Fill phase: fills up to 5 (or `--linkedin-max-apply`) applications without submitting
- Easy Apply modals are filled step-by-step and left open at the Submit step for review
- External ATS tabs are filled and left open (not submitted)
- Account creation gates on external sites are auto-filled; CAPTCHA/verification prompts pause for user input
- JSON report with recon data and fill results written to `reports/`
- Browser stays open for manual review if running in an interactive terminal

---

### 3. LinkedIn with US-Only Filtering

**Command:**

```bash
python -m pw_autofill.main --linkedin --us-only
```

**Context:** LOCAL

**Purpose:** Run the full LinkedIn pipeline but only process jobs located in the United States or marked as Remote. Non-US jobs are skipped during the fill phase. Combines with any other LinkedIn flags.

**Flags:**

| Flag | Description |
|------|-------------|
| `--linkedin` | Activates the LinkedIn pipeline instead of the default multi-site scraper |
| `--us-only` | Filters jobs to US-based or Remote positions only |

**Optional flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--linkedin-recon-only` | off | Run recon only, skip filling |
| `--linkedin-max-pages N` | `3` | Max LinkedIn result pages to scrape |
| `--linkedin-max-scan N` | `20` | Max jobs to scan for fields |
| `--linkedin-max-apply N` | `5` | Max jobs to auto-fill after recon |
| `--headless` | off | Run browser in headless mode |
| `--report-dir DIR` | `reports` | Directory for JSON report output |
| `--resume PATH` | `resume.md` | Path to resume markdown file |
| `--overrides PATH` | `applicant_config.json` | Path to JSON config overrides |

**Preconditions:**

- Active LinkedIn session cookies in the browser profile (user must be logged in)
- `resume.md` exists at the specified path (or default)
- `applicant_config.json` exists at the specified path (or default)
- Python environment with `playwright` and project dependencies installed

**Expected Result:**

- Same as the full pipeline (entry 2), but jobs with non-US locations are filtered out
- Only US-based and Remote positions are scanned and filled
- JSON report reflects the filtered job set
- Console output indicates which jobs were skipped due to location filtering

---

### 4. LinkedIn Live Submit (Auto-Apply)

**Command:**

```bash
python -m pw_autofill.main --linkedin --live --max-submit 5
```

**Context:** LOCAL

**Purpose:** Run the full LinkedIn pipeline with live submission enabled. After recon and fill phases, the pipeline will actually click Submit on filled applications (up to max-submit limit). Default max is 5 submissions per run.

**Flags:**

| Flag | Description |
|------|-------------|
| `--linkedin` | Activates the LinkedIn pipeline instead of the default multi-site scraper |
| `--live` | Enable live submission mode (default: dry-run) |
| `--max-submit 5` | Max successful submissions per run (default: 5) |

**Optional flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--confirm` | off | Enable per-job confirmation prompts before each submission |
| `--no-confirm` | off | Explicitly disable confirmation prompts |
| `--ledger-path PATH` | `reports/submission_ledger.json` | Submission ledger file path |
| `--submit-delay N` | `5.0` | Cooldown seconds between submissions |
| `--linkedin-max-pages N` | `3` | Max LinkedIn result pages to scrape |
| `--linkedin-max-scan N` | `20` | Max jobs to scan for fields |
| `--linkedin-max-apply N` | `5` | Max jobs to auto-fill after recon |
| `--headless` | off | Run browser in headless mode |
| `--report-dir DIR` | `reports` | Directory for JSON report output |
| `--resume PATH` | `resume.md` | Path to resume markdown file |
| `--overrides PATH` | `applicant_config.json` | Path to JSON config overrides |

**Preconditions:**

- Active LinkedIn session cookies in the browser profile (user must be logged in)
- `resume.md` exists at the specified path (or default)
- `applicant_config.json` exists at the specified path (or default)
- Python environment with `playwright` and project dependencies installed
- Submission ledger directory must be writable (created automatically if missing)

**Expected Result:**

- Recon phase: scrapes jobs, classifies apply types, scans fields
- Fill phase: fills up to `--linkedin-max-apply` applications
- Submit phase: clicks Submit on each filled application (Easy Apply modal or external ATS)
- Stops after 5 successful submissions (or `--max-submit` limit)
- Cooldown of 5 seconds (or `--submit-delay`) between each submission attempt
- Duplicate jobs already in the submission ledger are skipped automatically
- Submission ledger updated at `reports/submission_ledger.json` (or `--ledger-path`) with each successful submission
- JSON report includes `submit_status` and `submit_timestamp` for each job
- Run summary printed to console with submission counts (submitted, failed, skipped, dry_run)

---

### 5. LinkedIn Live Submit with Confirmation

**Command:**

```bash
python -m pw_autofill.main --linkedin --live --confirm
```

**Context:** LOCAL

**Purpose:** Run the full LinkedIn pipeline with live submission and per-job confirmation prompts. Before each submission, the pipeline pauses and shows job details, allowing the user to approve (y), skip (n), or abort (a) the run.

**Flags:**

| Flag | Description |
|------|-------------|
| `--linkedin` | Activates the LinkedIn pipeline instead of the default multi-site scraper |
| `--live` | Enable live submission mode (default: dry-run) |
| `--confirm` | Enable per-job confirmation prompts before each submission |

**Optional flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--no-confirm` | off | Explicitly disable confirmation prompts |
| `--max-submit N` | `5` | Max successful submissions per run |
| `--ledger-path PATH` | `reports/submission_ledger.json` | Submission ledger file path |
| `--submit-delay N` | `5.0` | Cooldown seconds between submissions |
| `--linkedin-max-pages N` | `3` | Max LinkedIn result pages to scrape |
| `--linkedin-max-scan N` | `20` | Max jobs to scan for fields |
| `--linkedin-max-apply N` | `5` | Max jobs to auto-fill after recon |
| `--headless` | off | Run browser in headless mode |
| `--report-dir DIR` | `reports` | Directory for JSON report output |
| `--resume PATH` | `resume.md` | Path to resume markdown file |
| `--overrides PATH` | `applicant_config.json` | Path to JSON config overrides |

**Preconditions:**

- Active LinkedIn session cookies in the browser profile (user must be logged in)
- `resume.md` exists at the specified path (or default)
- `applicant_config.json` exists at the specified path (or default)
- Python environment with `playwright` and project dependencies installed
- Submission ledger directory must be writable (created automatically if missing)
- Interactive terminal required (confirmation prompts read from stdin)

**Expected Result:**

- Recon and fill phases run as normal
- Before each submission, a prompt displays: job title, company, apply type, and fill success rate
- User responds `y`/`yes` to submit, `n`/`no` to skip that job, or `a`/`abort` to stop the run
- Approved jobs are submitted; skipped jobs are recorded as `submit_skipped_user`
- Abort stops further submissions and proceeds directly to the run summary
- Submission ledger and JSON report updated as in entry 4

---

### 6. LinkedIn Live Submit with Custom Ledger

**Command:**

```bash
python -m pw_autofill.main --linkedin --live --ledger-path path/to/ledger.json
```

**Context:** LOCAL

**Purpose:** Run the full LinkedIn pipeline with live submission using a custom ledger file path. The ledger tracks all submitted applications to prevent duplicates across runs.

**Flags:**

| Flag | Description |
|------|-------------|
| `--linkedin` | Activates the LinkedIn pipeline instead of the default multi-site scraper |
| `--live` | Enable live submission mode (default: dry-run) |
| `--ledger-path path/to/ledger.json` | Custom submission ledger file path (default: `reports/submission_ledger.json`) |

**Optional flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--confirm` | off | Enable per-job confirmation prompts before each submission |
| `--no-confirm` | off | Explicitly disable confirmation prompts |
| `--max-submit N` | `5` | Max successful submissions per run |
| `--submit-delay N` | `5.0` | Cooldown seconds between submissions |
| `--linkedin-max-pages N` | `3` | Max LinkedIn result pages to scrape |
| `--linkedin-max-scan N` | `20` | Max jobs to scan for fields |
| `--linkedin-max-apply N` | `5` | Max jobs to auto-fill after recon |
| `--headless` | off | Run browser in headless mode |
| `--report-dir DIR` | `reports` | Directory for JSON report output |
| `--resume PATH` | `resume.md` | Path to resume markdown file |
| `--overrides PATH` | `applicant_config.json` | Path to JSON config overrides |

**Preconditions:**

- Active LinkedIn session cookies in the browser profile (user must be logged in)
- `resume.md` exists at the specified path (or default)
- `applicant_config.json` exists at the specified path (or default)
- Python environment with `playwright` and project dependencies installed
- Submission ledger directory must be writable (created automatically if missing)
- Parent directory of the custom ledger path must exist or be creatable

**Expected Result:**

- Pipeline behavior identical to entry 4 (live submit mode)
- Submission ledger reads from and writes to `path/to/ledger.json` instead of the default location
- Duplicate detection uses the custom ledger file
- Run summary displays the custom ledger path
- Useful for maintaining separate ledgers per job search campaign or testing

---

### 7. LinkedIn Live Submit with Custom Cooldown

**Command:**

```bash
python -m pw_autofill.main --linkedin --live --submit-delay 10
```

**Context:** LOCAL

**Purpose:** Run the full LinkedIn pipeline with live submission and a custom cooldown between submissions. Default is 5 seconds; increase to reduce rate-limiting risk on LinkedIn or ATS platforms.

**Flags:**

| Flag | Description |
|------|-------------|
| `--linkedin` | Activates the LinkedIn pipeline instead of the default multi-site scraper |
| `--live` | Enable live submission mode (default: dry-run) |
| `--submit-delay 10` | Cooldown seconds between submissions (default: 5.0) |

**Optional flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--confirm` | off | Enable per-job confirmation prompts before each submission |
| `--no-confirm` | off | Explicitly disable confirmation prompts |
| `--max-submit N` | `5` | Max successful submissions per run |
| `--ledger-path PATH` | `reports/submission_ledger.json` | Submission ledger file path |
| `--linkedin-max-pages N` | `3` | Max LinkedIn result pages to scrape |
| `--linkedin-max-scan N` | `20` | Max jobs to scan for fields |
| `--linkedin-max-apply N` | `5` | Max jobs to auto-fill after recon |
| `--headless` | off | Run browser in headless mode |
| `--report-dir DIR` | `reports` | Directory for JSON report output |
| `--resume PATH` | `resume.md` | Path to resume markdown file |
| `--overrides PATH` | `applicant_config.json` | Path to JSON config overrides |

**Preconditions:**

- Active LinkedIn session cookies in the browser profile (user must be logged in)
- `resume.md` exists at the specified path (or default)
- `applicant_config.json` exists at the specified path (or default)
- Python environment with `playwright` and project dependencies installed
- Submission ledger directory must be writable (created automatically if missing)

**Expected Result:**

- Pipeline behavior identical to entry 4 (live submit mode)
- After each submission attempt (success or failure), the pipeline waits 10 seconds before the next job
- Console logs "Cooling down 10s before next submission..." during the wait
- Higher cooldown values reduce the risk of triggering LinkedIn or ATS rate-limiting
- Lower values (e.g., `--submit-delay 2`) speed up the run but increase rate-limiting risk


---

## Automation Platform LinkedIn Commands

> These commands use the new `autoplatform` CLI entry point. They are backward-compatible equivalents of the `pw_autofill` commands above.

### 8. LinkedIn Recon Only (Platform CLI)

**Command:**

```bash
python -m automation_platform linkedin run --recon-only
```

**Context:** LOCAL

**Purpose:** Run the LinkedIn recon pipeline via the automation platform CLI. Scrapes recommended jobs, classifies apply type, scans form fields, and exports a JSON report without filling any forms.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--applicant NAME` | `derrick` | Applicant name from the registry |
| `--recon-only` | off | Only scan jobs — don't fill or submit |
| `--us-only / --no-us-only` | `True` | Filter to US/Remote positions |
| `--max-pages N` | `3` | Max LinkedIn result pages to scrape |
| `--max-scan N` | `20` | Max jobs to scan for fields |
| `--headless` | off | Run browser in headless mode |
| `--report-dir DIR` | `reports` | Directory for report output |

**Preconditions:**

- Active LinkedIn session cookies in the browser profile
- Applicant config and resume files exist for the selected applicant
- Python environment with `playwright` and project dependencies installed
- Platform database initialized (`python -m automation_platform platform init`)

**Expected Result:**

- JSON report written to `reports/` with recon data
- No forms filled or submitted
- Browser closes after recon completes

---

### 9. LinkedIn Full Pipeline (Platform CLI)

**Command:**

```bash
python -m automation_platform linkedin run --applicant derrick
```

**Context:** LOCAL

**Purpose:** Run the full LinkedIn pipeline: recon followed by auto-filling applications. Forms are filled but NOT submitted (dry-run by default).

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--applicant NAME` | `derrick` | Applicant name from the registry |
| `--us-only / --no-us-only` | `True` | Filter to US/Remote positions |
| `--max-pages N` | `3` | Max LinkedIn result pages to scrape |
| `--max-scan N` | `20` | Max jobs to scan for fields |
| `--max-apply N` | `5` | Max jobs to auto-fill after recon |
| `--headless` | off | Run browser in headless mode |
| `--report-dir DIR` | `reports` | Directory for report output |
| `--overrides JSON` | none | JSON string of config overrides |

**Preconditions:**

- Same as entry 8

**Expected Result:**

- Recon phase: scrapes jobs, classifies apply types, scans fields
- Fill phase: fills up to `--max-apply` applications without submitting
- JSON report with recon and fill results

---

### 10. LinkedIn Live Submit (Platform CLI)

**Command:**

```bash
python -m automation_platform linkedin run --live --max-submit 5
```

**Context:** LOCAL

**Purpose:** Run the full LinkedIn pipeline with live submission enabled. After recon and fill, the pipeline submits filled applications up to the max-submit limit.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--live` | off | Enable actual submission (default: dry-run) |
| `--confirm / --no-confirm` | `True` | Require user confirmation before each submission |
| `--max-submit N` | `5` | Max successful submissions per run |
| `--submit-delay N` | `5.0` | Cooldown seconds between submissions |
| `--ledger-path PATH` | none | Path to legacy JSON ledger for migration |
| `--resume RUN_ID` | none | Resume a previous run by run_id |

**Preconditions:**

- Same as entry 8
- Interactive terminal required if `--confirm` is enabled

**Expected Result:**

- Recon, fill, and submit phases execute
- Submissions stop at `--max-submit` limit
- Duplicate jobs in the DB ledger are skipped
- JSON report includes submission outcomes


---

## Automation Platform Commands

> All commands below use the `autoplatform` CLI entry point:
> `python -m automation_platform <subcommand> <command> [OPTIONS]`

---

### 11. Platform Init

**Command:**

```bash
python -m automation_platform platform init
```

**Context:** LOCAL

**Purpose:** Initialize the automation platform: validate configuration, create directory structures (`data/`, `reports/`, `logs/`, `config/`), and create database tables.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--base-dir DIR` | cwd | Platform root directory |
| `--profile NAME` | none | User profile name for configuration loading |

**Preconditions:**

- Python environment with project dependencies installed

**Expected Result:**

- Configuration validated
- Directory structures created under the base directory
- SQLite database initialized with all tables at `data/platform.db`
- Console output confirming each step

---

### 12. Platform Status

**Command:**

```bash
python -m automation_platform platform status
```

**Context:** LOCAL

**Purpose:** Show recent workflow run history from the database, including run ID, workflow name, status, start time, and end time.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--base-dir DIR` | cwd | Platform root directory |
| `--limit N` / `-n N` | `20` | Maximum number of recent runs to display |
| `--workflow NAME` / `-w NAME` | none | Filter runs by workflow name |

**Preconditions:**

- Platform initialized (`platform init`)

**Expected Result:**

- Table of recent workflow runs with ID, workflow name, status, start/end times
- Filtered by workflow name if `--workflow` is specified

---

### 13. Platform Report

**Command:**

```bash
python -m automation_platform platform report
```

**Context:** LOCAL

**Purpose:** List report files in the `reports/` directory with filename, size, and modification date.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--base-dir DIR` | cwd | Platform root directory |
| `--workflow NAME` / `-w NAME` | none | Filter reports by workflow name (substring match on filename) |

**Preconditions:**

- Platform initialized (`platform init`)

**Expected Result:**

- Table of report files with filename, size, and modification date

---

### 14. Platform Run All Pending

**Command:**

```bash
python -m automation_platform platform run-all-pending
```

**Context:** LOCAL

**Purpose:** Execute all workflows with pending work in dependency order. Currently a placeholder — use individual workflow commands.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--base-dir DIR` | cwd | Platform root directory |

**Preconditions:**

- Platform initialized (`platform init`)

**Expected Result:**

- Placeholder message directing to individual workflow commands

---

### 15. Books Process

**Command:**

```bash
python -m automation_platform books process
```

**Context:** LOCAL

**Purpose:** Process all new PDFs in the book preparation input directory. Detects titles, splits into chapters or 50-page chunks, generates manifests, and records results in the database.

**Flags:** None

**Preconditions:**

- Platform initialized (`platform init`)
- PDF files placed in `data/book_preparation/input/`

**Expected Result:**

- Each new PDF is processed: title detected, folder created, PDF split, manifest generated
- Results recorded in the database
- Console output with processing summary

---

### 16. Books Status

**Command:**

```bash
python -m automation_platform books status
```

**Context:** LOCAL

**Purpose:** Show processing status of all books in the database, including title, split mode, processing status, sync status, chunk count, and creation date.

**Flags:** None

**Preconditions:**

- Platform initialized (`platform init`)

**Expected Result:**

- Table of processed books with metadata

---

### 17. NotebookLM Run

**Command:**

```bash
python -m automation_platform notebooklm run
```

**Context:** LOCAL

**Purpose:** Run the NotebookLM artifact generation workflow. Processes all books prepared by the book preparation workflow that haven't been processed by NotebookLM yet. Creates notebooks, uploads sources, triggers generation (report, audio, infographic, slide deck), downloads artifacts, and enqueues Notion sync.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--headless` | off | Run browser in headless mode |
| `--resume RUN_ID` | none | Resume a previous run by run_id |
| `--no-browser` | off | Run without browser (records pending generations only) |

**Preconditions:**

- Platform initialized (`platform init`)
- Books processed via `books process`
- Browser profile with NotebookLM session (unless `--no-browser`)

**Expected Result:**

- Artifacts generated and downloaded for each unprocessed book
- NotionSyncQueue entries created for each artifact
- Console output with processing summary

---

### 18. NotebookLM Status

**Command:**

```bash
python -m automation_platform notebooklm status
```

**Context:** LOCAL

**Purpose:** Show generation status of all NotebookLM artifacts in the database.

**Flags:** None

**Preconditions:**

- Platform initialized (`platform init`)

**Expected Result:**

- Table of NotebookLM generations with book ID, artifact type, status, sync status, output path

---

### 19. Notion Sync Run

**Command:**

```bash
python -m automation_platform notion-sync run
```

**Context:** LOCAL

**Purpose:** Process all pending entries in the NotionSyncQueue, dispatching each to the Notion API. Supports dry-run mode where payloads are logged but not sent.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--dry-run` | off | Generate and log payloads without sending to Notion |
| `--resume RUN_ID` | none | Resume a previous run by run_id |

**Preconditions:**

- Platform initialized (`platform init`)
- `AUTOPLATFORM_NOTION_API_KEY` environment variable set (unless `--dry-run`)
- Pending entries in the NotionSyncQueue (created by other workflows)

**Expected Result:**

- Pending sync queue entries processed and sent to Notion
- Sync state updated in the database
- Console output with sync summary

---

### 20. Notion Sync Status

**Command:**

```bash
python -m automation_platform notion-sync status
```

**Context:** LOCAL

**Purpose:** Show the current state of the Notion sync queue and sync state records.

**Flags:** None

**Preconditions:**

- Platform initialized (`platform init`)

**Expected Result:**

- Table of sync queue entries (latest 50) with workflow, source ID, type, status, page ID
- Table of sync state records with item ID, page ID, status, last synced

---

### 21. Daily Summary Run

**Command:**

```bash
python -m automation_platform daily-summary run
```

**Context:** LOCAL

**Purpose:** Run the daily synthesis workflow. Ingests activities from all configured source adapters, deduplicates and clusters them, then generates daily summary, standup update, Jira update, and knowledge capture artifacts.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--date YYYY-MM-DD` | today | Target date for the synthesis |

**Preconditions:**

- Platform initialized (`platform init`)
- Source adapter configurations (optional — gracefully degrades if adapters fail)

**Expected Result:**

- Summary artifacts written to `data/daily_synthesis/output/`
- DailySummaryRun record created/updated in the database
- Reruns for the same date update existing records (no duplicates)

---

### 22. Meeting Run

**Command:**

```bash
python -m automation_platform meeting run <SOURCE_FILE>
```

**Context:** LOCAL

**Purpose:** Process a meeting transcript or notes file. Extracts action items, decisions, blockers, and follow-ups, then records them in the database.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--title TEXT` | `"Untitled Meeting"` | Meeting title |
| `--date YYYY-MM-DD` | today | Meeting date |
| `--type TEXT` | `"general"` | Meeting type (e.g. standup, planning, retro) |
| `--project TEXT` | none | Project name associated with the meeting |
| `--meeting-id N` | none | Existing meeting ID for rerun/merge with appended notes |

**Preconditions:**

- Platform initialized (`platform init`)
- Source file exists and contains meeting text

**Expected Result:**

- Action items, decisions, blockers, and follow-ups extracted
- Meeting record and action items persisted in the database
- Summary artifact written to `data/meeting_to_action/output/`
- Reruns with `--meeting-id` merge new notes with existing records

---

### 23. Weekly Review Run

**Command:**

```bash
python -m automation_platform weekly-review run
```

**Context:** LOCAL

**Purpose:** Run the weekly review workflow. Aggregates daily summaries, meeting notes, and activities for the target week, then generates a structured weekly review.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--week YYYY-Www` | current week | Target week in ISO format (e.g. 2024-W15) |
| `--email` | off | Send weekly review digest via email |

**Preconditions:**

- Platform initialized (`platform init`)
- Daily summaries and/or meetings recorded for the target week

**Expected Result:**

- Weekly review artifact written to `data/weekly_review/output/`
- WeeklyReview record created/updated in the database
- Reruns for the same week update existing records

---

### 24. Learning Pipeline Run

**Command:**

```bash
python -m automation_platform learning run
```

**Context:** LOCAL

**Purpose:** Run the learning pipeline workflow. Generates study units from processed materials and creates a reading plan.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--plan-title TEXT` | `"Reading Plan"` | Title for the generated reading plan |
| `--source-type TEXT` | none | Filter study units by source type (e.g. book, chunk, notebooklm) |
| `--source-id TEXT` | none | Filter study units by source ID |

**Preconditions:**

- Platform initialized (`platform init`)
- Books processed via `books process` (optional — can also use manual materials)

**Expected Result:**

- Study units created in the database
- Reading plan artifact written to `data/learning_pipeline/output/`
- Console output with unit counts and plan details

---

### 25. Learning Status

**Command:**

```bash
python -m automation_platform learning status
```

**Context:** LOCAL

**Purpose:** Show current study unit progress summary with counts per status (unread, in_progress, reviewed, mastered, skipped, revisit_later).

**Flags:** None

**Preconditions:**

- Platform initialized (`platform init`)

**Expected Result:**

- Summary of study unit counts by progress status

---

### 26. Job Search Run

**Command:**

```bash
python -m automation_platform job-search run
```

**Context:** LOCAL

**Purpose:** Run the job search OS pipeline. Ingests job records from the database, deduplicates, tracks pipeline stages, links to LinkedIn application results, and identifies follow-up actions.

**Flags:** None

**Preconditions:**

- Platform initialized (`platform init`)
- Job records in the database (created by LinkedIn workflow or manual entry)

**Expected Result:**

- Jobs deduplicated and linked to LinkedIn results
- Follow-up queue identified
- Pipeline summary artifact written to `data/job_search_os/output/`

---

### 27. Job Search Status

**Command:**

```bash
python -m automation_platform job-search status
```

**Context:** LOCAL

**Purpose:** Show current job pipeline stage breakdown with counts per stage (saved, shortlisted, applied, recruiter_contact, interview_scheduled, interviewing, rejected, offer, declined, archived).

**Flags:** None

**Preconditions:**

- Platform initialized (`platform init`)

**Expected Result:**

- Summary of job counts by pipeline stage

---

### 28. Interview Prep Generate

**Command:**

```bash
python -m automation_platform interview-prep generate <JOB_ID>
```

**Context:** LOCAL

**Purpose:** Generate interview preparation artifacts for a specific job. Creates prep brief, topic areas, STAR stories, technical checklist, mock prompts, cheat sheet, and follow-up templates.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--resume TEXT` | none | Resume text content for tailored prep |
| `--recruiter-notes TEXT` | none | Notes from recruiter conversations |
| `--company-notes TEXT` | none | Notes about the company |

**Preconditions:**

- Platform initialized (`platform init`)
- Job record exists in the database with the specified ID

**Expected Result:**

- Prep artifacts generated and recorded in the database
- Artifacts written to `data/interview_prep/output/`

---

### 29. Content Capture Run

**Command:**

```bash
python -m automation_platform content-capture run --content "Your content here"
```

**Context:** LOCAL

**Purpose:** Capture and classify content for the knowledge base. Classifies content by type and topic, deduplicates by content hash, and stores in the database.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--source-type TEXT` | `"markdown"` | Source type (e.g. markdown, voice_note, chatgpt) |
| `--content TEXT` | none | Content text to capture (required) |

**Preconditions:**

- Platform initialized (`platform init`)

**Expected Result:**

- Content classified and stored in the database
- Duplicate content (by hash) is skipped

---

### 30. Command Center Generate

**Command:**

```bash
python -m automation_platform command-center generate
```

**Context:** LOCAL

**Purpose:** Generate the daily command center page. Aggregates open tasks, study status, job pipeline, reminders, and unfinished work into a single prioritized view.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--date YYYY-MM-DD` | today | Target date for the command center |
| `--email` | off | Send command center digest via email |

**Preconditions:**

- Platform initialized (`platform init`)
- Producer workflows have run (daily synthesis, learning, job search, etc.) — sections show "No data available" if producers haven't run

**Expected Result:**

- Command center markdown artifact written to `data/command_center/output/`
- CommandCenterOutput record created/updated in the database
- Regeneration for the same date updates existing records

---

### 31. Notion Maintenance Run

**Command:**

```bash
python -m automation_platform notion-maintenance run
```

**Context:** LOCAL

**Purpose:** Run Notion workspace maintenance. Detects issues (stale, duplicate, incomplete, inconsistent pages/databases) and optionally applies fixes. Defaults to dry-run mode.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--dry-run / --live` | `--dry-run` | Dry-run mode detects issues without applying fixes. Use `--live` to apply fixes |

**Preconditions:**

- Platform initialized (`platform init`)
- `AUTOPLATFORM_NOTION_API_KEY` environment variable set

**Expected Result:**

- Issues detected and reported
- In dry-run mode: actions logged but not applied
- In live mode: fixes applied to Notion workspace
- Maintenance report written to `data/notion_maintenance/output/`
- All actions recorded in the audit log

---

### 32. Bootstrap Run

**Command:**

```bash
python -m automation_platform bootstrap run --profile <NAME>
```

**Context:** LOCAL

**Purpose:** Run a bootstrap setup profile. Executes all steps in the named profile: create directories, generate starter files, clone repos, install dependencies. Never overwrites existing files unless `--force` is specified.

**Flags:**

| Flag | Default | Description |
|------|---------|-------------|
| `--profile NAME` | required | Name of the setup profile to use |
| `--force` | off | Overwrite existing files and directories |
| `--base-dir DIR` | cwd | Base directory for setup |

**Preconditions:**

- Platform initialized (`platform init`)
- Named profile exists in the profile registry

**Expected Result:**

- Setup steps executed (directories created, files generated, repos cloned)
- Steps that fail continue (PARTIAL_SUCCESS) rather than aborting
- Bootstrap report written to `data/bootstrap/output/`
- BootstrapRun record persisted in the database

---

### 33. Bootstrap Profiles

**Command:**

```bash
python -m automation_platform bootstrap profiles
```

**Context:** LOCAL

**Purpose:** List available bootstrap setup profiles with their environment, description, and step count.

**Flags:** None

**Preconditions:**

- Python environment with project dependencies installed

**Expected Result:**

- List of available profiles with name, environment, description, and step count
