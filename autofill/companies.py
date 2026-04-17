"""Company profiles for supported Greenhouse ATS targets.

Defines CompanyProfile dataclass, COMPANY_PROFILES registry,
get_company_profile lookup, and prompt_company interactive selection.
"""

from dataclasses import dataclass


@dataclass
class CompanyProfile:
    """Configuration for a supported company's Greenhouse form."""

    name: str                       # "datadog" or "grafana"
    display_name: str               # "Datadog" or "Grafana Labs"
    base_url: str                   # URL template with {job_id} placeholder
    uses_iframe: bool               # True for Datadog, False for Grafana
    iframe_id: str | None           # "grnhse_iframe" for Datadog, None for Grafana
    dropdown_type: str              # "react_select" for both companies
    phone_country_selector: bool    # True for Grafana (intl-tel-input), False for Datadog
    phone_country_code: str         # "us" for United States


COMPANY_PROFILES: dict[str, CompanyProfile] = {
    "datadog": CompanyProfile(
        name="datadog",
        display_name="Datadog",
        base_url="https://careers.datadoghq.com/detail/{job_id}/",
        uses_iframe=True,
        iframe_id="grnhse_iframe",
        dropdown_type="react_select",
        phone_country_selector=False,
        phone_country_code="us",
    ),
    "grafana": CompanyProfile(
        name="grafana",
        display_name="Grafana Labs",
        base_url="https://job-boards.greenhouse.io/grafanalabs/jobs/{job_id}",
        uses_iframe=False,
        iframe_id=None,
        dropdown_type="react_select",
        phone_country_selector=True,
        phone_country_code="us",
    ),
}


def get_company_profile(name: str) -> CompanyProfile:
    """Return profile by name. Raises ValueError if unknown."""
    key = name.lower().strip()
    if key not in COMPANY_PROFILES:
        available = ", ".join(sorted(COMPANY_PROFILES))
        raise ValueError(
            f"Unknown company '{name}'. Available: {available}"
        )
    return COMPANY_PROFILES[key]


def prompt_company() -> CompanyProfile:
    """Interactive prompt: 'Select company (1=Datadog, 2=Grafana): '"""
    options = list(COMPANY_PROFILES.values())
    while True:
        choice = input("Select company (1=Datadog, 2=Grafana): ").strip()
        if choice == "1":
            return options[0]  # Datadog
        if choice == "2":
            return options[1]  # Grafana
        print(f"Invalid selection '{choice}'. Enter 1 or 2.")
