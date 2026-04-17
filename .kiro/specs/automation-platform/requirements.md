# Requirements Document

## Introduction

A scalable, modular Python automation platform that hosts multiple independent workflows inside a shared monorepo. The platform evolves the existing `pw_autofill/` LinkedIn job application automation tool into a proper platform architecture while adding 13 additional workflows spanning job search, learning, daily synthesis, meeting capture, content management, interview preparation, environment bootstrapping, Notion maintenance, and personal command-center generation.

The platform provides shared core infrastructure (config management, logging, storage, browser automation, reporting, email delivery, retry/error handling, database persistence, Notion publishing, summarization, source ingestion, and provider adapters) that all workflows consume. Each workflow is independently developed, tested, and run, with clean contracts and minimal cross-workflow coupling. Producer/consumer relationships between workflows are mediated through the shared persistence layer, not direct imports.

The existing `pw_autofill/` codebase (Playwright-based LinkedIn pipeline, form filler, scraper, applicant registry, ledger, config loader, and reporting) is migrated into the platform as the first workflow. The platform uses Python 3.11+, Typer for CLI, Pydantic Settings for typed config, SQLAlchemy + SQLite for persistence, Playwright for browser automation, and pytest for testing.

## Glossary

- **Platform**: The top-level automation system comprising shared infrastructure and independently runnable workflows
- **Workflow**: A self-contained automation unit with its own folder, models, runner, and tests; consumes shared infrastructure; communicates with other workflows only through the persistence layer
- **Workflow_Runner**: The entry point function for a workflow that orchestrates its pipeline steps and returns a structured result
- **Shared_Core**: The shared infrastructure package providing config, logging, storage, browser utilities, reporting, email, retry, database, file management, Notion publishing, summarization, source ingestion, and provider adapters
- **Config_Manager**: The Pydantic Settings-based configuration system supporting layered config (static, user profile, workflow-specific, learned runtime data) with env var overrides and secrets
- **Logger**: The centralized structured logging system producing per-workflow log files with consistent formatting
- **Storage_Manager**: The centrally managed path resolver providing consistent directory structures (`data/{workflow_name}/input/`, `data/{workflow_name}/output/`, `reports/`, `logs/`, `config/`)
- **Browser_Manager**: The shared Playwright session management utility providing browser context creation, persistent profiles, screenshot capture, and trace recording
- **Report_Engine**: The shared reporting and export utility supporting JSON, markdown, and email delivery output formats
- **Email_Service**: The shared SMTP-based email delivery utility for sending reports and digests
- **Retry_Handler**: The shared retry and error-handling utility implementing the standard status set (SUCCESS, FAILED, RETRYABLE_FAILURE, USER_INPUT_REQUIRED, SKIPPED, PARTIAL_SUCCESS)
- **Database**: The SQLAlchemy + SQLite persistence layer providing shared models, session management, and migration support
- **File_Manager**: The shared file and artifact management utility for organizing, tracking, and cleaning up generated files
- **Notion_Publisher**: The shared Notion API client for creating pages, database records, uploading files, and maintaining structured records
- **Summarizer**: The shared summarization and report composition utility for generating markdown summaries, stand-up updates, and digest content
- **Source_Adapter**: A pluggable ingestion interface that normalizes external data (ChatGPT threads, Git activity, Jira, etc.) into a common internal activity model
- **Provider_Adapter**: A shared adapter interface for external services (GitHub, GitLab, Jira, Notion) with consistent authentication, rate limiting, and error handling
- **CLI**: The Typer-based command-line interface providing commands for all workflows and platform operations
- **Workflow_Status**: The standard result status enum: SUCCESS, FAILED, RETRYABLE_FAILURE, USER_INPUT_REQUIRED, SKIPPED, PARTIAL_SUCCESS
- **Activity_Model**: The common internal data model for normalized activities ingested from external sources (conversation entries, coding activities, repo events, MR/PR events, Jira activities)
- **Applicant_Config**: The typed configuration for a job applicant, migrated from the existing `ApplicantConfig` dataclass in `pw_autofill/config.py`
- **Learned_Field_Memory**: A persistent store of field answers discovered during job applications, keyed by field label pattern, reusable across future applications
- **Submission_Ledger**: The persistent record of submitted job applications, migrated from the existing `SubmissionLedger` in `pw_autofill/ledger.py`
- **Book_Manifest**: Metadata record for a processed book (title, original filename, split mode, chunk list, page ranges, processing status, downstream sync status)
- **Study_Unit**: A discrete learning item generated from processed book material, with progress tracking (unread, in_progress, reviewed, mastered, skipped, revisit_later)
- **Pipeline_Stage**: A stage in the job search pipeline (saved, shortlisted, applied, recruiter_contact, interview_scheduled, interviewing, rejected, offer, declined, archived)
- **Dry_Run**: A mode where a workflow reports what actions it would take without executing irreversible operations
- **Audit_Log**: A structured record of what ran, when, what succeeded/failed/why, what files were generated, what user prompts were required, what source inputs were used, what Notion pages were touched, and what pipeline stage items are in

## Requirements

---

### Requirement 1: Platform Project Structure

**User Story:** As a developer, I want the platform organized as a Python monorepo with a clear separation between shared infrastructure and individual workflows, so that each workflow can be developed, tested, and run independently.

#### Acceptance Criteria

1. THE Platform SHALL organize code into a shared core package and individual workflow packages, each in its own directory
2. THE Platform SHALL provide a top-level `pyproject.toml` declaring all dependencies (Python 3.11+, Playwright, SQLAlchemy, Pydantic, Pydantic Settings, Typer, pandas, openpyxl, pypdf, PyMuPDF, requests, httpx, pytest)
3. WHEN a new workflow is added, THE Platform SHALL require only a new workflow directory with models, runner, and tests — no changes to shared infrastructure or other workflows
4. THE Platform SHALL migrate the existing `pw_autofill/` codebase into the LinkedIn workflow package, preserving all current functionality (scraping, Easy Apply filling, external ATS filling, account gate handling, gap analysis, submission, ledger, reporting)
5. THE Platform SHALL maintain backward compatibility with existing CLI commands documented in `global-cli-commands.md` during migration

