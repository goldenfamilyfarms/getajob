"""Bootstrap workflow runner.

Implements the WorkflowRunner protocol: load profile → execute steps →
handle failures → generate report → record.

Never overwrites existing files unless --force is set.

Validates: Requirements 27.1, 27.2, 27.3, 27.4, 27.5, 27.6
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.bootstrap.models import BootstrapRun
from automation_platform.workflows.bootstrap.setup_executor import (
    SetupProfile,
    execute_setup_steps,
    get_default_profiles,
)

logger = logging.getLogger("autoplatform.bootstrap")


class BootstrapWorkflowRunner:
    """Orchestrates the Bootstrap workflow.

    Pipeline steps:

    1. **Load** — Resolve setup profile by name.
    2. **Execute** — Run all setup steps with independent checkpointing.
    3. **Handle** — Continue on failure, record PARTIAL_SUCCESS.
    4. **Report** — Generate bootstrap report.
    5. **Record** — Persist BootstrapRun in DB.
    """

    workflow_name: str = "bootstrap"

    def __init__(
        self,
        *,
        session: Session,
        output_dir: Path | None = None,
    ) -> None:
        self._session = session
        self._output_dir = output_dir
        self._checkpoint_mgr = CheckpointManager(session)

    async def run(self, config: Any = None) -> StepResult:
        """Execute the bootstrap pipeline.

        Parameters
        ----------
        config:
            Dict with keys:
            - ``"profile"`` (str): Required. Profile name to use.
            - ``"force"`` (bool): Overwrite existing files. Default: False.
            - ``"base_dir"`` (str): Base directory for setup. Default: cwd.
        """
        config = config or {}
        profile_name = config.get("profile", "")
        force = config.get("force", False)
        base_dir_str = config.get("base_dir")

        if not profile_name:
            return StepResult(
                status=WorkflowStatus.FAILED,
                message="Profile name is required. Use --profile <name>.",
            )

        base_dir = Path(base_dir_str) if base_dir_str else Path.cwd()

        logger.info(
            "Starting bootstrap with profile '%s' (force=%s, base_dir=%s)",
            profile_name,
            force,
            base_dir,
        )

        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        try:
            # Step 1: Load profile
            profiles = get_default_profiles()
            profile = profiles.get(profile_name)

            if not profile:
                # Try loading from config (future: custom profiles)
                self._finalize_workflow_run(
                    workflow_run, WorkflowStatus.FAILED,
                    error=f"Unknown profile: {profile_name}",
                )
                available = ", ".join(sorted(profiles.keys()))
                return StepResult(
                    status=WorkflowStatus.FAILED,
                    message=(
                        f"Unknown profile: '{profile_name}'. "
                        f"Available profiles: {available}"
                    ),
                    data={"run_id": run_id},
                )

            # Step 2: Execute steps
            outcomes = execute_setup_steps(profile, base_dir, force=force)

            steps_completed = sum(1 for o in outcomes if o.success)
            steps_failed = sum(1 for o in outcomes if not o.success)

            # Step 3: Generate report
            report_path = self._write_report(profile, outcomes)

            # Step 4: Record bootstrap run
            bootstrap_run = BootstrapRun(
                profile_name=profile_name,
                target_env=profile.target_env,
                steps_completed=steps_completed,
                steps_failed=steps_failed,
                report_path=report_path,
            )
            self._session.add(bootstrap_run)
            self._session.commit()

            # Determine final status
            if steps_failed == 0:
                final_status = WorkflowStatus.SUCCESS
            elif steps_completed > 0:
                final_status = WorkflowStatus.PARTIAL_SUCCESS
            else:
                final_status = WorkflowStatus.FAILED

            self._finalize_workflow_run(workflow_run, final_status)

            return StepResult(
                status=final_status,
                message=(
                    f"Bootstrap '{profile_name}': "
                    f"{steps_completed} completed, {steps_failed} failed"
                ),
                data={
                    "run_id": run_id,
                    "bootstrap_run_id": bootstrap_run.id,
                    "profile": profile_name,
                    "steps_completed": steps_completed,
                    "steps_failed": steps_failed,
                    "report_path": report_path,
                    "outcomes": [
                        {"step": o.step_name, "success": o.success, "message": o.message}
                        for o in outcomes
                    ],
                },
            )

        except Exception as exc:
            logger.exception("Bootstrap failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Bootstrap failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume is equivalent to a rerun for bootstrap."""
        logger.info("Resuming bootstrap run_id=%s (rerun)", run_id)
        return await self.run()

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run."""
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Internal helpers ---------------------------------------------------

    def _write_report(
        self,
        profile: SetupProfile,
        outcomes: list[Any],
    ) -> str | None:
        """Write bootstrap report to disk."""
        if not self._output_dir:
            return None

        self._output_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"bootstrap_{profile.name}_{ts}.md"
        path = self._output_dir / filename

        completed = sum(1 for o in outcomes if o.success)
        failed = sum(1 for o in outcomes if not o.success)

        lines = [
            f"# Bootstrap Report — {profile.name}\n",
            f"Generated: {datetime.now(timezone.utc).isoformat()}\n",
            f"Environment: {profile.target_env}\n",
            f"Description: {profile.description}\n",
            f"\n## Summary\n",
            f"- Steps completed: {completed}",
            f"- Steps failed: {failed}",
            f"- Total steps: {len(outcomes)}",
            f"\n## Steps\n",
        ]

        for outcome in outcomes:
            icon = "✅" if outcome.success else ("⏭️" if outcome.skipped else "❌")
            lines.append(f"- {icon} **{outcome.step_name}**: {outcome.message}")

        path.write_text("\n".join(lines), encoding="utf-8")
        logger.debug("Wrote bootstrap report: %s", path)
        return str(path)

    # -- DB helpers ---------------------------------------------------------

    def _create_workflow_run(self) -> WorkflowRun:
        """Create and persist a new WorkflowRun record."""
        workflow_run = WorkflowRun(
            workflow_name=self.workflow_name,
            status="RUNNING",
        )
        self._session.add(workflow_run)
        self._session.commit()
        logger.info("Created WorkflowRun id=%s", workflow_run.id)
        return workflow_run

    def _finalize_workflow_run(
        self,
        workflow_run: WorkflowRun,
        status: WorkflowStatus,
        *,
        error: str | None = None,
    ) -> None:
        """Update the WorkflowRun record with final status and end time."""
        workflow_run.status = status.value
        workflow_run.end_time = datetime.now(timezone.utc)
        if error:
            workflow_run.error_details = error
        self._session.commit()
        logger.info(
            "Finalized WorkflowRun id=%s status=%s",
            workflow_run.id,
            status.value,
        )
