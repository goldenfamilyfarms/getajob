# Requirements Document

## Introduction

The pw_autofill tool is currently hardcoded to a single applicant (Derrick). This feature introduces CLI-level applicant selection so the operator can choose which applicant profile — Derrick or Andre — drives the entire pipeline: config loading, resume attachment, LinkedIn credentials, browser profile isolation, and company-level job filtering. Andre's config file exists but is empty and must be populated.

## Glossary

- **CLI**: The argparse-based command-line interface defined in `pw_autofill/main.py`
- **Applicant_Selector**: The new `--applicant` CLI argument that accepts a registered applicant name
- **Applicant_Registry**: A mapping from applicant name to its config file path, resume PDF path, and browser profile directory
- **Config_Loader**: The `load_config()` function in `pw_autofill/config.py` that builds an `ApplicantConfig` from a resume and JSON overrides
- **Applicant_Config**: The `ApplicantConfig` dataclass produced by Config_Loader, containing all form-fill data
- **Scraper**: The `scrape_all_sites()` orchestrator in `pw_autofill/scraper.py` that iterates the SITES registry
- **LinkedIn_Pipeline**: The `run_linkedin()` function and downstream `run_linkedin_pipeline()` that handle LinkedIn login, job scraping, and application
- **Browser_Profile**: A persistent Playwright user-data directory (currently `.playwright-profile/`) that stores cookies and session state
- **Company_Exclusion_List**: A per-applicant list of company names whose jobs are skipped during scraping and application
- **Andre_Config**: The JSON overrides file `andre_applicant_config.json` for Andre Cormier

## Requirements

### Requirement 1: CLI Applicant Selection Argument

**User Story:** As an operator, I want to specify which applicant to run the pipeline for via a CLI flag, so that I can switch between Derrick and Andre without editing code or config paths.

#### Acceptance Criteria

1. THE CLI SHALL accept an `--applicant` argument whose value is one of the registered applicant names (case-insensitive)
2. WHEN `--applicant` is omitted, THE CLI SHALL default to "derrick"
3. WHEN an unrecognized applicant name is provided, THE CLI SHALL exit with a non-zero status code and print an error message listing valid applicant names
4. THE CLI SHALL ignore the `--overrides` and `--resume-pdf` flags when `--applicant` is provided, using the registry values instead

### Requirement 2: Applicant Registry

**User Story:** As a developer, I want a central registry that maps each applicant name to their config file, resume PDF, and browser profile directory, so that adding a new applicant requires only a registry entry.

#### Acceptance Criteria

1. THE Applicant_Registry SHALL map each applicant name to a config JSON path, a resume PDF path, and a browser profile directory path
2. THE Applicant_Registry SHALL contain an entry for "derrick" mapping to `applicant_config.json`, `DGOLDEN-SSWE-.pdf`, and `.playwright-profile-derrick/`
3. THE Applicant_Registry SHALL contain an entry for "andre" mapping to `andre_applicant_config.json`, `Andre_Cormier_Resume_.pdf`, and `.playwright-profile-andre/`
4. WHEN a new applicant is added to the Applicant_Registry, THE CLI SHALL accept the new name without code changes to argument parsing

### Requirement 3: Per-Applicant Config Loading

**User Story:** As an operator, I want the selected applicant's config file to be loaded automatically, so that form-fill data matches the chosen applicant.

#### Acceptance Criteria

1. WHEN an applicant is selected, THE Config_Loader SHALL load the JSON overrides file specified by the Applicant_Registry for that applicant
2. WHEN an applicant is selected, THE Config_Loader SHALL set `resume_path` to the resume PDF path specified by the Applicant_Registry for that applicant
3. IF the selected applicant's config file does not exist or is empty, THEN THE CLI SHALL exit with a non-zero status code and print an error message identifying the missing or empty config file

### Requirement 4: Per-Applicant Browser Profile Isolation

**User Story:** As an operator, I want each applicant to have a separate browser profile, so that LinkedIn sessions and cookies do not conflict between applicants.

#### Acceptance Criteria