---

### Requirement 2: Layered Configuration Management

**User Story:** As a developer, I want a typed, layered configuration system, so that platform settings, user profiles, workflow-specific config, and learned runtime data are managed consistently with env var overrides and secret isolation.

#### Acceptance Criteria

1. THE Config_Manager SHALL use Pydantic Settings to define typed configuration models with validation
2. THE Config_Manager SHALL support four configuration layers loaded in priority order: static defaults, user profile config, workflow-specific config, learned runtime data (highest priority)
3. THE Config_Manager SHALL resolve secrets exclusively from environment variables, not from config files
4. WHEN a required configuration field is missing across all layers, THE Config_Manager SHALL raise a descriptive error identifying the missing field and which layers were checked
5. THE Config_Manager SHALL support per-workflow configuration sections that do not interfere with other workflows
6. FOR ALL valid configuration objects, serializing to dict then reconstructing SHALL produce an equivalent configuration object (round-trip property)

---

### Requirement 3: Centralized Structured Logging

**User Story:** As a developer, I want centralized structured logging with per-workflow log files, so that I can debug workflow runs independently without sifting through unrelated output.

#### Acceptance Criteria

1. THE Logger SHALL produce structured log entries containing timestamp, log level, workflow name, and message
2. THE Logger SHALL write per-workflow log files to the `logs/` directory using the naming convention `{workflow_name}_{date}.log`
3. THE Logger SHALL support configurable log levels per workflow via the Config_Manager
4. WHEN multiple workflows run in the same process, THE Logger SHALL route each workflow's log entries to the correct per-workflow log file
5. THE Logger SHALL also emit log entries to stdout for interactive use

---

### Requirement 4: Centralized Storage Path Management

**User Story:** As a developer, I want a single source of truth for all file paths, so that workflows use consistent directory structures and no workflow hardcodes paths.

#### Acceptance Criteria

1. THE Storage_Manager SHALL resolve all workflow data paths using the convention `data/{workflow_name}/input/` and `data/{workflow_name}/output/`
2. THE Storage_Manager SHALL resolve report paths to `reports/`, log paths to `logs/`, and config paths to `config/`
3. THE Storage_Manager SHALL create directories on first access if they do not exist
4. WHEN a workflow requests a storage path, THE Storage_Manager SHALL return an absolute `pathlib.Path` object
5. THE Storage_Manager SHALL prevent workflows from writing outside their designated directories

---

### Requirement 5: Shared Browser Automation Utilities

**User Story:** As a developer, I want shared Playwright session management, so that browser-based workflows reuse consistent context creation, persistent profiles, screenshot capture, and trace recording.

#### Acceptance Criteria

1. THE Browser_Manager SHALL create Playwright browser contexts with configurable user agent, headless mode, and persistent profile directory
2. THE Browser_Manager SHALL support persistent browser profiles for session cookie reuse across runs (migrating the existing `.playwright-profile-{applicant}` pattern)
3. THE Browser_Manager SHALL provide a screenshot capture utility that saves screenshots to the workflow's output directory with timestamped filenames
4. THE Browser_Manager SHALL provide a trace recording utility for debugging browser automation failures
5. IF a browser context fails to launch, THEN THE Browser_Manager SHALL return a descriptive error including the browser type, profile path, and failure reason

---

### Requirement 6: Shared Reporting and Export Utilities

**User Story:** As a developer, I want shared reporting utilities, so that all workflows produce consistent JSON and markdown reports without duplicating export logic.

#### Acceptance Criteria

1. THE Report_Engine SHALL serialize workflow results to JSON with consistent formatting (indented, UTF-8, timestamped filenames)
2. THE Report_Engine SHALL generate markdown reports from structured data using configurable templates
3. THE Report_Engine SHALL write reports to the `reports/` directory using the naming convention `{workflow_name}_{timestamp}.{format}`
4. FOR ALL report objects, serializing to JSON then parsing back SHALL produce data equivalent to the original report (round-trip property)
5. THE Report_Engine SHALL support optional email delivery of generated reports via the Email_Service

---

### Requirement 7: Shared Email Delivery

**User Story:** As a developer, I want a shared SMTP email utility, so that workflows can send reports and digests without each implementing email logic.

#### Acceptance Criteria

1. THE Email_Service SHALL send emails via SMTP using credentials resolved from environment variables
2. THE Email_Service SHALL support file attachments for report delivery
3. THE Email_Service SHALL support plain text and HTML email bodies
4. IF SMTP connection fails, THEN THE Email_Service SHALL return a RETRYABLE_FAILURE status with the connection error details
5. THE Email_Service SHALL log each send attempt with recipient, subject, attachment count, and outcome

---

### Requirement 8: Shared Retry and Error Handling

**User Story:** As a developer, I want a shared retry and error-handling pattern, so that all workflows use consistent status codes and retry logic for transient failures.

#### Acceptance Criteria

1. THE Retry_Handler SHALL define the standard Workflow_Status enum: SUCCESS, FAILED, RETRYABLE_FAILURE, USER_INPUT_REQUIRED, SKIPPED, PARTIAL_SUCCESS
2. THE Retry_Handler SHALL retry operations returning RETRYABLE_FAILURE up to a configurable maximum with exponential backoff
3. THE Retry_Handler SHALL support structured failure handling for browser timeouts, selector changes, API failures, and missing configuration
4. WHEN an operation exceeds the maximum retry count, THE Retry_Handler SHALL escalate the status to FAILED and include all attempt details in the result
5. THE Retry_Handler SHALL log each retry attempt with the attempt number, delay, and failure reason

---

### Requirement 9: Shared Database Persistence Layer

**User Story:** As a developer, I want a shared SQLAlchemy + SQLite persistence layer, so that all workflows store and query structured data through a common ORM without each managing its own database connection.

#### Acceptance Criteria

