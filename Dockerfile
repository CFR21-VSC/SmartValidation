FROM python:3.13-slim

WORKDIR /app

# Server dependencies (psycopg2 for PostgreSQL when DATABASE_URL is set; openpyxl for the analysis engine's
# optional execution-Excel check; the anthropic SDK for the AI agents, which brings its own dependencies such as pydantic).
# The analysis engine runs inside the server: no FastAPI/uvicorn here.
COPY requirements.txt /tmp/main-req.txt
RUN pip install --no-cache-dir -r /tmp/main-req.txt

COPY SMART_Validation/ ./
# Analysis engine (pure-Python library imported by server.py from ./analytics-service/app/)
COPY analytics-service/app/ ./analytics-service/app/

# Persistent data directories (mounted as Railway Volume at /data)
RUN mkdir -p /data/photos /data/exports /data/source /data/snapshots /data/evidence

EXPOSE 8080

ENV PORT=8080
ENV ENV=production
ENV DATA_DIR=/data
ENV PYTHONUNBUFFERED=1

CMD ["python", "-u", "server.py"]
