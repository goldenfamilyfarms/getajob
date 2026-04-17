# Requirements Document

## Introduction

This feature automates filling out job applications using the Playwright MCP server tools instead of the existing Selenium-based autofill system. The system reads an applicant's configuration from a profile-specific config file (e.g., `andre_applicant_config.json`, `applicant_config.json`) specified at startup via the `--config` CLI argument, then uses Playwright MCP browser automation tools (`browser_navigate`, `browser_snapshot`, `browser_click`, `browser_type`, `browser_fill_form`, `browser_select_option`, etc.) to navigate to each job application page, scan form fields via accessibility snapshots, match fields to the active profile's config data using regex-based custom answer matching, fill in all fields (text, dropdowns, file uploads, EEOC), prompt the user for manual input when a field cannot be matched, learn and persist new answers back to the active profile's config file, and produce a structured fill report for each application. The system is designed to be multi-user scalable — each user maintains their own `{name}_applicant_config.json`, and all reads, writes, and learned answers are scoped to whichever config file was specified at startup.

## Glossary

- **Autofill_Engine**: The orchestration module that coordinates the end-to-end application fill process using Playwright MCP tools.
- **Active_Config_Path**: The file path to the currently loaded applicant config file, as specified by the `--config` CLI argument. All config reads and writes during a session are scoped to this path.
- **Config_Loader**: The component that reads and validates the applicant configuration from the Active_Config_Path. The Config_Loader does not hardcode any specific config file name; it operates on whichever file path is provided at startup.
- **Config_Updater**: The component that writes new question-answer pairs back to the Active_Config_Path, appending them to the `custom_answers` dictionary so that future applications using the same profile are answered automatically. The Config_Updater always writes to the same file that the Config_Loader read from.
- **Job_Queue**: The component that reads job URLs from `data/job_urls.json` and manages the list of applications to process.
- **Form_Scanner**: The component that uses `browser_snapshot` to capture an accessibility tree of the current page and extract form field metadata (labels, roles, types).
- **Field_Matcher**: The component that matches scanned form fields to the active profile's config values using direct field mapping for standard fields and regex pattern matching for custom answers.
- **Field_Filler**: The component that uses Playwright MCP tools (`browser_type`, `browser_click`, `browser_select_option`, `browser_fill_form`) to fill matched form fields.
- **Custom_Answer_Resolver**: The component that evaluates a form field's label text against the regex patterns in the active profile's `custom_answers` to find the appropriate response value.
- **Report_Generator**: The component that produces a structured JSON report summarizing the fill outcome for each job application.
- **Playwright_MCP**: The Playwright MCP server providing browser automation tools, configured in `.kiro/settings/mcp.json`.
- **Accessibility_Snapshot**: The structured tree returned by `browser_snapshot` containing element roles, names, values, and ref identifiers used for interaction.
- **Fill_Result**: A record capturing the outcome of a single field fill attempt, including field name, status, intended value, actual value, and any error.
- **Fill_Report**: An aggregated record of all Fill_Results for a single job application, including job URL, timestamp, and summary counts.
- **Interactive_Prompt**: The component that presents an unmatched form field's label to the user in the console and collects a manual text response.
- **LinkedIn_Job_ID**: The numeric identifier from `data/job_urls.json` used to construct the full LinkedIn Easy Apply URL.

## Requirements

### Requirement 1: Load Applicant Configuration from Active Profile

**User Story:** As a user, I want the system to load my personal information from the config file I specify at startup, so that my data is available for filling out applications and the system works with any user's profile.

#### Acceptance Criteria

1. WHEN the Autofill_Engine starts with a `--config` CLI argument, THE Config_Loader SHALL read the applicant data from the file path specified by that argument.
2. WHEN the Autofill_Engine starts without a `--config` CLI argument, THE Config_Loader SHALL default to reading from `applicant_config.json` in the current working directory.
3. THE Autofill_Engine SHALL store the resolved config file path as the Active_Config_Path for the duration of the session.
4. THE Config_Loader SHALL extract all top-level string fields (first_name, last_name, email, phone, location, address_line1, city, state, postal_code, country, current_company, current_title, how_did_you_hear) into a structured applicant record.
5. THE Config_Loader SHALL extract the `custom_answers` dictionary preserving regex pattern keys and their corresponding string values.
6. THE Config_Loader SHALL resolve `resume_path` relative to the config file directory into an absolute file path.
7. IF the config file at the Active_Config_Path does not exist or contains invalid JSON, THEN THE Config_Loader SHALL return a descriptive error message identifying the file path and parse failure.
8. IF a required field (first_name, last_name, email, phone, resume_path) is missing or empty, THEN THE Config_Loader SHALL return an error listing each missing field.

