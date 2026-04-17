# Requirements Document

## Introduction

This feature replaces the static `data/job_urls.json` job queue with live job discovery from LinkedIn's Jobs search page. Using the Playwright MCP browser tools, the system navigates LinkedIn search results, collects job listings into a queue, then visits each external application URL and classifies the landing page into one of three categories: Direct Apply (form loads immediately), Sign-In Required, or Account Creation Required. For Direct Apply jobs, the existing `autofill_pw` pipeline fills the application. For the other categories, the system records the classification and moves on.

## Glossary

- **LinkedIn_Scraper**: The module that navigates LinkedIn job search result pages, scrolls through listings, and extracts job metadata (ID, title, company, URL, apply type).
- **Job_Queue**: The in-memory list of discovered job entries awaiting processing, replacing the static JSON file loader.
- **Site_Classifier**: The module that navigates to an external application URL and determines whether the landing page is a Direct Apply form, requires sign-in, or requires account creation.
- **Autofill_Pipeline**: The existing `autofill_pw` package (scanner, matcher, filler, multipage handler) that fills application forms via Playwright MCP tools.
- **Easy_Apply_Job**: A LinkedIn job listing that uses LinkedIn's built-in Easy Apply modal rather than redirecting to an external site.
- **External_Job**: A LinkedIn job listing whose Apply button navigates to a third-party ATS or careers page outside LinkedIn.
- **Direct_Apply_Page**: An external application page where the form fields load immediately without requiring authentication (Category A).
- **Sign_In_Page**: An external application page that requires logging into an existing account before the application form is accessible (Category B).
- **Account_Creation_Page**: An external application page that requires creating a new account before the application form is accessible (Category C).
- **Applicant_Config**: The JSON configuration file containing the applicant's personal data, custom answers, and runtime settings (e.g., `andre_applicant_config.json`).
- **Learned_Actions_Store**: A JSON file (`learned_actions.json`) that persists navigation actions and field entries captured from manual interventions, keyed by URL pattern, so they can be replayed automatically in future runs.
- **Playwright_MCP**: The Playwright MCP server providing browser automation tools (`browser_navigate`, `browser_snapshot`, `browser_click`, `browser_type`, etc.).

## Requirements

### Requirement 1: Navigate LinkedIn Job Search Results

**User Story:** As a job seeker, I want the system to browse LinkedIn job search result pages, so that I can discover new job listings without manually copying URLs.

#### Acceptance Criteria

1. WHEN a LinkedIn job search URL is provided, THE LinkedIn_Scraper SHALL navigate to the URL using Playwright_MCP `browser_navigate`.
2. WHEN the search results page loads, THE LinkedIn_Scraper SHALL take an accessibility snapshot using Playwright_MCP `browser_snapshot`.
3. IF the LinkedIn login wall is detected instead of search results, THEN THE LinkedIn_Scraper SHALL report an error indicating the user must log in to LinkedIn before running the scraper.
4. WHEN a `max_pages` parameter is provided, THE LinkedIn_Scraper SHALL navigate through at most `max_pages` pages of search results by clicking the pagination controls.
5. WHILE on a search results page, THE LinkedIn_Scraper SHALL scroll through the full listing panel to ensure all job cards on the page are loaded before extraction.

### Requirement 2: Extract Job Listings from Search Results

**User Story:** As a job seeker, I want the system to extract structured job data from LinkedIn search results, so that each job can be queued for processing.

#### Acceptance Criteria

1. WHEN a search results snapshot is available, THE LinkedIn_Scraper SHALL extract the following metadata for each job card: LinkedIn job ID, job title, company name, and location.
2. WHEN a job card contains an "Easy Apply" badge, THE LinkedIn_Scraper SHALL mark the job entry with `apply_type` set to `"easy_apply"`.
3. WHEN a job card does not contain an "Easy Apply" badge, THE LinkedIn_Scraper SHALL mark the job entry with `apply_type` set to `"external"`.
4. THE LinkedIn_Scraper SHALL construct the LinkedIn job detail URL for each extracted job using the template `https://www.linkedin.com/jobs/view/{job_id}/`.
5. THE LinkedIn_Scraper SHALL skip duplicate job IDs encountered across multiple search result pages.

### Requirement 3: Build the Live Job Queue

