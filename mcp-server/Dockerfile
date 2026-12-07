FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TIMETABLE_STORAGE_DIR=/data \
    MCP_INBOX_DIR=/inbox \
    OLLAMA_BASE_URL=http://host.docker.internal:11434

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY migrations ./migrations

EXPOSE 8000
EXPOSE 8001
CMD ["uvicorn", "app.mcp_api_main:app", "--host", "0.0.0.0", "--port", "8000"]