### Requirement 2: Load and Manage Job Queue

**User Story:** As a user, I want the system to read my list of target jobs, so that it can process applications in sequence.

#### Acceptance Criteria

1. WHEN the Autofill_Engine starts, THE Job_Queue SHALL read job entries from `data/job_urls.json`.
2. THE Job_Queue SHALL parse each entry extracting the `id`, `title`, and `isEasy` fields.
3. THE Job_Queue SHALL construct the full LinkedIn job URL for each entry using the pattern `https://www.linkedin.com/jobs/view/{id}/`.
4. WHERE a filter for `isEasy` jobs is enabled, THE Job_Queue SHALL include only entries where `isEasy` is true.
5. IF `data/job_urls.json` does not exist or contains invalid JSON, THEN THE Job_Queue SHALL return a descriptive error message.
6. IF the job list is empty after filtering, THEN THE Job_Queue SHALL return a message indicating no jobs matched the filter criteria.

### Requirement 3: Navigate to Job Application Page

**User Story:** As a user, I want the system to open each job's application page in a browser, so that the form can be filled out.

#### Acceptance Criteria

1. WHEN the Autofill_Engine processes a job entry, THE Autofill_Engine SHALL call `browser_navigate` with the constructed LinkedIn job URL.
2. WHEN the page loads, THE Autofill_Engine SHALL call `browser_snapshot` to capture the initial page state.
3. WHEN the page contains an "Easy Apply" or "Apply" button, THE Autofill_Engine SHALL call `browser_click` on that button to open the application form.
4. WHEN the application form opens, THE Autofill_Engine SHALL call `browser_snapshot` to capture the form state.
5. IF the page does not load within 30 seconds, THEN THE Autofill_Engine SHALL record a Fill_Result with status "failed" and error "page load timeout" for that job.
6. IF no apply button is found on the page, THEN THE Autofill_Engine SHALL record a Fill_Result with status "skipped" and error "no apply button found" for that job.

### Requirement 4: Scan Form Fields via Accessibility Snapshot

**User Story:** As a user, I want the system to identify all form fields on the application page, so that it knows what needs to be filled.

#### Acceptance Criteria

1. WHEN the application form is visible, THE Form_Scanner SHALL call `browser_snapshot` to obtain the accessibility tree.
2. THE Form_Scanner SHALL extract all interactive elements from the Accessibility_Snapshot including text inputs, textareas, dropdowns (select, combobox, listbox), checkboxes, radio buttons, and file upload inputs.
3. THE Form_Scanner SHALL capture each element's role, name (label text), current value, and ref identifier from the Accessibility_Snapshot.
4. THE Form_Scanner SHALL classify each field as one of: standard_field, custom_question, eeoc_field, or file_input based on the field's label text.
5. THE Form_Scanner SHALL identify EEOC fields by checking if the label text contains any of: "gender", "race", "ethnicity", "veteran", "disability", "hispanic", "transgender".
6. IF the Accessibility_Snapshot contains no interactive form elements, THEN THE Form_Scanner SHALL return an empty field inventory and log a warning.

### Requirement 5: Match Standard Fields to Config Data

**User Story:** As a user, I want the system to map standard application fields to my personal information from the active profile, so that basic fields are filled correctly.

#### Acceptance Criteria

