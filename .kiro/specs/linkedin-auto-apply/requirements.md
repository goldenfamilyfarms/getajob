# Requirements Document

## Introduction

Auto-apply extension for the existing LinkedIn recon pipeline (`pw_autofill/linkedin.py`). The current pipeline fills Easy Apply modals and external ATS forms but explicitly stops before clicking Submit. This feature adds actual submission capability: clicking Submit on Easy Apply modals, clicking Apply/Submit on external ATS forms, tracking submission outcomes, and providing safety controls (dry-run mode, per-job confirmation prompts, max-apply limits, and a persistent submission ledger to prevent duplicate applications).

## Glossary

- **Submitter**: The new component responsible for clicking Submit/Apply buttons after forms are filled, detecting submission confirmation, and recording outcomes
- **Submission_Ledger**: A persistent JSON file tracking every job that was actually submitted, keyed by LinkedIn job ID, used to prevent duplicate applications across runs
- **Easy_Apply_Filler**: The existing component in `linkedin.py` that fills Easy Apply multi-step modals; extended by the Submitter to click the final Submit button
- **External_Filler**: The existing component that fills external ATS forms via `filler.py`; extended by the Submitter to click the external Submit/Apply button
- **Pipeline**: The `run_linkedin_pipeline` orchestrator in `linkedin.py`
- **CLI**: The `main.py` entry point with argparse flags
- **ApplicantConfig**: Dataclass in `config.py` holding applicant data and settings
- **FillReport**: Dataclass in `report.py` tracking per-field fill outcomes for a single application
- **ReconReport**: Dataclass in `linkedin.py` aggregating scan results across all jobs in a pipeline run
- **dry_run**: A mode where the Pipeline fills forms and locates Submit buttons but does not click them; the current default behavior
- **live_mode**: A mode where the Pipeline fills forms and clicks Submit buttons to actually apply
- **confirmation_prompt**: An interactive CLI prompt shown before each submission in live_mode, allowing the user to approve, skip, or abort

## Requirements

### Requirement 1: Easy Apply Submission

**User Story:** As a job seeker, I want the Submitter to click the "Submit application" button on Easy Apply modals after all fields are filled, so that my LinkedIn Easy Apply applications are actually submitted.

#### Acceptance Criteria

1. WHEN live_mode is enabled and all Easy Apply modal steps have been filled, THE Submitter SHALL click the "Submit application" button
2. WHEN the Submit button is clicked, THE Submitter SHALL wait up to 10 seconds for a confirmation indicator (success toast, "Application submitted" text, or modal dismissal)
3. WHEN a confirmation indicator appears, THE Submitter SHALL record the submission as "submitted" in the FillReport
4. IF the confirmation indicator does not appear within 10 seconds, THEN THE Submitter SHALL record the submission as "submit_failed" in the FillReport and log the failure reason
5. IF any field on the final modal step has status "failed" or "manual_attention", THEN THE Submitter SHALL skip submission for that job and record it as "submit_skipped_incomplete" in the FillReport
6. WHEN dry_run mode is active, THE Submitter SHALL locate the Submit button and log its presence but not click the button

### Requirement 2: External ATS Submission

**User Story:** As a job seeker, I want the Submitter to click the Submit/Apply button on external ATS sites after forms are filled, so that external applications are actually submitted.

#### Acceptance Criteria

1. WHEN live_mode is enabled and the External_Filler has completed filling an external ATS form, THE Submitter SHALL locate the primary submit button on the page using platform-specific selectors (e.g., Greenhouse "Submit Application", Lever "Submit application", Workday "Submit", generic form submit buttons)
2. WHEN the submit button is located and clicked, THE Submitter SHALL wait up to 15 seconds for a confirmation indicator (URL change to a "thank you" or "confirmation" page, success message text, or form disappearance)
3. WHEN a confirmation indicator appears, THE Submitter SHALL record the submission as "submitted" in the FillReport
4. IF the confirmation indicator does not appear within 15 seconds, THEN THE Submitter SHALL record the submission as "submit_failed" in the FillReport
5. IF the External_Filler FillReport contains any field with status "failed", THEN THE Submitter SHALL skip submission for that job and record it as "submit_skipped_incomplete"
6. WHEN dry_run mode is active, THE Submitter SHALL locate the submit button and log its presence but not click the button

### Requirement 3: Submission Ledger

**User Story:** As a job seeker, I want a persistent ledger of all submitted applications, so that the Pipeline never submits a duplicate application to the same job and I can review my application history.

#### Acceptance Criteria

1. THE Submission_Ledger SHALL persist as a JSON file at the path specified by `--ledger-path` (default: `reports/submission_ledger.json`)
2. WHEN a submission is recorded as "submitted", THE Submission_Ledger SHALL append an entry containing: LinkedIn job ID, job title, company name, apply type, timestamp, and job URL
3. BEFORE attempting to fill or submit any job, THE Pipeline SHALL check the Submission_Ledger for the LinkedIn job ID and skip the job if an entry with status "submitted" already exists
4. WHEN a job is skipped due to a ledger match, THE Pipeline SHALL log the skip reason and increment a "skipped_duplicate" counter in the run summary
5. WHEN the ledger file does not exist, THE Submission_Ledger SHALL create a new empty ledger file
6. FOR ALL entries written to the Submission_Ledger, reading the ledger file back and parsing the JSON SHALL produce data equivalent to the original entries (round-trip property)

### Requirement 4: Dry-Run Mode

