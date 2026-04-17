# Implementation Plan: Applicant Selection

## Overview

Add CLI-level applicant selection to `pw_autofill` so the operator can switch between Derrick and Andre via `--applicant <name>`. Implementation follows a bottom-up approach: registry module first, then CLI integration, then scraper/LinkedIn modifications, then Andre's config population, and finally wiring everything together with backward compatibility.

## Tasks

- [x] 1. Create the applicant registry module
  - [x] 1.1 Create `pw_autofill/registry.py` with `ApplicantProfile` dataclass and `APPLICANT_REGISTRY`
    - Define `ApplicantProfile` as a frozen dataclass with fields: `name`, `config_path`, `resume_pdf_path`, `profile_dir`, `exclude_companies` (frozenset)
    - Populate `APPLICANT_REGISTRY` dict with entries for "derrick" and "andre" per design
    - Derrick: `applicant_config.json`, `DGOLDEN-SSWE-.pdf`, `.playwright-profile-derrick/`, exclude `{"Grafana Labs"}`
    - Andre: `andre_applicant_config.json`, `Andre_Cormier_Resume_.pdf`, `.playwright-profile-andre/`, exclude empty
    - Implement `get_applicant(name)` with case-insensitive lookup and descriptive `KeyError` on miss
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 6.1, 6.2, 6.3_

  - [ ]* 1.2 Write property test: case-insensitive registry lookup (Property 1)
    - **Property 1: Case-insensitive registry lookup**
    - Use Hypothesis to generate case variations of registered names and verify `get_applicant()` returns the correct profile
    - **Validates: Requirements 1.1, 2.4**

  - [ ]* 1.3 Write property test: unknown applicant names produce descriptive errors (Property 2)
    - **Property 2: Unknown applicant names produce descriptive errors**
    - Use Hypothesis `text()` strategy to generate arbitrary strings not matching registered names, verify `KeyError` is raised with all valid names in the message
    - **Validates: Requirements 1.3**

- [x] 2. Populate Andre's applicant config JSON
  - [x] 2.1 Write `andre_applicant_config.json` with data from `andre_resume.md`
    - Source personal details from `andre_resume.md`: Andre Cormier, ajc0rmi3r@gmail.com, 404-432-5503, Cypress TX
    - Set `resume_path` to `./Andre_Cormier_Resume_.pdf`
    - Set `current_company` to "Comcast", `current_title` to "Director of Sales and Marketing Operations"
    - Set education fields: University of Houston, Business Management, Some College (No Degree)
    - Include `custom_answers` section with regex-keyed entries for common application questions
    - Use placeholder values for demographics, salary, and `gate_password` fields not in the resume
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_

- [x] 3. Add `--applicant` CLI argument and `resolve_applicant()` to main.py
  - [x] 3.1 Add `--applicant` argument to `parse_args()` in `pw_autofill/main.py`
    - Add `--applicant` with `default=None`, help text referencing registry names
    - _Requirements: 1.1, 1.2_

  - [x] 3.2 Implement `resolve_applicant(args)` function in `pw_autofill/main.py`
    - When `--applicant` is provided: look up registry, validate config file exists and is non-empty, return `(overrides_path, resume_pdf_path, profile_dir, exclude_companies)`
    - When `--applicant` is omitted: return legacy paths (`--overrides`, `--resume-pdf`, `.playwright-profile/`, empty exclusions)
    - Exit with non-zero status and descriptive error on unknown applicant, missing config, or empty config
    - _Requirements: 1.2, 1.3, 1.4, 3.1, 3.2, 3.3, 8.1, 8.2, 8.3_

  - [ ]* 3.3 Write property test: registry values take precedence over CLI args (Property 3)
    - **Property 3: Registry values take precedence over CLI args**
    - Use Hypothesis to generate arbitrary `--overrides` and `--resume-pdf` values, verify `resolve_applicant()` returns registry paths when `--applicant` is provided
    - **Validates: Requirements 1.4**

  - [x] 3.4 Update `main()` to use `resolve_applicant()` for config loading and pipeline dispatch
    - Replace hardcoded `Path(args.overrides)` / `Path(args.resume_pdf)` with resolved values
    - Pass `profile_dir` and `exclude_companies` to `run_linkedin()` and `scrape_all_sites()`
    - Print selected applicant name at startup
    - _Requirements: 3.1, 3.2, 8.1, 8.2, 8.3_

- [x] 4. Checkpoint — Ensure registry, config, and CLI wiring work
  - Ensure all tests pass, ask the user if questions arise.

- [x] 5. Add company exclusion filtering to scraper and LinkedIn pipeline
  - [x] 5.1 Modify `scrape_all_sites()` in `pw_autofill/scraper.py` to accept and apply `exclude_companies`
    - Add `exclude_companies: frozenset[str] = frozenset()` parameter
    - Skip sites whose name matches any entry in `exclude_companies` (case-insensitive)
    - Print skip message for excluded sites
    - _Requirements: 6.4_

  - [x] 5.2 Modify `run_linkedin()` in `pw_autofill/main.py` to accept `profile_dir` and `exclude_companies`
    - Use `profile_dir` for `launch_persistent_context()` instead of hardcoded `.playwright-profile`
    - Create profile directory if it doesn't exist
    - Display applicant name in login prompt
    - Pass `exclude_companies` to the LinkedIn pipeline for per-job company filtering
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 5.1, 5.2, 5.3_

  - [x] 5.3 Add company exclusion filtering to LinkedIn job processing
    - Implement `_is_excluded_company(company, exclusions)` helper (case-insensitive match)
    - Filter out jobs from excluded companies before processing in the LinkedIn pipeline
    - _Requirements: 6.5_

  - [ ]* 5.4 Write property test: company exclusion filter is case-insensitive and correct (Property 4)
    - **Property 4: Company exclusion filter is case-insensitive and correct**
    - Use Hypothesis to generate arbitrary company names and exclusion sets, verify filter returns `True` iff case-insensitive match exists
    - **Validates: Requirements 6.4, 6.5**

- [x] 6. Integration wiring and backward compatibility verification
  - [x] 6.1 Wire all components together in `main()` end-to-end
    - Ensure `run_scrape_only`, `run_single_url`, `run_scrape_and_apply`, and `run_linkedin` all receive resolved applicant values
    - Verify no orphaned code paths — all branches use the resolved profile
    - _Requirements: 3.1, 3.2, 4.1, 6.4, 6.5_

  - [ ]* 6.2 Write unit tests for `resolve_applicant()` and registry integration
    - Test: `resolve_applicant` with `--applicant derrick` returns Derrick's registry paths
    - Test: `resolve_applicant` with `--applicant andre` returns Andre's registry paths
    - Test: `resolve_applicant` with `--applicant` omitted returns legacy paths
    - Test: `resolve_applicant` with `--applicant` omitted and custom `--overrides` uses that path
    - Test: missing config file triggers `sys.exit`
    - Test: empty config file triggers `sys.exit`
    - Test: Andre config loads with all required fields populated
    - _Requirements: 1.2, 1.3, 1.4, 3.3, 7.5, 8.1, 8.2, 8.3_

- [x] 7. Final checkpoint — Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Property tests use Hypothesis (Python PBT library) and validate the 4 correctness properties from the design
- Andre's config uses `andre_resume.md` as the source of truth; demographic/sensitive fields use operator-provided placeholders
- Backward compatibility is preserved: omitting `--applicant` uses legacy `.playwright-profile/` and `applicant_config.json`
