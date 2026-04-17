# Requirements Document

## Introduction

LinkedIn recon and auto-apply pipeline for the existing Playwright-based job application autofill system (`pw_autofill/`). The pipeline scrapes LinkedIn recommended jobs, classifies apply type (Easy Apply vs external ATS), scans application form fields, fills forms without submitting, detects account-creation gates on external ATS sites, and produces gap analysis reports identifying field patterns not covered by `applicant_config.json`. CLI integration adds a `--linkedin` mode to the existing entry point.

## Glossary

- **Pipeline**: The end-to-end LinkedIn recon and auto-apply system composed of the Scraper, Recon_Engine, Easy_Apply_Filler, External_Filler, Account_Gate_Handler, Gap_Analyzer, and CLI
- **Scraper**: The component in `pw_autofill/linkedin.py` responsible for extracting job cards from LinkedIn search results pages via iframe-aware DOM evaluation (`scrape_job_cards`, `scrape_all_pages`)
- **Recon_Engine**: The orchestrator (`run_linkedin_recon`) that coordinates scraping, apply-type detection, and field scanning across all discovered jobs
- **Easy_Apply_Filler**: The component that fills LinkedIn Easy Apply multi-step modal fields (text, dropdowns, file upload) without clicking Submit
- **External_Filler**: The component that reuses `filler.py` logic to fill forms on external ATS sites (Greenhouse, Lever, Workday, etc.) reached via LinkedIn external apply links
- **Account_Gate_Handler**: The component that detects when an external ATS requires account creation or login before showing the application form, auto-fills registration fields, and pauses for user intervention on CAPTCHAs or email verification
- **Gap_Analyzer**: The component that compares scanned field labels against `ApplicantConfig` attributes and `custom_answers` regex keys to identify uncovered fields
- **Content_Frame**: The same-origin iframe (`/preload/`) inside which LinkedIn renders job content; accessed via `page.frames` API, not `frame_locator()` or `contentFrame()`
- **ReconReport**: Dataclass aggregating scan results: job counts, apply types, ATS platform distribution, per-application field lists, matched/unmatched fields, and gap summary
- **ApplicantConfig**: Dataclass in `config.py` holding applicant data parsed from `resume.md` with JSON overrides from `applicant_config.json`
- **custom_answers**: Dictionary in `applicant_config.json` where keys are regex patterns and values are answer strings, used to match custom/screening questions

## Requirements

### Requirement 1: Job Card Scraping Validation

**User Story:** As a job seeker, I want the Scraper to reliably extract company name and location from LinkedIn job cards, so that US-only filtering and reporting are accurate.

#### Acceptance Criteria

1. WHEN the Scraper evaluates job card DOM elements inside the Content_Frame, THE Scraper SHALL extract a non-empty company name for each job card that contains a visible company element
2. WHEN the Scraper evaluates job card DOM elements inside the Content_Frame, THE Scraper SHALL extract a non-empty location string for each job card that contains a visible location element
3. WHEN a job card lacks a company or location element, THE Scraper SHALL set the missing field to an empty string and log a warning
4. THE Scraper SHALL deduplicate job cards by LinkedIn job ID so that each job appears at most once in the result list
5. WHEN pagination buttons are present and enabled, THE Scraper SHALL advance through up to `max_pages` pages of results

### Requirement 2: Apply Type Detection

**User Story:** As a job seeker, I want the Pipeline to detect whether a job uses Easy Apply or an external application link, so that the correct filling strategy is selected.

#### Acceptance Criteria

1. WHEN a job card is clicked and the detail panel loads inside the Content_Frame, THE Recon_Engine SHALL classify the job as "easy_apply" if an Easy Apply button is present
2. WHEN a job card is clicked and the detail panel loads inside the Content_Frame, THE Recon_Engine SHALL classify the job as "external" and capture the external URL if an external apply link is present
3. WHEN a job is classified as "external", THE Recon_Engine SHALL detect the ATS platform from the external URL using the `detect_ats_platform` function
4. IF neither an Easy Apply button nor an external apply link is found, THEN THE Recon_Engine SHALL classify the job as "unknown"

### Requirement 3: Easy Apply Modal Scanning

**User Story:** As a job seeker, I want the Recon_Engine to scan all fields across every step of the Easy Apply modal, so that the recon report captures the full field inventory.

