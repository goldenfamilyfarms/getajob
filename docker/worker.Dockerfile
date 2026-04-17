# GetAJob Worker
# Runs workflow tasks (LinkedIn automation, daily synthesis, etc.)
FROM python:3.13-slim AS base

WORKDIR /app

# Install system dependencies for Playwright
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    wget \
    gnupg \
    && rm -rf /var/lib/apt/lists/*

# Copy dependency files
COPY pyproject.toml ./

# Install all Python dependencies including Playwright
RUN pip install --no-cache-dir -e ".[dev]" 2>/dev/null || \
    pip install --no-cache-dir \
    "fastapi>=0.111,<1" \
    "sqlalchemy>=2.0,<3" \
    "pydantic>=2.7,<3" \
    "pydantic-settings>=2.3,<3" \
    "playwright>=1.44,<2" \
    "alembic>=1.13,<2" \
    "httpx>=0.27,<1" \
    "redis>=5.0,<6"

# Install Playwright browsers
RUN playwright install chromium --with-deps

# Copy application code
COPY automation_platform/ automation_platform/
COPY autofill_pw/ autofill_pw/
COPY api/ api/
COPY alembic/ alembic/
COPY alembic.ini ./

# Copy applicant configs and resumes
COPY applicant_config.json ./
COPY andre_applicant_config.json ./
COPY DGOLDEN-SSWE-.pdf ./
COPY Andre_Cormier_Resume_.pdf ./

# Create data directories
RUN mkdir -p data logs reports

ENV PYTHONUNBUFFERED=1

# Worker runs as a long-lived process consuming tasks
CMD ["python", "-m", "automation_platform"]
