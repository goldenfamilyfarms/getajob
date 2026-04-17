"""Pydantic response models for the API."""

from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel


# --- Dashboard ---

class DashboardStats(BaseModel):
    jobs_applied: int = 0
    interviews_scheduled: int = 0
    offers: int = 0
    response_rate: float = 0.0
    consecutive_days_studied: int = 0
    learning_progress: float = 0.0
    milestones_hit: int = 0


class PipelineSummary(BaseModel):
    saved: int = 0
    shortlisted: int = 0
    applied: int = 0
    interviewing: int = 0
    offer: int = 0
    rejected: int = 0
    archived: int = 0


class ActivityItem(BaseModel):
    timestamp: datetime
    icon: str
    description: str
    source: str


class DashboardResponse(BaseModel):
    stats: DashboardStats
    pipeline: PipelineSummary
    recent_activity: list[ActivityItem] = []


# --- Jobs ---

class JobResponse(BaseModel):
    id: int
    company: str
    role: str
    job_url: str
    source: str
    pipeline_stage: str
    discovery_date: datetime

    model_config = {"from_attributes": True}


class JobListResponse(BaseModel):
    jobs: list[JobResponse]
    total: int


class JobStatsResponse(BaseModel):
    total: int
    by_stage: dict[str, int]
    by_source: dict[str, int]


# --- LinkedIn ---

class LinkedInTriggerRequest(BaseModel):
    search_url: str
    max_pages: int = 3
    mode: str = "mcp"  # "mcp" or "async"
    applicant: str = "derrick"
    dry_run: bool = True


class LinkedInTriggerResponse(BaseModel):
    run_id: str
    status: str
    message: str


class LinkedInRunStatus(BaseModel):
    run_id: str
    status: str  # "running", "completed", "failed"
    current_job: str | None = None
    jobs_processed: int = 0
    jobs_total: int = 0
    needs_manual_entry: bool = False
    manual_entry_field: str | None = None


class ManualEntryRequest(BaseModel):
    run_id: str
    field_name: str
    answer: str


# --- Learning ---

class LearningProgressResponse(BaseModel):
    total_units: int = 0
    completed_units: int = 0
    progress_percent: float = 0.0
    streak_days: int = 0
    study_calendar: dict[str, int] = {}  # date -> intensity


# --- Meetings ---

class ActionItemResponse(BaseModel):
    id: int
    description: str
    assignee: str | None = None
    due_date: datetime | None = None
    completed: bool = False


class MeetingResponse(BaseModel):
    id: int
    title: str
    date: datetime
    action_items: list[ActionItemResponse] = []

    model_config = {"from_attributes": True}


# --- Daily Summary ---

class DailySummaryResponse(BaseModel):
    date: str
    activities: list[ActivityItem] = []
    standup: dict[str, str] = {}  # yesterday, today, blockers
    total_activities: int = 0


# --- Weekly Review ---

class WeeklyReviewResponse(BaseModel):
    week: str
    highlights: list[str] = []
    total_activities: int = 0
    metrics: dict[str, float] = {}