1. WHEN the LinkedIn_Pipeline is started for an applicant, THE LinkedIn_Pipeline SHALL use the browser profile directory specified by the Applicant_Registry for that applicant
2. THE LinkedIn_Pipeline SHALL create the browser profile directory if it does not exist
3. WHILE running for applicant "derrick", THE LinkedIn_Pipeline SHALL use `.playwright-profile-derrick/` and not `.playwright-profile-andre/`
4. WHILE running for applicant "andre", THE LinkedIn_Pipeline SHALL use `.playwright-profile-andre/` and not `.playwright-profile-derrick/`

### Requirement 5: Per-Applicant LinkedIn Login

**User Story:** As an operator, I want each applicant's LinkedIn session to be independent, so that logging in as Andre does not affect Derrick's session and vice versa.

#### Acceptance Criteria

1. WHEN the LinkedIn_Pipeline detects a login page for the selected applicant, THE LinkedIn_Pipeline SHALL prompt the operator to log in with that applicant's LinkedIn account
2. THE LinkedIn_Pipeline SHALL display the selected applicant's name in the login prompt so the operator knows which account to use
3. WHEN the operator completes login, THE LinkedIn_Pipeline SHALL store session cookies in the selected applicant's Browser_Profile directory

### Requirement 6: Company Exclusion Filtering

**User Story:** As an operator, I want to exclude specific companies from the job scraping and application pipeline on a per-applicant basis, so that Derrick skips Grafana jobs while Andre applies to all companies.

#### Acceptance Criteria

1. THE Applicant_Registry SHALL support an optional Company_Exclusion_List per applicant
2. THE Applicant_Registry entry for "derrick" SHALL include "Grafana Labs" in the Company_Exclusion_List
3. THE Applicant_Registry entry for "andre" SHALL have an empty Company_Exclusion_List
4. WHEN scraping jobs, THE Scraper SHALL skip sites whose name matches any entry in the selected applicant's Company_Exclusion_List
5. WHEN processing LinkedIn jobs, THE LinkedIn_Pipeline SHALL skip jobs whose company name matches any entry in the selected applicant's Company_Exclusion_List (case-insensitive)

### Requirement 7: Andre Config Population

**User Story:** As an operator, I want Andre's config file (`andre_applicant_config.json`) to be populated from `andre_resume.md` with his personal details and custom answers, so that the autofill pipeline can fill applications on his behalf.

#### Acceptance Criteria

1. THE Andre_Config file SHALL be populated using data extracted from `andre_resume.md` as the source of truth for Andre's personal details (name, email, phone, location, current employer, education)
2. THE Andre_Config file SHALL contain all required Applicant_Config fields: `first_name`, `last_name`, `email`, `phone`, `resume_path`, `location`, `country`, `linkedin`, and `gate_email`/`gate_password`
3. THE Andre_Config file SHALL contain a `custom_answers` section with regex-keyed entries for common application questions (work authorization, experience, education, demographics)
4. THE Andre_Config `resume_path` field SHALL reference `Andre_Cormier_Resume_.pdf`
5. WHEN loaded by Config_Loader, THE Andre_Config SHALL produce a valid Applicant_Config with no empty required fields
6. Fields not present in `andre_resume.md` (demographics, salary, gate_password) SHALL use placeholder values that the operator must fill in before running the pipeline

### Requirement 8: Backward Compatibility

**User Story:** As an operator, I want the tool to work exactly as before when no `--applicant` flag is provided, so that existing workflows are not broken.

#### Acceptance Criteria

1. WHEN `--applicant` is not provided and `--overrides` is not provided, THE CLI SHALL default to loading `applicant_config.json` and `DGOLDEN-SSWE-.pdf` (Derrick's profile)
2. WHEN `--applicant` is not provided and `--overrides` is provided, THE CLI SHALL use the explicitly provided `--overrides` path (legacy behavior)
3. WHEN `--applicant` is not provided, THE LinkedIn_Pipeline SHALL use the existing `.playwright-profile/` directory for backward compatibility
