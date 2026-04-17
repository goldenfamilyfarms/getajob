"""Notion Maintenance workflow runner.

Implements the WorkflowRunner protocol: inspect → plan → execute
(or log-only in dry-run) → report → audit.

Defaults to dry-run mode.

Validates: Requirements 28.3, 28.4, 28.5
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from automation_platform.core.models import AuditLog, WorkflowRun
from automation_platform.core.retry import StepResult, WorkflowStatus
from automation_platform.core.workflow_runner import CheckpointManager
from automation_platform.workflows.notion_maintenance.fixer import (
    execute_fixes,
    plan_fixes,
)
from automation_platform.workflows.notion_maintenance.inspector import (
    inspect_workspace,
)
from automation_platform.workflows.notion_maintenance.models import (
    NotionMaintenanceRun,
)

logger = logging.getLogger("autoplatform.notion_maintenance")


class NotionMaintenanceWorkflowRunner:
    """Orchestrates the Notion Maintenance workflow.

    Pipeline steps:

    1. **Inspect** — Scan Notion workspace for issues.
    2. **Plan** — Determine fix actions for detected issues.
    3. **Execute** — Apply fixes (live) or log only (dry-run).
    4. **Report** — Generate maintenance summary.
    5. **Audit** — Record all actions in AuditLog.
    """

    workflow_name: str = "notion_maintenance"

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
        """Execute the Notion maintenance pipeline.

        Parameters
        ----------
        config:
            Optional dict with keys:
            - ``"live"`` (bool): If True, execute fixes. Default: False (dry-run).
            - ``"notion_config"`` (dict): Notion API configuration.
        """
        config = config or {}
        live = config.get("live", False)
        mode = "live" if live else "dry_run"
        notion_config = config.get("notion_config")

        logger.info("Starting Notion maintenance in %s mode", mode)

        workflow_run = self._create_workflow_run()
        run_id = workflow_run.id

        try:
            # Step 1: Inspect
            inspection = inspect_workspace(notion_config)

            # Step 2: Plan
            actions = plan_fixes(inspection)

            # Step 3: Execute (or log-only)
            fix_report = execute_fixes(actions, live=live)

            # Step 4: Write report
            report_path = self._write_report(inspection, fix_report, mode)

            # Step 5: Record maintenance run
            maintenance_run = NotionMaintenanceRun(
                mode=mode,
                issues_detected=inspection.total_issues,
                actions_applied=fix_report.executed_count,
                summary_report_path=report_path,
            )
            self._session.add(maintenance_run)

            # Step 6: Audit — record actions
            for action in fix_report.actions:
                audit = AuditLog(
                    workflow_name=self.workflow_name,
                    run_id=run_id,
                    action_type=f"maintenance_{action.action_type}",
                    target_entity=action.issue.page_id,
                    outcome="SUCCESS" if action.success else ("PLANNED" if not action.executed else "FAILED"),
                )
                self._session.add(audit)

            self._session.commit()
            self._finalize_workflow_run(workflow_run, WorkflowStatus.SUCCESS)

            return StepResult(
                status=WorkflowStatus.SUCCESS,
                message=(
                    f"Notion maintenance ({mode}): "
                    f"{inspection.total_issues} issues detected, "
                    f"{fix_report.executed_count} actions applied"
                ),
                data={
                    "run_id": run_id,
                    "maintenance_run_id": maintenance_run.id,
                    "mode": mode,
                    "issues_detected": inspection.total_issues,
                    "actions_planned": fix_report.total_actions,
                    "actions_executed": fix_report.executed_count,
                    "actions_succeeded": fix_report.success_count,
                    "report_path": report_path,
                },
            )

        except Exception as exc:
            logger.exception("Notion maintenance failed: %s", exc)
            self._finalize_workflow_run(
                workflow_run, WorkflowStatus.FAILED, error=str(exc)
            )
            return StepResult(
                status=WorkflowStatus.FAILED,
                message=f"Notion maintenance failed: {exc}",
                data={"run_id": run_id},
            )

    async def resume(self, run_id: str) -> StepResult:
        """Resume is equivalent to a rerun for Notion maintenance."""
        logger.info("Resuming Notion maintenance run_id=%s (rerun)", run_id)
        return await self.run()

    def get_checkpoints(self, run_id: str) -> list[str]:
        """Return completed step names for a workflow run."""
        return self._checkpoint_mgr.get_completed_steps(int(run_id))

    # -- Internal helpers ---------------------------------------------------

    def _write_report(
        self,
        inspection: Any,
        fix_report: Any,
        mode: str,
    ) -> str | None:
        """Write maintenance summary report to disk."""
        if not self._output_dir:
            return None

        self._output_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"notion_maintenance_{mode}_{ts}.md"
        path = self._output_dir / filename

        lines = [
            f"# Notion Maintenance Report ({mode})\n",
            f"Generated: {datetime.now(timezone.utc).isoformat()}\n",
            f"\n## Summary\n",
            f"- Pages scanned: {inspection.pages_scanned}",
            f"- Databases scanned: {inspection.databases_scanned}",
            f"- Issues detected: {inspection.total_issues}",
            f"- Actions planned: {fix_report.total_actions}",
            f"- Actions executed: {fix_report.executed_count}",
            f"- Actions succeeded: {fix_report.success_count}",
        ]

        if inspection.issues:
            lines.append("\n## Issues\n")
            for issue in inspection.issues:
                lines.append(
                    f"- [{issue.issue_type.value}] {issue.title or issue.page_id}: "
                    f"{issue.description}"
                )

        if fix_report.actions:
            lines.append("\n## Actions\n")
            for action in fix_report.actions:
                status = "✅" if action.success else ("⏸️" if not action.executed else "❌")
                lines.append(f"- {status} {action.action_type}: {action.description}")

        path.write_text("\n".join(lines), encoding="utf-8")
        logger.debug("Wrote maintenance report: %s", path)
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