**User Story:** As a job seeker, I want discovered jobs loaded into a queue, so that the system can process each one sequentially.

#### Acceptance Criteria

1. THE Job_Queue SHALL store each discovered job as a `JobEntry` containing: `id`, `title`, `company`, `location`, `apply_type`, `linkedin_url`, and `external_url` (initially empty for external jobs).
2. WHEN the LinkedIn_Scraper completes discovery, THE Job_Queue SHALL contain all unique jobs found across all scraped pages.
3. WHEN an `external_only` filter is set to true, THE Job_Queue SHALL exclude Easy_Apply_Job entries and return only External_Job entries.
4. WHEN an `easy_only` filter is set to true, THE Job_Queue SHALL exclude External_Job entries and return only Easy_Apply_Job entries.
5. IF the Job_Queue is empty after filtering, THEN THE Job_Queue SHALL report a descriptive error indicating no jobs matched the filter criteria.

### Requirement 4: Resolve External Application URLs

**User Story:** As a job seeker, I want the system to follow LinkedIn's Apply button to the external site, so that the actual application URL is captured.

#### Acceptance Criteria

1. WHEN processing an External_Job, THE LinkedIn_Scraper SHALL navigate to the job's LinkedIn detail page using Playwright_MCP `browser_navigate`.
2. WHEN the job detail page loads, THE LinkedIn_Scraper SHALL locate the external Apply button using the documented selector patterns (`button[aria-label*="Apply to"][aria-label*="company website"]` or `a[aria-label="Apply on company website"]`).
3. WHEN the external Apply button is clicked, THE LinkedIn_Scraper SHALL detect the new tab or page that opens and capture the resulting URL as the `external_url` for the job entry.
4. IF no external Apply button is found on the job detail page, THEN THE LinkedIn_Scraper SHALL record the job status as `"no_apply_button"` and move to the next job.
5. IF the external page fails to load within the configured timeout, THEN THE LinkedIn_Scraper SHALL record the job status as `"timeout"` and move to the next job.

### Requirement 5: Classify External Application Pages

**User Story:** As a job seeker, I want the system to detect what kind of page the external application lands on, so that it can decide whether to auto-fill or skip.

#### Acceptance Criteria

1. WHEN an external application page loads, THE Site_Classifier SHALL take an accessibility snapshot using Playwright_MCP `browser_snapshot`.
2. WHEN the snapshot contains visible form fields (textbox, combobox, checkbox, or file input roles) with labels matching standard application fields (first name, last name, email, phone), THE Site_Classifier SHALL classify the page as `"direct_apply"` (Category A).
3. WHEN the snapshot contains a sign-in form (elements with labels matching "sign in", "log in", "email", "password" without application-specific fields), THE Site_Classifier SHALL classify the page as `"sign_in_required"` (Category B).
4. WHEN the snapshot contains an account creation form (elements with labels matching "create account", "register", "sign up", "verify password"), THE Site_Classifier SHALL classify the page as `"account_creation_required"` (Category C).
5. IF the snapshot contains an intermediate page (e.g., a Phenom careers page with an "Apply Now" button but no form fields), THEN THE Site_Classifier SHALL click through the intermediate page and re-classify the resulting page.
6. IF the page cannot be classified into any of the three categories, THEN THE Site_Classifier SHALL classify the page as `"unknown"` and record the page URL for manual review.

### Requirement 6: Process Direct Apply Jobs (Category A)

**User Story:** As a job seeker, I want the system to auto-fill application forms on Direct Apply pages, so that I can apply without manual data entry.

#### Acceptance Criteria

1. WHEN a job is classified as `"direct_apply"`, THE Autofill_Pipeline SHALL scan the page using the existing `scan_form` function from `autofill_pw.scanner`.
2. WHEN form fields are scanned, THE Autofill_Pipeline SHALL match fields to Applicant_Config values using the existing `match_field` function from `autofill_pw.matcher`.
3. WHEN matched fields are available, THE Autofill_Pipeline SHALL fill each field using the existing `fill_field` function from `autofill_pw.filler`.
4. WHEN the form spans multiple pages, THE Autofill_Pipeline SHALL use the existing `handle_multipage` function from `autofill_pw.multipage` to navigate through form steps.
5. WHEN a submit button is detected, THE Autofill_Pipeline SHALL stop and flag the job for manual review before submission.