#### Acceptance Criteria

1. WHEN the Easy Apply button is clicked, THE Recon_Engine SHALL wait for the modal to render before scanning fields
2. THE Recon_Engine SHALL scan fields on each step of the multi-step Easy Apply modal by clicking Next/Continue/Review buttons
3. WHEN the Submit button is reached, THE Recon_Engine SHALL stop advancing and record all fields collected up to that point
4. WHEN scanning is complete, THE Recon_Engine SHALL close the Easy Apply modal by clicking Dismiss/Discard without submitting
5. IF the modal fails to open or a step fails to load, THEN THE Recon_Engine SHALL log the error and return whatever fields were collected

### Requirement 4: External Application Scanning

**User Story:** As a job seeker, I want the Recon_Engine to open external application URLs in a new tab, scan form fields, and close the tab, so that external ATS field layouts are captured.

#### Acceptance Criteria

1. WHEN a job has an external URL, THE Recon_Engine SHALL open the URL in a new browser tab within the same BrowserContext
2. THE Recon_Engine SHALL scan all visible form fields on the external page using `scan_page_fields`
3. WHEN the external page redirects, THE Recon_Engine SHALL update the ATS platform detection using the final URL
4. WHEN scanning is complete, THE Recon_Engine SHALL close the external tab
5. IF the external page fails to load within the configured timeout, THEN THE Recon_Engine SHALL log the error and return an empty field list

### Requirement 5: Easy Apply Form Filling

**User Story:** As a job seeker, I want the Easy_Apply_Filler to fill text fields, select dropdowns, upload my resume, and answer custom questions across all Easy Apply modal steps, so that applications are prepared without manual data entry.

#### Acceptance Criteria

1. WHEN an Easy Apply modal step contains text input fields, THE Easy_Apply_Filler SHALL fill each field by matching the field label to the corresponding ApplicantConfig attribute
2. WHEN an Easy Apply modal step contains dropdown or combobox fields, THE Easy_Apply_Filler SHALL select the best matching option using the value from ApplicantConfig or custom_answers
3. WHEN an Easy Apply modal step contains a file upload field with a label matching "resume" or "cv", THE Easy_Apply_Filler SHALL upload the file specified by `ApplicantConfig.resume_path`
4. WHEN a field label matches a custom_answers regex key, THE Easy_Apply_Filler SHALL use the corresponding custom_answers value
5. THE Easy_Apply_Filler SHALL advance through each modal step by clicking Next/Continue/Review after filling fields on the current step
6. WHEN the Submit step is reached, THE Easy_Apply_Filler SHALL stop and leave the modal open for user review
7. IF a field cannot be matched to any ApplicantConfig attribute or custom_answers key, THEN THE Easy_Apply_Filler SHALL skip the field and record it as "manual_attention" in the FillReport

### Requirement 6: External Application Filling

**User Story:** As a job seeker, I want the External_Filler to reuse existing `filler.py` logic to fill forms on external ATS sites reached via LinkedIn, so that Greenhouse/Lever/Workday forms are handled consistently.

#### Acceptance Criteria

1. WHEN a job has apply_type "external" and a valid external URL, THE External_Filler SHALL open the URL in a new tab and navigate to the application form
2. THE External_Filler SHALL invoke the existing `fill_application` function from `filler.py` to fill the external form
3. THE External_Filler SHALL pass the current ApplicantConfig to `fill_application` so that all field matching and custom_answers logic is reused
4. WHEN filling is complete, THE External_Filler SHALL return a FillReport for the external application
5. THE External_Filler SHALL leave the form in a filled-but-not-submitted state


### Requirement 7: Account Creation Gate Handling

**User Story:** As a job seeker, I want the Account_Gate_Handler to detect when an external ATS requires account creation, auto-fill registration fields, and pause for my input on CAPTCHAs or email verification, so that I can proceed to the application form without manual data entry on registration pages.

#### Acceptance Criteria

