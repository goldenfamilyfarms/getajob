"""Interview preparation artifact generator.

Generates prep briefs, topic areas, STAR story shortlists, technical
checklists, mock prompts, cheat sheets, and follow-up templates from
job descriptions, recruiter notes, company notes, resume, and prior
feedback.

Validates: Requirements 26.1, 26.2, 26.3, 26.4, 26.5
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from automation_platform.workflows.interview_prep.models import InterviewPrep

logger = logging.getLogger("autoplatform.interview_prep.generator")


# ---------------------------------------------------------------------------
# Artifact types
# ---------------------------------------------------------------------------

ARTIFACT_TYPES = [
    "prep_brief",
    "topic_areas",
    "star_stories",
    "technical_checklist",
    "mock_prompts",
    "cheat_sheet",
    "follow_up_templates",
]


@dataclass
class PrepInput:
    """Input data for interview prep generation."""

    job_id: int
    company: str = ""
    role: str = ""
    job_description: str = ""
    recruiter_notes: str = ""
    company_notes: str = ""
    resume_text: str = ""
    prior_feedback: str = ""


@dataclass
class PrepArtifact:
    """A generated interview prep artifact."""

    artifact_type: str
    content: str
    file_path: str | None = None


# ---------------------------------------------------------------------------
# Generator functions
# ---------------------------------------------------------------------------


def generate_prep_artifacts(
    session: Session,
    prep_input: PrepInput,
    output_dir: Path | None = None,
) -> list[InterviewPrep]:
    """Generate all interview prep artifacts for a job.

    Creates a prep brief, topic areas, STAR story shortlist, technical
    checklist, mock prompts, cheat sheet, and follow-up templates.

    Parameters
    ----------
    session:
        Active SQLAlchemy session.
    prep_input:
        Input data for generation.
    output_dir:
        Optional directory for writing artifacts to disk.

    Returns
    -------
    list[InterviewPrep]
        Created InterviewPrep records.
    """
    records: list[InterviewPrep] = []

    for artifact_type in ARTIFACT_TYPES:
        content = _generate_artifact_content(artifact_type, prep_input)
        file_path: str | None = None

        if output_dir:
            output_dir.mkdir(parents=True, exist_ok=True)
            filename = f"job_{prep_input.job_id}_{artifact_type}.md"
            path = output_dir / filename
            path.write_text(content, encoding="utf-8")
            file_path = str(path)
            logger.debug("Wrote artifact: %s", path)

        record = InterviewPrep(
            job_id=prep_input.job_id,
            artifact_type=artifact_type,
            file_path=file_path,
            notion_sync_status="pending",
        )
        session.add(record)
        records.append(record)

    session.flush()
    logger.info(
        "Generated %d prep artifacts for job_id=%d",
        len(records),
        prep_input.job_id,
    )
    return records


def _generate_artifact_content(
    artifact_type: str,
    prep_input: PrepInput,
) -> str:
    """Generate markdown content for a specific artifact type.

    This is a stub implementation that produces structured templates.
    Actual AI-powered generation will be integrated later.
    """
    header = f"# {artifact_type.replace('_', ' ').title()}\n"
    meta = (
        f"**Company:** {prep_input.company or 'N/A'}\n"
        f"**Role:** {prep_input.role or 'N/A'}\n"
        f"**Generated:** {datetime.now(timezone.utc).isoformat()}\n"
    )

    generators: dict[str, str] = {
        "prep_brief": (
            f"{header}\n{meta}\n"
            "## Overview\n\n"
            "_Prep brief summarizing key preparation areas for this role._\n\n"
            "## Key Focus Areas\n\n"
            "- Company background and culture\n"
            "- Role-specific technical requirements\n"
            "- Behavioral interview preparation\n"
            "- Questions to ask the interviewer\n"
        ),
        "topic_areas": (
            f"{header}\n{meta}\n"
            "## Likely Topic Areas\n\n"
            "- System design\n"
            "- Data structures and algorithms\n"
            "- Domain-specific knowledge\n"
            "- Leadership and collaboration\n"
            "- Problem-solving approach\n"
        ),
        "star_stories": (
            f"{header}\n{meta}\n"
            "## STAR Story Shortlist\n\n"
            "### Story 1: [Title]\n"
            "- **Situation:** \n"
            "- **Task:** \n"
            "- **Action:** \n"
            "- **Result:** \n\n"
            "### Story 2: [Title]\n"
            "- **Situation:** \n"
            "- **Task:** \n"
            "- **Action:** \n"
            "- **Result:** \n"
        ),
        "technical_checklist": (
            f"{header}\n{meta}\n"
            "## Technical Study Checklist\n\n"
            "- [ ] Review core language/framework concepts\n"
            "- [ ] Practice coding problems\n"
            "- [ ] Review system design patterns\n"
            "- [ ] Prepare architecture discussion points\n"
        ),
        "mock_prompts": (
            f"{header}\n{meta}\n"
            "## Mock Interview Prompts\n\n"
            "1. Tell me about a challenging project you led.\n"
            "2. How do you approach system design for scalability?\n"
            "3. Describe a time you resolved a conflict on your team.\n"
            "4. Walk me through your debugging process.\n"
        ),
        "cheat_sheet": (
            f"{header}\n{meta}\n"
            "## Interview Day Cheat Sheet\n\n"
            "### Before the Interview\n"
            "- Review company recent news\n"
            "- Review job description key requirements\n"
            "- Prepare questions for interviewer\n\n"
            "### Key Talking Points\n"
            "- _Add your key talking points here_\n\n"
            "### Questions to Ask\n"
            "- What does success look like in this role?\n"
            "- What are the team's current priorities?\n"
        ),
        "follow_up_templates": (
            f"{header}\n{meta}\n"
            "## Follow-Up Email Templates\n\n"
            "### Thank You (Same Day)\n\n"
            "Subject: Thank you for the interview — [Role] at [Company]\n\n"
            "Dear [Interviewer],\n\n"
            "Thank you for taking the time to discuss the [Role] position...\n\n"
            "### Follow-Up (1 Week)\n\n"
            "Subject: Following up — [Role] at [Company]\n\n"
            "Dear [Recruiter],\n\n"
            "I wanted to follow up on my interview for the [Role] position...\n"
        ),
    }

    return generators.get(artifact_type, f"{header}\n{meta}\n_Content pending._\n")
