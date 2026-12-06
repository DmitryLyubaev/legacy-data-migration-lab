FROM python:3.13-slim-bookworm

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY migration_lab/ migration_lab/
COPY fixtures/ fixtures/
COPY tests/ tests/

ENTRYPOINT ["python", "-m", "migration_lab"]
