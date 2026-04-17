"""Typer app root — single CLI entry point for the automation platform.

Registers all subcommand groups (platform, workflow-specific).
Entry point name: ``autoplatform``.

Validates: Requirements 35.1, 35.2
"""

import typer

from automation_platform.cli.books_commands import books_app
from automation_platform.cli.bootstrap_commands import bootstrap_app
from automation_platform.cli.command_center_commands import command_center_app
from automation_platform.cli.content_capture_commands import content_capture_app
from automation_platform.cli.daily_summary_commands import daily_summary_app
from automation_platform.cli.interview_prep_commands import interview_prep_app
from automation_platform.cli.job_search_commands import job_search_app
from automation_platform.cli.learning_commands import learning_app
from automation_platform.cli.linkedin_commands import linkedin_app
from automation_platform.cli.meeting_commands import meeting_app
from automation_platform.cli.notebooklm_commands import notebooklm_app
from automation_platform.cli.notion_maintenance_commands import notion_maintenance_app
from automation_platform.cli.notion_sync_commands import notion_sync_app
from automation_platform.cli.platform_commands import platform_app
from automation_platform.cli.weekly_review_commands import weekly_review_app

app = typer.Typer(
    name="autoplatform",
    help="Automation Platform — modular workflow automation CLI.",
    no_args_is_help=True,
)

# Register platform management subcommand group
app.add_typer(platform_app, name="platform", help="Platform management commands.")

# Register LinkedIn workflow subcommand group
app.add_typer(linkedin_app, name="linkedin", help="LinkedIn job application workflow.")

# Register Book Preparation workflow subcommand group
app.add_typer(books_app, name="books", help="Book preparation workflow.")

# Register NotebookLM workflow subcommand group
app.add_typer(notebooklm_app, name="notebooklm", help="NotebookLM artifact generation workflow.")

# Register Notion Sync workflow subcommand group
app.add_typer(notion_sync_app, name="notion-sync", help="Notion sync workflow.")

# Register Daily Summary workflow subcommand group
app.add_typer(daily_summary_app, name="daily-summary", help="Daily synthesis workflow.")

# Register Meeting-to-Action workflow subcommand group
app.add_typer(meeting_app, name="meeting", help="Meeting-to-Action workflow.")

# Register Weekly Review workflow subcommand group
app.add_typer(weekly_review_app, name="weekly-review", help="Weekly review workflow.")

# Register Learning Pipeline workflow subcommand group
app.add_typer(learning_app, name="learning", help="Learning pipeline workflow.")

# Register Job Search OS workflow subcommand group
app.add_typer(job_search_app, name="job-search", help="Job search OS workflow.")

# Register Interview Prep workflow subcommand group
app.add_typer(interview_prep_app, name="interview-prep", help="Interview prep workflow.")

# Register Content Capture workflow subcommand group
app.add_typer(content_capture_app, name="content-capture", help="Content capture workflow.")

# Register Command Center workflow subcommand group
app.add_typer(command_center_app, name="command-center", help="Command center workflow.")

# Register Notion Maintenance workflow subcommand group
app.add_typer(notion_maintenance_app, name="notion-maintenance", help="Notion maintenance workflow.")

# Register Bootstrap workflow subcommand group
app.add_typer(bootstrap_app, name="bootstrap", help="Bootstrap workflow.")