1. THE Database SHALL use SQLAlchemy ORM with a SQLite backend, configurable via the Config_Manager
2. THE Database SHALL provide shared base models and session management that all workflow models inherit from
3. THE Database SHALL support the following record types: workflow runs, audit log entries, and Notion sync state — plus workflow-specific models defined by each workflow
4. THE Database SHALL support schema migrations for adding new workflow models without breaking existing data
5. WHEN a database operation fails, THE Database SHALL return a structured error with the operation type, table name, and failure reason
6. THE Database SHALL support concurrent read access from multiple workflow runs

---

### Requirement 10: Shared Notion Publishing Utilities

**User Story:** As a developer, I want a shared Notion API client, so that workflows publishing to Notion use consistent page creation, database record management, file upload, and sync state tracking.

#### Acceptance Criteria

1. THE Notion_Publisher SHALL create parent and child pages in Notion with structured content (headings, text blocks, file embeds)
2. THE Notion_Publisher SHALL create and update database records with typed properties
3. THE Notion_Publisher SHALL upload file attachments to Notion pages
4. THE Notion_Publisher SHALL track sync state per item (last synced timestamp, Notion page ID, sync status) in the Database
5. IF the Notion API returns a rate limit error, THEN THE Notion_Publisher SHALL retry with backoff using the Retry_Handler
6. THE Notion_Publisher SHALL support dry-run mode where sync payloads are generated and logged but not sent to Notion

---

### Requirement 11: Shared Summarization and Report Composition

**User Story:** As a developer, I want shared summarization utilities, so that workflows generating summaries (daily synthesis, weekly review, meeting notes) use consistent deduplication, clustering, and markdown generation.

#### Acceptance Criteria

1. THE Summarizer SHALL deduplicate activity entries by content hash before composing summaries
2. THE Summarizer SHALL cluster activities by topic or project for grouped presentation
3. THE Summarizer SHALL distinguish between discussion, implementation, and publication activities in generated summaries
4. THE Summarizer SHALL generate markdown output with configurable section headings and formatting
5. WHEN input activities are empty, THE Summarizer SHALL produce a summary indicating no activities were recorded for the period

---

### Requirement 12: Shared Source Ingestion Abstractions

**User Story:** As a developer, I want pluggable source adapters, so that workflows ingesting external data (ChatGPT, Git, Jira, etc.) normalize inputs into a common activity model through a consistent interface.

#### Acceptance Criteria

1. THE Source_Adapter interface SHALL define a common method signature that accepts source-specific configuration and returns a list of Activity_Model entries
2. THE Platform SHALL provide concrete Source_Adapter implementations: chatgpt_source_adapter, kiro_source_adapter, git_source_adapter, gitlab_source_adapter, github_source_adapter, jira_source_adapter
3. THE Activity_Model SHALL normalize all source data into typed entries: conversation_entry, coding_activity, repo_event, mr_pr_event, jira_activity
4. WHEN a Source_Adapter cannot connect to its source, THE Source_Adapter SHALL return an empty result set and log a warning rather than failing the entire workflow
5. FOR ALL Activity_Model entries produced by a Source_Adapter, serializing to dict then reconstructing SHALL produce an equivalent entry (round-trip property)

---

### Requirement 13: Shared Provider Adapters

**User Story:** As a developer, I want shared provider adapters for external services, so that GitHub, GitLab, Jira, and Notion integrations use consistent authentication, rate limiting, and error handling.

#### Acceptance Criteria

1. THE Provider_Adapter interface SHALL define common methods for authentication, request execution, rate limit handling, and error mapping
2. THE Platform SHALL provide concrete Provider_Adapter implementations for GitHub, GitLab, Jira, and Notion
3. THE Provider_Adapter SHALL resolve authentication credentials from environment variables via the Config_Manager
4. WHEN a Provider_Adapter encounters a rate limit response, THE Provider_Adapter SHALL wait for the specified retry-after period before retrying
5. IF a Provider_Adapter cannot authenticate, THEN THE Provider_Adapter SHALL return a FAILED status with the service name and authentication error

---

### Requirement 14: Shared File and Artifact Management

**User Story:** As a developer, I want shared file and artifact management, so that workflows track generated files consistently and can clean up temporary artifacts.

#### Acceptance Criteria

1. THE File_Manager SHALL register generated artifacts with metadata (workflow name, artifact type, file path, creation timestamp, size)
2. THE File_Manager SHALL provide a cleanup utility that removes temporary artifacts older than a configurable retention period
3. THE File_Manager SHALL prevent deletion of artifacts that are referenced by other workflows or marked as permanent
4. WHEN an artifact is registered, THE File_Manager SHALL verify the file exists at the specified path

---


### Requirement 15: LinkedIn / Job Application Workflow

**User Story:** As a job seeker, I want the existing LinkedIn job application automation migrated into the platform as a supervised Playwright-based workflow, so that I can discover jobs, autofill applications, record outcomes, and generate reports using the platform's shared infrastructure.

#### Acceptance Criteria

1. THE LinkedIn Workflow SHALL migrate all existing functionality from `pw_autofill/` (scraping, Easy Apply filling, external ATS filling, account gate handling, gap analysis, submission, ledger, reporting) into the platform workflow structure
2. THE LinkedIn Workflow SHALL implement the following workflow states: DISCOVER_JOB, OPEN_JOB, CHECK_APPLICATION_TYPE, HANDLE_AUTH, HANDLE_ACCOUNT_CREATION, START_APPLICATION, FILL_FIELDS, ATTACH_RESUME, PROMPT_FOR_UNKNOWN_FIELD, SAVE_FIELD_MEMORY, REVIEW_BEFORE_SUBMIT, SUBMIT_OR_STOP, RECORD_RESULT, NEXT_JOB
3. WHEN a job is discovered, THE LinkedIn Workflow SHALL detect the application type (Easy Apply vs external ATS) and select the appropriate filling strategy
4. WHEN a login or account creation page is detected, THE LinkedIn Workflow SHALL handle authentication using stored credentials and pause for user intervention on CAPTCHAs or email verification
5. THE LinkedIn Workflow SHALL autofill known fields using the stored Applicant_Config and Learned_Field_Memory
6. WHEN a field cannot be matched to any known answer, THE LinkedIn Workflow SHALL prompt the user for input and save the answer to Learned_Field_Memory for future reuse
7. THE LinkedIn Workflow SHALL require user confirmation before clicking Submit on any application (supervised automation)
8. THE LinkedIn Workflow SHALL record application outcomes in the Database with: company, role, job URL, remote/hybrid/on-site, date applied, success/failure, failure reason, login required, account created, resume attached, notes, screenshot path
9. THE LinkedIn Workflow SHALL generate reports and optionally email them via the Report_Engine and Email_Service
10. THE LinkedIn Workflow SHALL use the Submission_Ledger to prevent duplicate applications across runs

