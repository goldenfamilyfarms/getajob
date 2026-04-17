"""Bootstrap setup step executor.

Executes setup steps: clone repos, create folder structure, generate
starter files, init directories, create .env.example, install/document
dependencies.

Never overwrites existing files unless --force is set.

Validates: Requirements 27.1, 27.2, 27.3, 27.4, 27.5, 27.6
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger("autoplatform.bootstrap.setup_executor")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class SetupStep:
    """A single setup step to execute."""

    name: str
    step_type: str  # "clone_repo", "create_dir", "create_file", "install_deps", "run_command"
    config: dict[str, str] = field(default_factory=dict)


@dataclass
class StepOutcome:
    """Result of executing a single setup step."""

    step_name: str
    success: bool
    message: str
    skipped: bool = False


@dataclass
class SetupProfile:
    """A named setup profile with ordered steps."""

    name: str
    target_env: str = "local"
    description: str = ""
    steps: list[SetupStep] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Built-in profiles
# ---------------------------------------------------------------------------


def get_default_profiles() -> dict[str, SetupProfile]:
    """Return built-in setup profiles.

    Users can extend this with custom profiles loaded from config files.
    """
    return {
        "python-project": SetupProfile(
            name="python-project",
            target_env="local",
            description="Standard Python project setup",
            steps=[
                SetupStep(
                    name="create_project_dirs",
                    step_type="create_dir",
                    config={"dirs": "src,tests,docs,config,data"},
                ),
                SetupStep(
                    name="create_env_example",
                    step_type="create_file",
                    config={
                        "path": ".env.example",
                        "content": "# Environment variables\nDATABASE_URL=sqlite:///data/app.db\nLOG_LEVEL=INFO\n",
                    },
                ),
                SetupStep(
                    name="create_gitignore",
                    step_type="create_file",
                    config={
                        "path": ".gitignore",
                        "content": "__pycache__/\n*.pyc\n.env\n*.db\n.venv/\ndist/\n",
                    },
                ),
                SetupStep(
                    name="document_deps",
                    step_type="create_file",
                    config={
                        "path": "requirements.txt",
                        "content": "# Add project dependencies here\n",
                    },
                ),
            ],
        ),
        "automation-platform": SetupProfile(
            name="automation-platform",
            target_env="local",
            description="Automation platform workspace setup",
            steps=[
                SetupStep(
                    name="create_data_dirs",
                    step_type="create_dir",
                    config={"dirs": "data,reports,logs,config"},
                ),
                SetupStep(
                    name="create_env_example",
                    step_type="create_file",
                    config={
                        "path": ".env.example",
                        "content": (
                            "# Automation Platform Environment Variables\n"
                            "NOTION_API_KEY=\n"
                            "SMTP_HOST=\n"
                            "SMTP_PORT=587\n"
                            "SMTP_USER=\n"
                            "SMTP_PASSWORD=\n"
                            "DATABASE_URL=sqlite:///data/platform.db\n"
                        ),
                    },
                ),
            ],
        ),
    }


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------


def execute_setup_steps(
    profile: SetupProfile,
    base_dir: Path,
    *,
    force: bool = False,
) -> list[StepOutcome]:
    """Execute all steps in a setup profile.

    Each step is independently checkpointed.  If a step fails, execution
    continues with remaining steps (PARTIAL_SUCCESS behavior).

    Parameters
    ----------
    profile:
        The setup profile to execute.
    base_dir:
        Base directory for the setup.
    force:
        If True, overwrite existing files/directories.

    Returns
    -------
    list[StepOutcome]
        Outcomes for each step.
    """
    outcomes: list[StepOutcome] = []

    for step in profile.steps:
        try:
            outcome = _execute_step(step, base_dir, force=force)
            outcomes.append(outcome)
            if outcome.success:
                logger.info("Step '%s' completed: %s", step.name, outcome.message)
            elif outcome.skipped:
                logger.info("Step '%s' skipped: %s", step.name, outcome.message)
            else:
                logger.warning("Step '%s' failed: %s", step.name, outcome.message)
        except Exception as exc:
            logger.error("Step '%s' raised exception: %s", step.name, exc)
            outcomes.append(
                StepOutcome(
                    step_name=step.name,
                    success=False,
                    message=f"Exception: {exc}",
                )
            )

    return outcomes


def _execute_step(
    step: SetupStep,
    base_dir: Path,
    *,
    force: bool = False,
) -> StepOutcome:
    """Execute a single setup step."""
    executors: dict[str, type] = {}  # noqa: F841 — reserved for future use

    if step.step_type == "create_dir":
        return _create_directories(step, base_dir, force=force)
    elif step.step_type == "create_file":
        return _create_file(step, base_dir, force=force)
    elif step.step_type == "clone_repo":
        return _clone_repo(step, base_dir, force=force)
    elif step.step_type == "run_command":
        return _run_command(step, base_dir)
    elif step.step_type == "install_deps":
        return _install_deps(step, base_dir)
    else:
        return StepOutcome(
            step_name=step.name,
            success=False,
            message=f"Unknown step type: {step.step_type}",
        )


def _create_directories(
    step: SetupStep, base_dir: Path, *, force: bool = False
) -> StepOutcome:
    """Create directories listed in step config."""
    dirs_str = step.config.get("dirs", "")
    dirs = [d.strip() for d in dirs_str.split(",") if d.strip()]
    created = []

    for d in dirs:
        path = base_dir / d
        if path.exists() and not force:
            logger.debug("Directory already exists: %s", path)
            continue
        path.mkdir(parents=True, exist_ok=True)
        created.append(d)

    return StepOutcome(
        step_name=step.name,
        success=True,
        message=f"Created {len(created)} directories: {', '.join(created) or 'all exist'}",
    )


def _create_file(
    step: SetupStep, base_dir: Path, *, force: bool = False
) -> StepOutcome:
    """Create a file with specified content."""
    rel_path = step.config.get("path", "")
    content = step.config.get("content", "")

    if not rel_path:
        return StepOutcome(
            step_name=step.name,
            success=False,
            message="No path specified in step config",
        )

    path = base_dir / rel_path
    if path.exists() and not force:
        return StepOutcome(
            step_name=step.name,
            success=True,
            skipped=True,
            message=f"File already exists (use --force to overwrite): {rel_path}",
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")

    return StepOutcome(
        step_name=step.name,
        success=True,
        message=f"Created file: {rel_path}",
    )


def _clone_repo(
    step: SetupStep, base_dir: Path, *, force: bool = False
) -> StepOutcome:
    """Clone a git repository."""
    url = step.config.get("url", "")
    target = step.config.get("target", "")

    if not url:
        return StepOutcome(
            step_name=step.name,
            success=False,
            message="No repo URL specified",
        )

    target_path = base_dir / target if target else base_dir
    if target_path.exists() and not force:
        return StepOutcome(
            step_name=step.name,
            success=True,
            skipped=True,
            message=f"Target directory already exists: {target_path}",
        )

    try:
        cmd = ["git", "clone", url]
        if target:
            cmd.append(str(target_path))
        subprocess.run(
            cmd,
            cwd=str(base_dir),
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
        return StepOutcome(
            step_name=step.name,
            success=True,
            message=f"Cloned {url}",
        )
    except subprocess.CalledProcessError as exc:
        return StepOutcome(
            step_name=step.name,
            success=False,
            message=f"Clone failed: {exc.stderr or exc}",
        )
    except FileNotFoundError:
        return StepOutcome(
            step_name=step.name,
            success=False,
            message="git not found — ensure git is installed",
        )


def _run_command(step: SetupStep, base_dir: Path) -> StepOutcome:
    """Run a shell command."""
    command = step.config.get("command", "")
    if not command:
        return StepOutcome(
            step_name=step.name,
            success=False,
            message="No command specified",
        )

    try:
        result = subprocess.run(
            command,
            shell=True,
            cwd=str(base_dir),
            check=True,
            capture_output=True,
            text=True,
            timeout=300,
        )
        return StepOutcome(
            step_name=step.name,
            success=True,
            message=f"Command completed: {command}",
        )
    except subprocess.CalledProcessError as exc:
        return StepOutcome(
            step_name=step.name,
            success=False,
            message=f"Command failed: {exc.stderr or exc}",
        )


def _install_deps(step: SetupStep, base_dir: Path) -> StepOutcome:
    """Install or document dependencies."""
    deps_file = step.config.get("file", "requirements.txt")
    path = base_dir / deps_file

    if not path.exists():
        return StepOutcome(
            step_name=step.name,
            success=False,
            message=f"Dependencies file not found: {deps_file}",
        )

    # Stub: actual installation will use pip/npm based on file type
    return StepOutcome(
        step_name=step.name,
        success=True,
        message=f"Dependencies documented in {deps_file} (install manually)",
    )
