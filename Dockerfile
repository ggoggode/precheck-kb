FROM python:3.12.16-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY schemas ./schemas
COPY kb ./kb
# real /kb/laws/sync runs the ingest pipeline in-process: code + manifest + tags + exclude list (data/raw etc. are a volume)
COPY ingest ./ingest
COPY db ./db
COPY data/sources.yaml ./data/sources.yaml
COPY data/tags ./data/tags
COPY data/eval/exclude_ids.txt ./data/eval/exclude_ids.txt
EXPOSE 8000
CMD ["uvicorn", "kb.main:app", "--host", "0.0.0.0", "--port", "8000"]