---

### Requirement 16: Learned Field Memory

**User Story:** As a job seeker, I want the LinkedIn workflow to remember answers I provide for unknown fields, so that future applications with similar fields are filled automatically without re-prompting.

#### Acceptance Criteria

1. THE Learned_Field_Memory SHALL persist field answers in the Database keyed by a normalized field label pattern
2. THE Learned_Field_Memory SHALL store answers for: work authorization, sponsorship, salary, years of experience, preferred name, notice period, location questions, willingness to relocate, and veteran/disability self-identification
3. WHEN a field label matches a Learned_Field_Memory entry, THE LinkedIn Workflow SHALL use the stored answer with high confidence
4. THE Learned_Field_Memory SHALL support per-applicant answer isolation so that different applicants maintain separate learned answers
5. THE Learned_Field_Memory SHALL encrypt or securely store sensitive self-identification data (veteran status, disability status) at rest
6. FOR ALL entries written to Learned_Field_Memory, reading back by the same key SHALL return the original value (round-trip property)

---

### Requirement 17: Book / Learning Material Preparation Workflow

**User Story:** As a learner, I want to process PDFs of books and learning materials into organized, split chunks with metadata, so that downstream workflows (NotebookLM, Notion sync, learning pipeline) can consume structured book data.

#### Acceptance Criteria

1. WHEN a PDF is placed in the workflow's input directory, THE Book_Preparation Workflow SHALL detect the book title from PDF metadata or filename
2. THE Book_Preparation Workflow SHALL create a folder named after the detected book title and store the original PDF inside it
3. THE Book_Preparation Workflow SHALL attempt chapter-based splitting using PDF bookmarks, outlines, or table of contents
4. IF chapter-based splitting is not possible (no bookmarks/outlines/TOC), THEN THE Book_Preparation Workflow SHALL fall back to splitting into 50-page chunks
5. THE Book_Preparation Workflow SHALL generate a Book_Manifest containing: title, original filename, split mode (chapter vs chunk), chunk list with page ranges, processing status, and downstream sync status
6. FOR ALL split PDFs, concatenating the chunks in order SHALL produce content equivalent to the original PDF's page content (round-trip property)
7. THE Book_Preparation Workflow SHALL record processing results in the Database for traceability

---

### Requirement 18: NotebookLM Artifact Generation Workflow

**User Story:** As a learner, I want to automate NotebookLM interactions using processed book materials, so that reports, audio overviews, infographics, and slide decks are generated and stored without manual browser work.

#### Acceptance Criteria

1. WHEN processed book materials are available, THE NotebookLM Workflow SHALL upload the full book and/or individual chunks to NotebookLM notebooks
2. THE NotebookLM Workflow SHALL trigger generation of: report, audio overview, infographic, and slide deck for each uploaded book
3. THE NotebookLM Workflow SHALL download and export generated outputs, storing them in the workflow's output directory
4. THE NotebookLM Workflow SHALL sync generated artifacts to Notion via the Notion_Publisher
5. THE NotebookLM Workflow SHALL isolate browser automation logic so that UI brittleness in NotebookLM does not affect other workflows
6. IF NotebookLM UI changes cause automation failures, THEN THE NotebookLM Workflow SHALL return a RETRYABLE_FAILURE status with details about which selector or interaction failed

---

### Requirement 19: Notion Sync Workflow

**User Story:** As a user, I want a shared Notion sync service that any workflow can use to publish outputs, artifacts, and metadata into structured Notion pages and databases, so that all my automation results are accessible in one place.

#### Acceptance Criteria

1. THE Notion_Sync Workflow SHALL create parent and child pages or database records per book, project, or workflow item as requested by the calling workflow
2. THE Notion_Sync Workflow SHALL upload files and artifacts as attachments to Notion pages
3. THE Notion_Sync Workflow SHALL maintain structured records including: source PDFs, chunks, generated assets, metadata, and processing status
4. THE Notion_Sync Workflow SHALL be flexible enough to serve all workflows (books, daily summaries, meetings, learning, job search, etc.) without workflow-specific hardcoding
5. THE Notion_Sync Workflow SHALL track sync state per item in the Database to support incremental updates and avoid re-uploading unchanged content
6. IF a Notion API call fails, THEN THE Notion_Sync Workflow SHALL record the failure in the Audit_Log and retry using the Retry_Handler

---

### Requirement 20: Daily Synthesis Workflow

**User Story:** As a developer, I want to consolidate each day's work into structured summaries by ingesting ChatGPT threads, Kiro IDE history, repo activity, and optional Jira context, so that I have a daily record of what I accomplished.

#### Acceptance Criteria

1. THE Daily_Synthesis Workflow SHALL ingest data from pluggable Source_Adapters: chatgpt_source_adapter, kiro_source_adapter, git_source_adapter, gitlab_source_adapter, github_source_adapter, jira_source_adapter
2. THE Daily_Synthesis Workflow SHALL normalize all ingested data into the common Activity_Model (conversation_entry, coding_activity, repo_event, mr_pr_event, jira_activity)
3. THE Daily_Synthesis Workflow SHALL generate: markdown daily summary, stand-up update, Jira-ready update, and knowledge capture summary
4. THE Daily_Synthesis Workflow SHALL publish the daily summary to a Notion daily journal database via the Notion_Publisher
5. THE Daily_Synthesis Workflow SHALL support reruns for the same date without creating duplicate entries in Notion or the Database
6. WHEN one or more Source_Adapters fail to connect, THE Daily_Synthesis Workflow SHALL degrade gracefully by generating a summary from the available sources and logging which sources were unavailable
7. THE Daily_Synthesis Workflow SHALL deduplicate activities, cluster by topic or project, and distinguish discussion from implementation from publication in the generated summary
8. THE Daily_Synthesis Workflow SHALL accept a target date parameter (default: today) to support generating summaries for past dates