1. THE Field_Matcher SHALL match form fields with labels containing "first name" to the active profile's `first_name` value.
2. THE Field_Matcher SHALL match form fields with labels containing "last name" to the active profile's `last_name` value.
3. THE Field_Matcher SHALL match form fields with labels containing "email" to the active profile's `email` value.
4. THE Field_Matcher SHALL match form fields with labels containing "phone" to the active profile's `phone` value.
5. THE Field_Matcher SHALL match form fields with labels containing "city" to the active profile's `city` value.
6. THE Field_Matcher SHALL match form fields with labels containing "state" or "province" to the active profile's `state` value.
7. THE Field_Matcher SHALL match form fields with labels containing "zip" or "postal" to the active profile's `postal_code` value.
8. THE Field_Matcher SHALL match form fields with labels containing "address" to the active profile's `address_line1` value.
9. THE Field_Matcher SHALL match form fields with labels containing "country" (excluding EEOC context) to the active profile's `country` value.
10. THE Field_Matcher SHALL match form fields with labels containing "linkedin" to the active profile's `linkedin` value.
11. THE Field_Matcher SHALL use case-insensitive substring matching when comparing field labels to mapping keywords.
12. WHEN a standard field label matches multiple config values, THE Field_Matcher SHALL use the most specific match (longest keyword match).

### Requirement 6: Resolve Custom Question Answers via Regex Matching

**User Story:** As a user, I want the system to answer custom application questions using my predefined regex-based answers from the active profile, so that non-standard questions are handled automatically.

#### Acceptance Criteria

1. WHEN a form field is not matched by standard field mapping, THE Custom_Answer_Resolver SHALL evaluate the field's label text against each regex pattern key in the active profile's `custom_answers`.
2. THE Custom_Answer_Resolver SHALL use case-insensitive regex matching when evaluating patterns against field labels.
3. WHEN a field label matches a regex pattern, THE Custom_Answer_Resolver SHALL return the corresponding value from the active profile's `custom_answers`.
4. WHEN a field label matches multiple regex patterns, THE Custom_Answer_Resolver SHALL use the first matching pattern in iteration order.
5. IF no regex pattern matches the field label, THEN THE Custom_Answer_Resolver SHALL delegate the field to the Interactive_Prompt for manual input from the user.
6. THE Custom_Answer_Resolver SHALL handle the following answer categories from the active profile's config: work authorization, visa sponsorship, gender identity, pronouns, education, race/ethnicity, veteran status, disability status, salary expectations, start date, relocation willingness, and referral source.

### Requirement 7: Fill Text Fields

**User Story:** As a user, I want the system to type my information into text input fields, so that text-based form fields are completed.

#### Acceptance Criteria

1. WHEN the Field_Matcher returns a value for a text input field, THE Field_Filler SHALL call `browser_click` on the field's ref to focus it.
2. THE Field_Filler SHALL call `browser_type` with the matched value and the field's ref to enter the text.
3. WHEN the field already contains a value, THE Field_Filler SHALL clear the existing content before typing the new value by using triple-click select-all followed by typing.
4. THE Field_Filler SHALL record a Fill_Result with status "success", the field name, intended value, and the ref used.
5. IF `browser_type` returns an error, THEN THE Field_Filler SHALL record a Fill_Result with status "failed" and the error message.

### Requirement 8: Handle Dropdown and Select Fields

**User Story:** As a user, I want the system to select the correct options from dropdown menus, so that selection-based fields are completed.

#### Acceptance Criteria

1. WHEN the Field_Matcher returns a value for a dropdown field (role: combobox, listbox, or select), THE Field_Filler SHALL call `browser_select_option` with the matched value and the field's ref.
2. IF `browser_select_option` does not succeed, THEN THE Field_Filler SHALL fall back to calling `browser_click` on the dropdown to open it, then `browser_snapshot` to find matching options, then `browser_click` on the matching option.
3. THE Field_Filler SHALL use case-insensitive substring matching to find the closest option when the exact value is not available.
4. IF no matching option is found in the dropdown, THEN THE Field_Filler SHALL record a Fill_Result with status "manual_attention" and list the available options in the error field.
5. WHEN a dropdown is a multi-select, THE Field_Filler SHALL select each value sequentially.

### Requirement 9: Handle File Upload (Resume)

**User Story:** As a user, I want the system to upload my resume PDF, so that the resume attachment requirement is fulfilled.

#### Acceptance Criteria