1. WHEN an external ATS page displays a login or registration form instead of an application form, THE Account_Gate_Handler SHALL detect the account-creation gate by identifying registration-specific fields (e.g., "create password", "confirm password", "create account")
2. WHEN an account-creation gate is detected, THE Account_Gate_Handler SHALL auto-fill registration fields (email, name, password) using ApplicantConfig attributes and a generated password
3. IF a CAPTCHA element is detected on the registration page, THEN THE Account_Gate_Handler SHALL pause execution and prompt the user to solve the CAPTCHA manually
4. IF an email verification step is detected after registration, THEN THE Account_Gate_Handler SHALL pause execution and prompt the user to complete verification
5. WHEN the user signals that the gate has been cleared, THE Account_Gate_Handler SHALL proceed to scan or fill the application form

### Requirement 8: Gap Analysis

**User Story:** As a job seeker, I want the Gap_Analyzer to compare scanned fields against my applicant config and produce a summary of uncovered fields, so that I can update my config to improve auto-fill coverage.

#### Acceptance Criteria

1. THE Gap_Analyzer SHALL classify each scanned field label by matching it against known field patterns in `_KNOWN_FIELD_PATTERNS` and custom_answers regex keys
2. WHEN a field label matches a known pattern or custom_answers key, THE Gap_Analyzer SHALL record the field as "matched"
3. WHEN a field label does not match any known pattern or custom_answers key, THE Gap_Analyzer SHALL record the field as "unmatched" and increment the gap count for that label in `ReconReport.field_gap_summary`
4. THE Gap_Analyzer SHALL sort unmatched fields by frequency (descending) in the gap summary output
5. THE Gap_Analyzer SHALL include the gap summary in both the console output and the exported JSON report

### Requirement 9: CLI Integration

**User Story:** As a job seeker, I want a `--linkedin` CLI flag in `main.py`, so that I can run the LinkedIn recon and apply pipeline from the command line alongside existing scrape and single-URL modes.

#### Acceptance Criteria

1. WHEN the `--linkedin` flag is provided, THE CLI SHALL run the LinkedIn recon and apply pipeline instead of the default multi-site scraper
2. THE CLI SHALL accept `--linkedin-recon-only` to run recon without filling any forms
3. THE CLI SHALL accept `--linkedin-max-pages` to control how many LinkedIn result pages to scrape (default: 3)
4. THE CLI SHALL accept `--linkedin-max-scan` to control how many jobs to scan for fields (default: 20)
5. THE CLI SHALL accept `--linkedin-max-apply` to control how many jobs to auto-fill (default: 5)
6. WHEN the LinkedIn pipeline completes, THE CLI SHALL export the ReconReport as JSON to the `--report-dir` directory
7. THE CLI SHALL reuse the existing `--resume`, `--overrides`, `--us-only`, and `--headless` flags for the LinkedIn pipeline

### Requirement 10: scan_page_fields Type Compatibility

**User Story:** As a developer, I want `scan_page_fields` to accept both `Page` and `Frame` objects, so that the function works correctly when called on the LinkedIn Content_Frame.

#### Acceptance Criteria

1. THE `scan_page_fields` function signature SHALL accept `Union[Page, Frame]` as the first parameter
2. WHEN called with a Frame object, THE `scan_page_fields` function SHALL execute the field-scanning JavaScript within that Frame
3. WHEN called with a Page object, THE `scan_page_fields` function SHALL execute the field-scanning JavaScript within that Page

### Requirement 11: Recon Report Export

**User Story:** As a job seeker, I want the Pipeline to export the full recon report as a JSON file, so that I can review results offline and track field coverage over time.

#### Acceptance Criteria

1. THE Pipeline SHALL serialize the ReconReport dataclass (including nested LinkedInJob, FieldInfo, and ApplicationRecon objects) to JSON
2. THE Pipeline SHALL write the JSON report to the `--report-dir` directory with a filename containing "linkedin_recon" and a timestamp
3. WHEN the JSON report is parsed back into Python dicts, THE Pipeline SHALL produce data equivalent to the original ReconReport (round-trip property)

### Requirement 12: CLI Command Documentation

**User Story:** As a developer, I want all reusable LinkedIn pipeline CLI commands documented in `global-cli-commands.md`, so that the team can reference them per the project's operating policy.

#### Acceptance Criteria

1. WHEN a new reusable CLI command is introduced for the LinkedIn pipeline, THE documentation SHALL include the command, context (LOCAL), purpose, flag explanations, preconditions, and expected result in `global-cli-commands.md`
2. THE documentation SHALL cover at minimum: LinkedIn recon-only, LinkedIn recon-and-fill, and LinkedIn with US-only filtering commands