---

### Requirement 21: Meeting-to-Action Workflow

**User Story:** As a professional, I want to turn meeting notes and transcripts into structured outputs (summaries, action items, Jira updates, Notion pages), so that meeting outcomes are captured and actionable without manual extraction.

#### Acceptance Criteria

1. THE Meeting_to_Action Workflow SHALL ingest: transcripts, notes, markdown files, and pasted summaries, plus optional metadata (title, date, attendees, type, project)
2. THE Meeting_to_Action Workflow SHALL extract: summary, decisions, action items with owners and deadlines, blockers, and follow-ups
3. THE Meeting_to_Action Workflow SHALL generate: meeting summary, task list, Jira-ready updates, Notion meeting page, and stand-up snippets
4. THE Meeting_to_Action Workflow SHALL support reruns after additional notes are appended to the same meeting, merging new content with existing extractions
5. THE Meeting_to_Action Workflow SHALL record extracted action items in the Database with owner, deadline, status, and meeting reference
6. FOR ALL meeting records, the extracted action item count SHALL be less than or equal to the total number of actionable statements in the input (metamorphic property: extraction does not fabricate items)

---

### Requirement 22: Learning Pipeline Workflow

**User Story:** As a learner, I want to turn processed books, notes, and NotebookLM outputs into an active study system with study units, reading plans, quizzes, and progress tracking, so that I can systematically work through learning material.

#### Acceptance Criteria

1. THE Learning_Pipeline Workflow SHALL ingest: processed books and chunks from the Book_Preparation Workflow, NotebookLM outputs, manual notes, and chapter metadata
2. THE Learning_Pipeline Workflow SHALL generate: study units, reading plan, chapter summaries, quiz questions, flashcard candidates, and review checkpoints
3. THE Learning_Pipeline Workflow SHALL sync study units and progress to a Notion study tracker via the Notion_Publisher
4. THE Learning_Pipeline Workflow SHALL track progress per Study_Unit with statuses: unread, in_progress, reviewed, mastered, skipped, revisit_later
5. WHEN a Study_Unit status transitions, THE Learning_Pipeline Workflow SHALL record the transition with timestamp and previous status in the Database
6. THE Learning_Pipeline Workflow SHALL enforce valid status transitions (e.g., a Study_Unit cannot transition from unread directly to mastered)

---

### Requirement 23: Job Search Operating System Workflow

**User Story:** As a job seeker, I want a comprehensive job search pipeline that tracks saved jobs, applications, recruiter contacts, interview stages, and outcomes, so that I can manage my entire job search from one system.

#### Acceptance Criteria

1. THE Job_Search_OS Workflow SHALL ingest: saved jobs, discovered jobs, application records, recruiter notes, company notes, interview stages, and resume variants
2. THE Job_Search_OS Workflow SHALL track jobs through Pipeline_Stages: saved, shortlisted, applied, recruiter_contact, interview_scheduled, interviewing, rejected, offer, declined, archived
3. THE Job_Search_OS Workflow SHALL deduplicate jobs by company + role + URL and link records to LinkedIn Workflow application results
4. THE Job_Search_OS Workflow SHALL maintain a follow-up queue with reminders for jobs requiring action
5. THE Job_Search_OS Workflow SHALL sync pipeline state to Notion via the Notion_Publisher
6. WHEN a job transitions between Pipeline_Stages, THE Job_Search_OS Workflow SHALL record the transition with timestamp and previous stage in the Database
7. THE Job_Search_OS Workflow SHALL enforce valid Pipeline_Stage transitions (e.g., a job cannot transition from saved directly to offer)

---

### Requirement 24: Weekly Review Workflow

**User Story:** As a professional, I want to summarize each week's work by aggregating daily summaries, repo activity, study progress, and tasks, so that I can reflect on accomplishments, identify blockers, and plan the next week.

#### Acceptance Criteria

1. THE Weekly_Review Workflow SHALL ingest: daily summaries from the Daily_Synthesis Workflow, repo activity, study progress from the Learning_Pipeline, completed and open tasks, and optional meeting notes
2. THE Weekly_Review Workflow SHALL group activities by theme or project
3. THE Weekly_Review Workflow SHALL generate: weekly summary, wins, blockers, unfinished carryover items, next-week priorities, and reflection notes
4. THE Weekly_Review Workflow SHALL publish a Notion weekly review page and optionally send an email digest via the Email_Service
5. THE Weekly_Review Workflow SHALL support rerunning before and after week close, updating the existing review rather than creating duplicates
6. THE Weekly_Review Workflow SHALL accept a target week parameter (default: current week) to support generating reviews for past weeks

---

### Requirement 25: Content Capture and Reuse Workflow

**User Story:** As a knowledge worker, I want to capture useful content (voice notes, markdown, ChatGPT outputs, study notes, architecture notes) into reusable, tagged assets, so that I can retrieve and repurpose knowledge later.

#### Acceptance Criteria

1. THE Content_Capture Workflow SHALL ingest: voice notes, markdown files, ChatGPT outputs, study notes, and architecture notes
2. THE Content_Capture Workflow SHALL classify each item by type (knowledge-base entry, post draft, mentoring note, prompt library item, study card, reusable technical explanation) and topic
3. THE Content_Capture Workflow SHALL generate structured knowledge-base entries from raw inputs
4. THE Content_Capture Workflow SHALL sync entries to Notion with tagging for future retrieval via the Notion_Publisher
5. THE Content_Capture Workflow SHALL deduplicate entries by content hash to prevent storing the same content twice
6. WHEN a duplicate is detected, THE Content_Capture Workflow SHALL log the duplicate and skip insertion without error

