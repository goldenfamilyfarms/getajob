"""FastAPI application entry point."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.config import settings
from api.routers import dashboard, jobs, linkedin, learning, meetings, daily, weekly, interviews

logging.basicConfig(level=logging.INFO if not settings.debug else logging.DEBUG)
logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.app_name,
    description="Backend API for the GetAJob automation platform dashboard.",
    version="0.1.0",
)

# CORS — allow frontend origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
app.include_router(dashboard.router, prefix="/api/dashboard", tags=["Dashboard"])
app.include_router(jobs.router, prefix="/api/jobs", tags=["Jobs"])
app.include_router(linkedin.router, prefix="/api/linkedin", tags=["LinkedIn"])
app.include_router(learning.router, prefix="/api/learning", tags=["Learning"])
app.include_router(meetings.router, prefix="/api/meetings", tags=["Meetings"])
app.include_router(daily.router, prefix="/api/daily", tags=["Daily Summary"])
app.include_router(weekly.router, prefix="/api/weekly", tags=["Weekly Review"])
app.include_router(interviews.router, prefix="/api/interviews", tags=["Interview Prep"])


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "version": "0.1.0"}