1. WHEN the Form_Scanner identifies a file upload field, THE Field_Filler SHALL attempt to upload the file at the active profile's `resume_path`.
2. THE Field_Filler SHALL use `browser_click` on the file input ref to trigger the file dialog, then use the appropriate Playwright MCP mechanism to provide the file path.
3. IF the resume file does not exist at the resolved path, THEN THE Field_Filler SHALL record a Fill_Result with status "failed" and error "resume file not found at {path}".
4. WHEN the upload completes, THE Field_Filler SHALL call `browser_snapshot` to verify the file name appears in the form.
5. IF the upload cannot be completed via Playwright MCP tools, THEN THE Field_Filler SHALL record a Fill_Result with status "manual_attention" and error "file upload requires manual intervention".

### Requirement 10: Handle Multi-Page Application Forms

**User Story:** As a user, I want the system to handle application forms that span multiple pages or steps, so that all sections are completed.

#### Acceptance Criteria

1. WHEN the application form contains a "Next", "Continue", or "Review" button, THE Autofill_Engine SHALL fill all visible fields on the current page before clicking the navigation button.
2. WHEN a navigation button is clicked, THE Autofill_Engine SHALL call `browser_snapshot` to capture the new page state and repeat the scan-match-fill cycle.
3. THE Autofill_Engine SHALL track which pages have been processed to avoid infinite loops on forms that cycle.
4. WHEN the form reaches a "Submit" or "Submit Application" button, THE Autofill_Engine SHALL NOT click it automatically and SHALL record a Fill_Result with status "manual_attention" and note "submit button found — awaiting manual review".
5. IF a page navigation results in the same page content (detected by identical Accessibility_Snapshot), THEN THE Autofill_Engine SHALL stop processing that form and record a Fill_Result with status "failed" and error "form navigation loop detected".

### Requirement 11: Generate Fill Report

**User Story:** As a user, I want a structured report of what was filled and what needs attention, so that I can review and manually complete any remaining fields.

#### Acceptance Criteria

1. WHEN all fields for a job application have been processed, THE Report_Generator SHALL produce a Fill_Report containing the job URL, job title, timestamp, the Active_Config_Path used, and a list of all Fill_Results.
2. THE Report_Generator SHALL categorize Fill_Results into: succeeded, failed, manual_attention, skipped, unmatched, and learned.
3. THE Report_Generator SHALL write the Fill_Report as a JSON file to `data/fill_reports/{job_id}_report.json`.
4. THE Report_Generator SHALL print a human-readable summary to the console showing total fields, success count, failure count, manual attention count, skipped count, unmatched count, and learned count.
5. WHEN all jobs in the queue have been processed, THE Report_Generator SHALL produce a summary report listing each job's title, URL, and outcome counts.
6. FOR ALL valid Fill_Reports, serializing to JSON then deserializing SHALL produce an equivalent Fill_Report object (round-trip property).

### Requirement 12: Error Recovery and Retry

**User Story:** As a user, I want the system to handle errors gracefully and retry when possible, so that transient failures do not block the entire batch.

#### Acceptance Criteria

1. IF a Playwright MCP tool call fails with a transient error (timeout, element not found), THEN THE Autofill_Engine SHALL retry the operation up to the active profile's `retry_max` times with exponential backoff starting at the active profile's `retry_backoff` seconds.
2. IF all retries are exhausted for a single field, THEN THE Autofill_Engine SHALL record a Fill_Result with status "failed" and continue to the next field.
3. IF all retries are exhausted for page navigation, THEN THE Autofill_Engine SHALL record the job as "failed" in the Fill_Report and continue to the next job in the queue.
4. WHEN an unexpected error occurs during processing of a job, THE Autofill_Engine SHALL catch the error, record it in the Fill_Report, and proceed to the next job.
5. THE Autofill_Engine SHALL log each retry attempt with the attempt number, field name, and error message.

### Requirement 13: Batch Processing Orchestration

**User Story:** As a user, I want the system to process multiple job applications in sequence, so that I can apply to many jobs in one session.

#### Acceptance Criteria