---

### Requirement 26: Interview Prep Pipeline Workflow

**User Story:** As a job seeker, I want automated role-specific interview preparation that generates prep briefs, topic areas, STAR stories, technical checklists, and mock prompts, so that I can prepare efficiently for each interview.

#### Acceptance Criteria

1. THE Interview_Prep Workflow SHALL ingest: job descriptions, recruiter notes, company notes, resume, prior interview feedback, and technical material
2. THE Interview_Prep Workflow SHALL generate: prep brief, likely topic areas, STAR story shortlist, technical study checklist, mock interview prompts, interview-day cheat sheet, and follow-up email templates
3. THE Interview_Prep Workflow SHALL sync prep materials to Notion and link them to the corresponding Job_Search_OS record via the Notion_Publisher
4. THE Interview_Prep Workflow SHALL connect to the Job_Search_OS Workflow through the Database, reading job and company context from existing pipeline records
5. THE Interview_Prep Workflow SHALL record generated prep artifacts in the Database with job reference, generation timestamp, and artifact type

---

### Requirement 27: Environment / Bootstrap Workflow

**User Story:** As a developer, I want to automate new project and environment setup (cloning repos, creating folder structures, generating starter files, installing dependencies), so that I can bootstrap consistently from a setup profile.

#### Acceptance Criteria

1. THE Bootstrap Workflow SHALL ingest: setup profile, project template, repo URLs, dependency lists, and environment targets
2. THE Bootstrap Workflow SHALL execute: clone repos, create folder structure, generate starter files, initialize logs/reports/data directories, create `.env.example`, and install or document dependencies
3. THE Bootstrap Workflow SHALL record what was set up in the Database and generate a bootstrap report via the Report_Engine
4. THE Bootstrap Workflow SHALL support multiple setup profiles selectable by name
5. IF a bootstrap step fails (e.g., repo clone fails), THEN THE Bootstrap Workflow SHALL continue with remaining steps and record the failure as PARTIAL_SUCCESS
6. THE Bootstrap Workflow SHALL not overwrite existing files or directories unless explicitly configured to do so

---

### Requirement 28: Notion Maintenance Workflow

**User Story:** As a Notion user, I want automated maintenance that detects and fixes stale, duplicate, incomplete, and structurally inconsistent entries in my Notion databases, so that my workspace stays clean without manual curation.

#### Acceptance Criteria

1. THE Notion_Maintenance Workflow SHALL inspect configured Notion pages and databases for stale, duplicate, incomplete, and structurally inconsistent entries
2. THE Notion_Maintenance Workflow SHALL apply: deduplication, status updates, archival, missing property repair, and template appending as configured
3. THE Notion_Maintenance Workflow SHALL generate maintenance summaries listing all detected issues and actions taken via the Report_Engine
4. THE Notion_Maintenance Workflow SHALL support dry-run mode where all issues are detected and reported but no changes are applied to Notion
5. THE Notion_Maintenance Workflow SHALL record all actions in the Audit_Log for traceability
6. WHEN dry-run mode is active, THE Notion_Maintenance Workflow SHALL produce the same issue detection report as live mode but with zero modifications applied to Notion (idempotence of detection)

---

### Requirement 29: Personal Command Center Workflow

**User Story:** As a professional, I want a daily command-center page that aggregates open tasks, calendar items, study status, job pipeline status, reminders, and unfinished work into a single prioritized view, so that I start each day with clarity.

#### Acceptance Criteria

1. THE Command_Center Workflow SHALL ingest: open tasks, calendar items, study pipeline status from the Learning_Pipeline, job pipeline status from the Job_Search_OS, reminders, and unfinished work from the Weekly_Review
2. THE Command_Center Workflow SHALL generate: today's priorities, deep work block suggestions, reminders, open issues, pending follow-ups, study focus, and recommended next actions
3. THE Command_Center Workflow SHALL publish the command-center page to Notion via the Notion_Publisher and optionally send an email digest via the Email_Service
4. THE Command_Center Workflow SHALL consume data from multiple other workflows through the Database without importing workflow code directly (loose coupling)
5. THE Command_Center Workflow SHALL support regeneration throughout the day, updating the existing Notion page rather than creating duplicates

---


### Requirement 30: Database Schema — Workflow Runs and Audit Logging

**User Story:** As a developer, I want all workflow runs and their outcomes recorded in the database with full audit trails, so that I can trace what ran, when, what succeeded or failed, and why.

#### Acceptance Criteria

1. THE Database SHALL store a workflow_run record for each execution containing: workflow name, start timestamp, end timestamp, status (Workflow_Status), input parameters hash, and error details if failed
2. THE Database SHALL store audit_log entries containing: workflow name, run ID, action type, target entity, timestamp, outcome, file paths generated, user prompts required, source inputs used, Notion pages touched, and pipeline stage (if applicable)
3. WHEN a workflow run completes, THE Database SHALL record the final status and all generated artifact paths in the workflow_run record
4. THE Database SHALL support querying audit_log entries by workflow name, date range, and status for debugging and reporting
5. FOR ALL workflow_run records written to the Database, reading back by run ID SHALL return all original fields (round-trip property)

---

### Requirement 31: Database Schema — LinkedIn and Job Search Models

**User Story:** As a developer, I want LinkedIn application data and job search pipeline records persisted in the database, so that the LinkedIn Workflow and Job_Search_OS share a consistent data layer.

#### Acceptance Criteria

1. THE Database SHALL store job records containing: company, role, job URL, source (LinkedIn, scraper, manual), remote/hybrid/on-site, discovery date, and current Pipeline_Stage
2. THE Database SHALL store application_attempt records containing: job reference, applicant reference, apply type, timestamp, status, failure reason, login required flag, account created flag, resume attached flag, notes, and screenshot path
3. THE Database SHALL store learned_field_answer records containing: applicant reference, field label pattern, answer value, confidence level, creation timestamp, and last used timestamp
4. THE Database SHALL store submission_ledger entries migrated from the existing JSON-based `SubmissionLedger` format
5. THE Database SHALL enforce referential integrity between job records, application attempts, and submission ledger entries

