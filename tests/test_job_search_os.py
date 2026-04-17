"""Tests for the Job Search OS workflow.

Covers: deduplication, pipeline stage tracking, follow-up queue.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from automation_platform.workflows.linkedin.models import Job


class TestJobDeduplication:
    """Test job deduplication logic."""

    def test_same_composite_key_deduplicated(self, db_session):
        """Jobs with the same normalized company+role+domain are deduplicated."""
        from automation_platform.workflows.job_search_os.deduplicator import deduplicate_jobs

        # Same domain, same normalized company/role — different URL paths
        job1 = Job(company="Acme", role="SWE", job_url="https://example.com/job/1", source="linkedin")
        job2 = Job(company="Acme", role="SWE", job_url="https://example.com/job/2", source="manual")
        db_session.add_all([job1, job2])
        db_session.flush()

        unique = deduplicate_jobs(db_session, [job1, job2])
        # Same normalized (company, role, domain) → deduplicated to 1
        assert len(unique) == 1

    def test_different_urls_are_kept(self, db_session):
        """Jobs with different URLs and different companies are all kept."""
        from automation_platform.workflows.job_search_os.deduplicator import deduplicate_jobs

        job1 = Job(company="Acme", role="SWE", job_url="https://acme.com/job/1", source="linkedin")
        job2 = Job(company="Beta", role="SRE", job_url="https://beta.com/job/2", source="linkedin")
        db_session.add_all([job1, job2])
        db_session.flush()

        unique = deduplicate_jobs(db_session, [job1, job2])
        assert len(unique) == 2

    def test_empty_input_returns_empty(self, db_session):
        """No jobs in → no jobs out."""
        from automation_platform.workflows.job_search_os.deduplicator import deduplicate_jobs
        unique = deduplicate_jobs(db_session, [])
        assert unique == []


class TestPipelineStageTracking:
    """Test pipeline stage transitions."""

    def test_new_job_starts_at_saved(self, db_session):
        """Newly created jobs default to 'saved' stage."""
        job = Job(company="Test", role="Dev", job_url="https://test.com/1", source="linkedin")
        db_session.add(job)
        db_session.flush()
        assert job.pipeline_stage == "saved"

    def test_stage_can_be_updated(self, db_session):
        """Pipeline stage can be updated on a job."""
        job = Job(company="Test", role="Dev", job_url="https://test.com/2", source="linkedin")
        db_session.add(job)
        db_session.flush()

        job.pipeline_stage = "applied"
        db_session.flush()

        refreshed = db_session.query(Job).filter_by(id=job.id).one()
        assert refreshed.pipeline_stage == "applied"


class TestFollowUpQueue:
    """Test follow-up queue identification."""

    def test_applied_jobs_need_follow_up(self, db_session):
        """Jobs in 'applied' stage should appear in follow-up queue."""
        job = Job(company="Test", role="Dev", job_url="https://test.com/3", source="linkedin", pipeline_stage="applied")
        db_session.add(job)
        db_session.flush()

        follow_up_stages = {"applied", "recruiter_contact", "interview_scheduled", "interviewing"}
        follow_ups = db_session.query(Job).filter(Job.pipeline_stage.in_(follow_up_stages)).all()
        assert len(follow_ups) == 1
        assert follow_ups[0].company == "Test"

    def test_archived_jobs_not_in_follow_up(self, db_session):
        """Jobs in 'archived' stage should not appear in follow-up queue."""
        job = Job(company="Done", role="Dev", job_url="https://test.com/4", source="linkedin", pipeline_stage="archived")
        db_session.add(job)
        db_session.flush()

        follow_up_stages = {"applied", "recruiter_contact", "interview_scheduled", "interviewing"}
        follow_ups = db_session.query(Job).filter(Job.pipeline_stage.in_(follow_up_stages)).all()
        assert len(follow_ups) == 0


class TestJobSearchOSRunner:
    """Integration tests for the Job Search OS pipeline."""

    @pytest.mark.asyncio
    async def test_runner_processes_seeded_jobs(self, db_session, output_dir):
        """Runner ingests and processes pre-seeded jobs."""
        from automation_platform.workflows.job_search_os.runner import JobSearchOSWorkflowRunner
        from automation_platform.core.retry import WorkflowStatus

        # Seed some jobs
        for i in range(5):
            db_session.add(Job(
                company=f"Company{i}",
                role="SWE",
                job_url=f"https://example.com/job/{i}",
                source="linkedin",
                pipeline_stage="saved",
            ))
        db_session.commit()

        runner = JobSearchOSWorkflowRunner(session=db_session, output_dir=output_dir)
        result = await runner.run()

        assert result.status in (WorkflowStatus.SUCCESS, WorkflowStatus.PARTIAL_SUCCESS)
