# GetAJob API Server
# FastAPI backend serving the automation platform dashboard
FROM python:3.13-slim AS base

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Copy dependency files first for layer caching
COPY pyproject.toml ./

# Install Python dependencies (production only, no dev/playwright)
RUN pip install --no-cache-dir \
    "fastapi>=0.111,<1" \
    "uvicorn[standard]>=0.30,<1" \
    "sqlalchemy>=2.0,<3" \
    "pydantic>=2.7,<3" \
    "pydantic-settings>=2.3,<3" \
    "alembic>=1.13,<2" \
    "httpx>=0.27,<1"

# Copy application code
COPY automation_platform/ automation_platform/
COPY autofill_pw/ autofill_pw/
COPY api/ api/
COPY alembic/ alembic/
COPY alembic.ini ./

# Create data directory for SQLite
RUN mkdir -p data

ENV PYTHONUNBUFFERED=1
ENV GETAJOB_HOST=0.0.0.0
ENV GETAJOB_PORT=8000

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import httpx; r = httpx.get('http://localhost:8000/api/health'); r.raise_for_status()"

CMD ["python", "-m", "uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