1. WHEN the Autofill_Engine is started with the job queue, THE Autofill_Engine SHALL process each job entry sequentially.
2. WHEN a job application is completed (all fields processed or error), THE Autofill_Engine SHALL navigate to the next job URL in the queue.
3. THE Autofill_Engine SHALL maintain a running count of processed, succeeded, failed, and skipped jobs.
4. WHEN all jobs have been processed, THE Autofill_Engine SHALL print a batch summary showing the total jobs processed and per-job outcomes.
5. WHERE a `--dry-run` option is enabled, THE Autofill_Engine SHALL scan and match fields for each job without calling any fill or click operations, and SHALL output the planned actions as a report.

### Requirement 14: Prompt for Unmatched Fields and Learn Answers to Active Profile

**User Story:** As a user, I want the system to ask me for input when it encounters a field it cannot fill automatically, and save my answer back to my profile's config file for future use, so that the system learns over time per user and I never have to answer the same question twice.

#### Acceptance Criteria

1. WHEN the Custom_Answer_Resolver cannot match a form field's label to any standard field mapping or custom_answers regex pattern, THE Interactive_Prompt SHALL display the field's label text to the user in the console and wait for a text response.
2. THE Interactive_Prompt SHALL display the field's label text clearly, prefixed with the job title and field type (e.g., text, dropdown, checkbox), so that the user has sufficient context to provide an accurate answer.
3. WHEN the user provides a text response, THE Field_Filler SHALL use that response to fill the form field using the same mechanism as any other matched value.
4. WHEN the user provides an empty response (presses Enter without typing), THE Interactive_Prompt SHALL record the field as "skipped" in the Fill_Report and leave the field unfilled.
5. WHEN the user provides a non-empty response, THE Config_Updater SHALL log the question (field label) and the answer to the console with a timestamp.
6. WHEN the user provides a non-empty response, THE Config_Updater SHALL construct a regex pattern from the field label by escaping special characters and replacing whitespace sequences with `.*`, then add the pattern-answer pair to the `custom_answers` dictionary in the file at the Active_Config_Path.
7. THE Config_Updater SHALL write the updated config to the Active_Config_Path immediately after adding the new entry, preserving all existing config data and formatting.
8. THE Config_Updater SHALL read the current contents of the Active_Config_Path before writing, to ensure any concurrent changes from other fields in the same session are preserved.
9. WHEN a subsequent application contains a field whose label matches a previously learned regex pattern, THE Custom_Answer_Resolver SHALL resolve the answer from the active profile's `custom_answers` without prompting the user again.
10. IF writing to the Active_Config_Path fails (permission error, disk full), THEN THE Config_Updater SHALL log a warning with the error details and continue processing without losing the in-memory answer for the current session.
11. FOR ALL learned question-answer pairs, writing the updated config to the Active_Config_Path as JSON then reading it back SHALL produce a config containing the new custom_answers entry with the correct pattern and value (round-trip property).

### Requirement 15: Profile-Aware Session Management

**User Story:** As a user running the system with my own config file, I want all system operations (loading data, matching fields, learning answers, writing updates) to be scoped to my config file, so that multiple users can each maintain independent profiles without interference.

#### Acceptance Criteria

1. THE Autofill_Engine SHALL accept a `--config` CLI argument specifying the path to the applicant config file to use for the session.
2. THE Autofill_Engine SHALL resolve the `--config` argument to an absolute path and store it as the Active_Config_Path before any other operations begin.
3. THE Autofill_Engine SHALL pass the Active_Config_Path to the Config_Loader, Config_Updater, and Report_Generator so that all components operate on the same profile.
4. THE Autofill_Engine SHALL log the Active_Config_Path at startup so the user can confirm which profile is in use.
5. WHEN the Config_Updater writes learned answers, THE Config_Updater SHALL write exclusively to the Active_Config_Path and SHALL NOT modify any other config file.
6. IF the `--config` argument points to a file that does not exist, THEN THE Autofill_Engine SHALL return a descriptive error message including the attempted path and exit without processing any jobs.
7. THE Autofill_Engine SHALL support config files with any valid filename following the pattern `{name}_applicant_config.json` or `applicant_config.json`, without restricting to a specific user name.