**User Story:** As a job seeker, I want a dry-run mode that fills forms and locates Submit buttons without clicking them, so that I can verify the pipeline behavior before committing to live submissions.

#### Acceptance Criteria

1. THE Pipeline SHALL default to dry_run mode when the `--live` flag is not provided
2. WHILE dry_run mode is active, THE Submitter SHALL fill all form fields, advance through modal steps, and locate Submit buttons, but SHALL NOT click any Submit or Apply button
3. WHILE dry_run mode is active, THE Pipeline SHALL log each job with the message "DRY RUN: would submit [job_title] at [company]" instead of submitting
4. WHILE dry_run mode is active, THE Pipeline SHALL NOT write any "submitted" entries to the Submission_Ledger
5. WHEN the `--live` flag is provided, THE Pipeline SHALL enable live_mode and proceed with actual submissions

### Requirement 5: Confirmation Prompt

**User Story:** As a job seeker, I want an interactive confirmation prompt before each submission in live mode, so that I can review the filled form and approve, skip, or abort the run.

#### Acceptance Criteria

1. WHEN live_mode is enabled and the `--confirm` flag is provided, THE Pipeline SHALL display a confirmation prompt before each submission showing the job title, company, apply type, and fill success rate
2. WHEN the user responds "y" or "yes" to the confirmation prompt, THE Submitter SHALL proceed with submission
3. WHEN the user responds "n" or "no" to the confirmation prompt, THE Submitter SHALL skip that job and move to the next job
4. WHEN the user responds "a" or "abort" to the confirmation prompt, THE Pipeline SHALL stop processing further jobs and proceed to the summary phase
5. WHEN the `--confirm` flag is not provided in live_mode, THE Pipeline SHALL submit each job without prompting
6. WHEN the `--no-confirm` flag is provided, THE Pipeline SHALL submit each job without prompting (explicit opt-out for clarity)

### Requirement 6: Max Apply Limit for Submissions

**User Story:** As a job seeker, I want the Pipeline to enforce a maximum number of actual submissions per run, so that I can control my application volume.

#### Acceptance Criteria

1. THE Pipeline SHALL accept a `--max-submit` flag to control the maximum number of actual submissions per run (default: 5)
2. WHEN the number of successful submissions reaches the `--max-submit` limit, THE Pipeline SHALL stop attempting further submissions and proceed to the summary phase
3. THE Pipeline SHALL log the current submission count and remaining limit before each submission attempt
4. WHEN the `--max-submit` limit is reached, THE Pipeline SHALL log "Reached max submission limit ([N]). Stopping."

### Requirement 7: Submission Status Tracking in FillReport

**User Story:** As a job seeker, I want each FillReport to include a submission status field, so that I can distinguish between jobs that were filled-only, submitted, or failed to submit.

#### Acceptance Criteria

1. THE FillReport dataclass SHALL include a `submit_status` field with possible values: "not_attempted", "submitted", "submit_failed", "submit_skipped_incomplete", "submit_skipped_duplicate", "submit_skipped_user", "dry_run"
2. THE FillReport dataclass SHALL include a `submit_timestamp` field recording when the submission was attempted (empty string when not attempted)
3. WHEN the Pipeline exports the ReconReport as JSON, THE export SHALL include the `submit_status` and `submit_timestamp` for each FillReport
4. THE Pipeline run summary SHALL display counts grouped by submit_status

### Requirement 8: CLI Flags for Auto-Apply

**User Story:** As a job seeker, I want CLI flags to control submission behavior, so that I can switch between dry-run and live modes and configure safety controls from the command line.

#### Acceptance Criteria

1. THE CLI SHALL accept `--live` to enable live submission mode (default: dry-run)
2. THE CLI SHALL accept `--confirm` to enable per-job confirmation prompts in live mode
3. THE CLI SHALL accept `--no-confirm` to explicitly disable confirmation prompts
4. THE CLI SHALL accept `--max-submit` with an integer argument to set the submission limit (default: 5)
5. THE CLI SHALL accept `--ledger-path` with a file path argument to set the submission ledger location (default: `reports/submission_ledger.json`)
6. WHEN `--live` is provided without `--linkedin`, THE CLI SHALL display an error message "The --live flag requires --linkedin mode" and exit with code 1
7. WHEN a new reusable CLI command is introduced for auto-apply, THE documentation SHALL be updated in `global-cli-commands.md` per the project operating policy

### Requirement 9: Post-Submission Cooldown

**User Story:** As a job seeker, I want the Pipeline to pause between submissions, so that rapid-fire applications do not trigger LinkedIn or ATS rate limiting.

#### Acceptance Criteria

1. WHEN a submission completes (success or failure), THE Pipeline SHALL wait a configurable cooldown period before attempting the next job
2. THE CLI SHALL accept `--submit-delay` with a float argument to set the cooldown in seconds (default: 5.0)
3. THE Pipeline SHALL log "Cooling down [N]s before next submission..." during the wait period

### Requirement 10: Submission Run Summary

**User Story:** As a job seeker, I want a clear summary at the end of each pipeline run showing how many jobs were submitted, skipped, and failed, so that I can assess the run outcome at a glance.

#### Acceptance Criteria

1. WHEN the Pipeline run completes, THE Pipeline SHALL print a summary table to the console containing: total jobs scanned, total filled, total submitted, total submit_failed, total skipped (duplicate + incomplete + user), and total dry_run
2. WHEN the Pipeline run completes, THE Pipeline SHALL include the summary counts in the exported ReconReport JSON
3. WHEN live_mode is active, THE summary SHALL display the ledger file path for reference
