"""Applicant configuration parsed from resume.md and optional JSON overrides."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ApplicantConfig:
    """All data needed to fill job application forms."""

    first_name: str
    last_name: str
    email: str
    phone: str
    resume_path: str
    location: str = ""
    country: str = ""
    linkedin: str = ""
    github: str = ""
    current_company: str = ""
    current_title: str = ""
    gate_email: str = ""
    gate_password: str = ""

    # Optional overrides for dropdown/custom questions
    dropdown_answers: dict[str, str] = field(default_factory=dict)
    extra_answers: dict[str, str] = field(default_factory=dict)
    custom_answers: dict[str, str] = field(default_factory=dict)

    # Retry settings
    retry_max: int = 3
    retry_delay: float = 2.0
    timeout: int = 30000  # ms for Playwright


def parse_resume_md(path: Path) -> dict[str, str]:
    """Extract key fields from resume.md format.

    Handles PDF-to-text dumps where header fields are concatenated
    on a single line (e.g. "SENIOR SOFTWARE DEVELOPER737-357-4987email@...").
    """
    text = path.read_text(encoding="utf-8")
    data: dict[str, str] = {}

    # Name is the first non-empty line
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if lines:
        name_line = lines[0]
        parts = name_line.split()
        if len(parts) >= 2:
            data["first_name"] = parts[0].title()
            data["last_name"] = " ".join(parts[1:]).title()

    # Phone: 3-3-4 digit pattern
    phone_match = re.search(r"\d{3}[-.]?\d{3}[-.]?\d{4}", text)
    if phone_match:
        data["phone"] = phone_match.group()

    # Email: the resume concatenates fields without spaces.
    # Strategy: find @domain, then walk backward from @ to find the
    # actual email local-part start. Email local parts are lowercase
    # letters, digits, dots, plus, hyphens — but the preceding text
    # is a phone number (digits+hyphens). We split on the boundary
    # where digits/hyphens transition to alpha characters.
    at_match = re.search(r"@[\w-]+\.[a-zA-Z]{2,6}", text)
    if at_match:
        at_pos = at_match.start()
        # Walk backward from @ to find email local-part start
        prefix = text[:at_pos]
        # Find where the email username starts: last transition from
        # digit to alpha character (the phone number ends, email begins)
        local_start = at_pos
        for i in range(at_pos - 1, -1, -1):
            ch = prefix[i]
            if ch.isalpha() or ch in ".+-_":
                local_start = i
            elif ch.isdigit():
                # Check if next char (toward @) is alpha — that's the boundary
                if i + 1 < at_pos and prefix[i + 1].isalpha():
                    local_start = i + 1
                    break
                # Otherwise it might be part of the email (e.g. user123@)
                local_start = i
            else:
                break
        email_candidate = text[local_start:at_match.end()]
        # Validate it looks like an email
        if re.match(r"[a-zA-Z][\w.+-]*@[\w-]+\.[a-zA-Z]{2,6}$", email_candidate):
            data["email"] = email_candidate

    # Location: "NNN Street Name, City, ST" pattern
    loc_match = re.search(
        r"(\d+\s+[\w\s]+(?:Drive|Dr|Street|St|Ave|Avenue|Blvd|Road|Rd|Lane|Ln|Way|Court|Ct|Circle|Cir|Place|Pl)"
        r",\s*[\w\s]+,\s*[A-Z]{2})\b",
        text,
    )
    if loc_match:
        data["location"] = loc_match.group(1).strip()
    else:
        # Fallback: City, STATE
        loc_match = re.search(r"([\w\s]+,\s*[A-Z]{2})\b", text)
        if loc_match:
            data["location"] = loc_match.group(1).strip()

    # Current company/title: "Title | Company"
    title_match = re.search(
        r"((?:Senior\s+)?Software\s+Developer\s*(?:II|I|III|IV)?)\s*\|\s*([\w\s]+?)(?:June|Jan|Feb|Mar|Apr|May|Jul|Aug|Sep|Oct|Nov|Dec)",
        text,
    )
    if title_match:
        data["current_title"] = title_match.group(1).strip()
        data["current_company"] = title_match.group(2).strip()

    # LinkedIn
    linkedin_match = re.search(r"linkedin\.com/in/[\w-]+", text, re.IGNORECASE)
    if linkedin_match:
        data["linkedin"] = f"https://{linkedin_match.group()}"

    return data


def load_config(
    resume_path: Path,
    overrides_path: Path | None = None,
) -> ApplicantConfig:
    """Build config from resume.md, with optional JSON overrides.

    Priority: JSON overrides > resume.md parsed values.
    """
    parsed = parse_resume_md(resume_path)

    overrides: dict = {}
    if overrides_path and overrides_path.exists():
        overrides = json.loads(overrides_path.read_text(encoding="utf-8"))

    merged = {**parsed, **overrides}

    return ApplicantConfig(
        first_name=merged.get("first_name", ""),
        last_name=merged.get("last_name", ""),
        email=merged.get("email", ""),
        phone=merged.get("phone", ""),
        resume_path=str(resume_path.parent / "DGOLDEN-SSWE-.pdf")
            if not merged.get("resume_path")
            else merged["resume_path"],
        location=merged.get("location", ""),
        country=merged.get("country", ""),
        linkedin=merged.get("linkedin", ""),
        github=merged.get("github", ""),
        current_company=merged.get("current_company", ""),
        current_title=merged.get("current_title", ""),
        gate_email=merged.get("gate_email", ""),
        gate_password=merged.get("gate_password", ""),
        dropdown_answers=merged.get("dropdown_answers", {}),
        extra_answers=merged.get("extra_answers", {}),
        custom_answers=merged.get("custom_answers", {}),
    )