---

### Requirement 32: Database Schema — Book Processing and Learning Models

**User Story:** As a developer, I want book processing state, NotebookLM generation state, and learning progress persisted in the database, so that the book preparation, NotebookLM, and learning pipeline workflows share consistent data.

#### Acceptance Criteria

1. THE Database SHALL store processed_book records containing: title, original filename, split mode, processing status, and downstream sync status
2. THE Database SHALL store book_chunk records containing: book reference, chunk index, page range start, page range end, file path, and processing status
3. THE Database SHALL store notebook_generation records containing: book reference, artifact type (report, audio, infographic, slide deck), generation status, output file path, and Notion sync status
4. THE Database SHALL store study_unit records containing: source reference (book, chunk, or note), unit type, content summary, and current progress status (unread, in_progress, reviewed, mastered, skipped, revisit_later)
5. THE Database SHALL store study_progress records containing: study unit reference, status transition, timestamp, and previous status

---

### Requirement 33: Database Schema — Daily Synthesis and Meeting Models

**User Story:** As a developer, I want daily summary runs, normalized activity entries, and meeting records persisted in the database, so that the daily synthesis, meeting-to-action, and weekly review workflows share consistent data.

#### Acceptance Criteria

1. THE Database SHALL store daily_summary_run records containing: target date, run timestamp, status, source adapters used, source adapters failed, and generated artifact paths
2. THE Database SHALL store normalized_activity records containing: source adapter name, activity type (conversation_entry, coding_activity, repo_event, mr_pr_event, jira_activity), content, timestamp, topic, project, and deduplication hash
3. THE Database SHALL store meeting records containing: title, date, attendees, type, project, source file path, and processing status
4. THE Database SHALL store meeting_action_item records containing: meeting reference, description, owner, deadline, status, and follow-up notes
5. THE Database SHALL store weekly_review records containing: target week, run timestamp, status, and generated artifact paths

---

### Requirement 34: Database Schema — Content, Interview, Bootstrap, and Maintenance Models

**User Story:** As a developer, I want content capture artifacts, interview prep artifacts, bootstrap runs, Notion maintenance runs, and command-center outputs persisted in the database, so that all workflows have traceable records.

#### Acceptance Criteria

1. THE Database SHALL store content_capture records containing: source type, topic, classification, content hash, Notion page ID, and creation timestamp
2. THE Database SHALL store interview_prep records containing: job reference, artifact type, generation timestamp, file path, and Notion sync status
3. THE Database SHALL store bootstrap_run records containing: profile name, target environment, run timestamp, steps completed, steps failed, and generated report path
4. THE Database SHALL store notion_maintenance_run records containing: run timestamp, mode (dry-run or live), issues detected count, actions applied count, and summary report path
5. THE Database SHALL store command_center_output records containing: target date, generation timestamp, Notion page ID, and email delivery status

---

### Requirement 35: CLI — Platform Commands

**User Story:** As a user, I want a Typer-based CLI with commands for all platform operations and workflows, so that I can run any workflow, generate reports, and manage the platform from the command line.

#### Acceptance Criteria

1. THE CLI SHALL use Typer as the command framework with typed arguments and auto-generated help text
2. THE CLI SHALL provide the following top-level commands: `init`, `run`, `report`, `status`
3. THE CLI `init` command SHALL initialize the platform database, create directory structures, and validate configuration
4. THE CLI `run` command SHALL accept a workflow name and workflow-specific arguments to execute a single workflow
5. THE CLI SHALL provide workflow-specific subcommands: `linkedin`, `books`, `notebooklm`, `notion-sync`, `daily-summary`, `meeting`, `learning`, `job-search`, `weekly-review`, `content-capture`, `interview-prep`, `bootstrap`, `notion-maintenance`, `command-center`
6. THE CLI `daily-summary` subcommand SHALL accept an optional date argument (default: today)
7. THE CLI `weekly-review` subcommand SHALL accept an optional week argument (default: current week)
8. THE CLI `notion-maintenance` subcommand SHALL accept a `--dry-run` flag (default: enabled)
9. THE CLI SHALL provide a `run-all-pending` command that executes all workflows with pending work in dependency order
10. WHEN a new reusable CLI command is introduced, THE documentation SHALL be updated in `global-cli-commands.md` per the project operating policy

---

### Requirement 36: Resume and Restart Capability

**User Story:** As a user, I want workflow progress to be resumable rather than lost on interruption, so that partial completion is tracked and I can continue from where I left off.

#### Acceptance Criteria

1. THE Platform SHALL record workflow progress checkpoints in the Database at each significant step
2. WHEN a workflow is restarted after interruption, THE Workflow_Runner SHALL detect the last completed checkpoint and resume from the next step
3. THE Platform SHALL support partial completion tracking for all workflows, recording which steps completed and which remain
4. WHEN a workflow resumes, THE Workflow_Runner SHALL log the resume point and the number of steps remaining
5. IF a workflow's input data has changed since the last checkpoint, THEN THE Workflow_Runner SHALL warn the user and offer to restart from the beginning or continue from the checkpoint

---

### Requirement 37: Workflow Modularity and Contracts

**User Story:** As a developer, I want each workflow to be self-contained with clean contracts, so that adding a new workflow requires no changes to existing workflows or shared infrastructure.

#### Acceptance Criteria

1. THE Platform SHALL define a Workflow_Runner interface that all workflows implement, specifying: input configuration type, output result type, and run method signature
2. Each workflow SHALL have its own directory containing: models, selectors/helpers, runner, and tests
3. Workflows SHALL communicate with other workflows only through the Database, not through direct imports of other workflow code
4. THE Platform SHALL enforce that no workflow imports modules from another workflow's package
5. WHEN a new workflow is added, THE Platform SHALL require only: a new workflow directory, a Workflow_Runner implementation, database model registration, and a CLI subcommand

---

### Requirement 38: Producer/Consumer Workflow Relationships

