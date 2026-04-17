"""Central applicant registry — maps applicant names to pipeline assets."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ApplicantProfile:
    """Immutable record mapping an applicant name to their pipeline assets."""

    name: str
    config_path: str
    resume_pdf_path: str
    profile_dir: str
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