### Requirement 7: Record Non-Direct-Apply Job Status (Categories B and C)

**User Story:** As a job seeker, I want the system to record the classification of jobs that require sign-in or account creation, so that I can handle them later.

#### Acceptance Criteria

1. WHEN a job is classified as `"sign_in_required"`, THE Site_Classifier SHALL record the job status as `"sign_in_required"` with the external URL.
2. WHEN a job is classified as `"account_creation_required"`, THE Site_Classifier SHALL record the job status as `"account_creation_required"` with the external URL.
3. WHEN a job is classified as `"unknown"`, THE Site_Classifier SHALL record the job status as `"unknown"` with the external URL.
4. THE Job_Queue SHALL track the processing status of each job entry: `"pending"`, `"direct_apply_completed"`, `"direct_apply_failed"`, `"sign_in_required"`, `"account_creation_required"`, `"unknown"`, `"no_apply_button"`, or `"timeout"`.
5. WHEN all jobs in the queue have been processed, THE Job_Queue SHALL produce a summary report listing counts per status category.

### Requirement 8: Handle Intermediate Pages and Redirects

**User Story:** As a job seeker, I want the system to follow redirect chains and intermediate career pages, so that it reaches the actual application form.

#### Acceptance Criteria

1. WHEN an external page contains a secondary "Apply Now" or "Apply" button without form fields, THE Site_Classifier SHALL click the button and wait for the next page to load.
2. WHEN a cookie consent banner is detected on an external page, THE Site_Classifier SHALL dismiss the banner before classifying the page.
3. WHEN a Cloudflare Turnstile or CAPTCHA challenge is detected, THE Site_Classifier SHALL classify the page as `"unknown"` and record the URL for manual intervention.
4. THE Site_Classifier SHALL follow at most 3 intermediate page redirects before classifying the final page, to prevent infinite redirect loops.

### Requirement 9: Capture and Learn Manual Interventions

**User Story:** As a job seeker, I want the system to record every manual click or field entry I perform during a run, so that the system can replay those actions automatically on similar pages in future runs.

#### Acceptance Criteria

1. WHEN the Autofill_Pipeline encounters an unmatched field that requires manual input, THE Autofill_Pipeline SHALL record the field label, the value entered, and the page URL as a learned action.
2. WHEN a learned action is recorded, THE Autofill_Pipeline SHALL persist the field label pattern and answer to the Applicant_Config `custom_answers` dictionary using the existing `update_config_custom_answer` function.
3. WHEN the Site_Classifier encounters an intermediate page that requires a manual click (e.g., a non-standard "Apply" button), THE Site_Classifier SHALL record the element role, name, and page URL pattern as a learned navigation action.
4. THE system SHALL store learned navigation actions in a `learned_actions.json` file alongside the Applicant_Config, keyed by URL pattern.
5. WHEN processing a future job, THE Site_Classifier SHALL check `learned_actions.json` for matching URL patterns and replay the recorded click actions before classifying the page.
6. WHEN the Site_Classifier classifies a page as `"sign_in_required"` and credentials are available in the Applicant_Config (`gate_email` and `gate_password` fields), THE Site_Classifier SHALL attempt to fill the sign-in form and re-classify the resulting page.
7. IF sign-in credentials are not available for a `"sign_in_required"` page, THEN THE Site_Classifier SHALL record the sign-in URL and required fields for future credential configuration.

### Requirement 10: CLI Integration

**User Story:** As a job seeker, I want to run the LinkedIn job discovery and classification from the command line, so that I can control search parameters and output.

#### Acceptance Criteria

1. THE CLI SHALL accept a `--search-url` argument specifying the LinkedIn job search URL to scrape.
2. THE CLI SHALL accept a `--config` argument specifying the path to the Applicant_Config JSON file (default: `applicant_config.json`).
3. THE CLI SHALL accept a `--max-pages` argument specifying the maximum number of search result pages to scrape (default: 3).
4. THE CLI SHALL accept an `--external-only` flag to process only External_Job entries.
5. THE CLI SHALL accept a `--dry-run` flag that discovers and classifies jobs without filling any forms.
6. WHEN the run completes, THE CLI SHALL print a summary table showing each job's title, company, classification, and status.