**User Story:** As a developer, I want producer/consumer relationships between workflows mediated through the database, so that workflows remain loosely coupled while supporting data flow dependencies.

#### Acceptance Criteria

1. THE Daily_Synthesis Workflow SHALL produce daily summary records consumed by the Weekly_Review Workflow and Personal_Command_Center Workflow
2. THE Book_Preparation Workflow and NotebookLM Workflow SHALL produce processed book and artifact records consumed by the Learning_Pipeline Workflow
3. THE LinkedIn Workflow SHALL produce application records consumed by the Job_Search_OS Workflow
4. THE Job_Search_OS Workflow SHALL produce job and company context records consumed by the Interview_Prep Workflow
5. Multiple workflows SHALL produce records consumed by the Notion_Sync Workflow and Personal_Command_Center Workflow
6. THE Platform SHALL not require producer workflows to be aware of their consumers; consumers query the Database independently

---

### Requirement 39: Safety and Supervision Controls

**User Story:** As a user, I want safety controls that prevent irreversible actions without my confirmation, so that the platform operates as supervised automation rather than unsupervised execution.

#### Acceptance Criteria

1. THE Platform SHALL require user confirmation before any irreversible action (submitting a job application, publishing to Notion in live mode, sending an email, modifying external systems)
2. THE Platform SHALL support high/medium/low confidence autofill behavior: high-confidence fields are filled automatically, medium-confidence fields are filled with a visual indicator, low-confidence fields prompt the user
3. THE Platform SHALL provide safe stop points before each irreversible action where the user can review, approve, skip, or abort
4. THE Platform SHALL handle personal data (demographics, disability status, veteran status) with encryption at rest in the Database
5. THE Platform SHALL support controlled sync behavior for Notion and other external systems, defaulting to dry-run mode for maintenance workflows
6. THE Platform SHALL log all user confirmation decisions in the Audit_Log

---

### Requirement 40: Error Handling and Graceful Degradation

**User Story:** As a user, I want workflows to handle errors gracefully and continue operating when non-critical components fail, so that a single failure does not abort an entire workflow run.

#### Acceptance Criteria

1. THE Platform SHALL use the standard Workflow_Status enum (SUCCESS, FAILED, RETRYABLE_FAILURE, USER_INPUT_REQUIRED, SKIPPED, PARTIAL_SUCCESS) for all workflow step outcomes
2. WHEN a non-critical step fails, THE Workflow_Runner SHALL continue with remaining steps and record the overall run as PARTIAL_SUCCESS
3. THE Platform SHALL provide structured failure handling for: browser timeouts, selector changes, API failures, missing configuration, network errors, and file system errors
4. WHEN a Source_Adapter fails to connect, THE consuming workflow SHALL degrade gracefully by processing available sources and logging the unavailable source
5. THE Platform SHALL record all errors in the Audit_Log with: error type, error message, stack trace, workflow name, step name, and timestamp

---

### Requirement 41: Testing Requirements

**User Story:** As a developer, I want comprehensive test coverage for core utilities and workflow logic, so that regressions are caught before they reach production use.

#### Acceptance Criteria

1. THE Platform SHALL use pytest as the test framework with tests organized per workflow and for shared core utilities
2. THE Platform SHALL include unit tests for: PDF splitting logic, Book_Manifest generation, Config_Manager loading and layering, field normalization and matching, Report_Engine serialization, Source_Adapter normalization, date filtering and range logic, markdown generation, deduplication and grouping logic, Notion sync payload generation, meeting action item extraction, weekly review grouping, Study_Unit progress transitions, Pipeline_Stage transitions, bootstrap profile resolution, and Notion maintenance dry-run planning
3. THE Platform SHALL include round-trip property tests for: Config_Manager serialization, Report_Engine JSON export, Learned_Field_Memory persistence, Activity_Model serialization, Book_Manifest serialization, and Submission_Ledger persistence
4. THE Platform SHALL include metamorphic property tests for: deduplication (output size ≤ input size), filtering (output size ≤ input size), and action item extraction (extracted count ≤ input actionable statement count)
5. THE Platform SHALL include state transition tests for: Study_Unit progress (valid transitions only), Pipeline_Stage transitions (valid transitions only), and Workflow_Status transitions
6. THE Platform SHALL maintain the existing tests in `tests/test_linkedin_unit.py` and migrate them into the platform test structure

---

### Requirement 42: Auditability

**User Story:** As a user, I want a complete audit trail of all platform activity, so that I can answer: what ran, when, what succeeded or failed, why, what files were generated, what user prompts were required, what source inputs were used, what Notion pages were touched, and what pipeline stage items are in.

#### Acceptance Criteria

1. THE Audit_Log SHALL record every workflow run with: workflow name, run ID, start time, end time, status, and triggering command
2. THE Audit_Log SHALL record every significant action within a run with: action type, target entity, outcome, and timestamp
3. THE Audit_Log SHALL record all generated file paths, user prompt interactions, source inputs consumed, and Notion pages created or modified
4. THE Audit_Log SHALL be queryable by workflow name, date range, status, and action type
5. THE Audit_Log SHALL be exportable as JSON for offline analysis via the Report_Engine

---

### Requirement 43: Non-Functional Quality Requirements

**User Story:** As a developer, I want the platform codebase to be maintainable, readable, debuggable, and testable, so that the platform can evolve without accumulating technical debt.

#### Acceptance Criteria

1. THE Platform codebase SHALL use type hints on all function signatures and class attributes
2. THE Platform codebase SHALL use structured logging (not print statements) for all operational output
3. THE Platform codebase SHALL follow the single-responsibility principle: no module exceeds 500 lines without decomposition
4. THE Platform codebase SHALL avoid monolithic "God scripts" — each workflow runner SHALL delegate to focused helper functions
5. THE Platform codebase SHALL maintain reasonable error handling: specific exception types, descriptive error messages, and no bare `except:` clauses
6. THE Platform codebase SHALL be organized so that a new developer can understand a workflow by reading its runner, models, and tests without reading other workflows
