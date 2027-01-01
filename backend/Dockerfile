FROM python:3.15-slim

WORKDIR /app

# Git knowledge sources
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

COPY backend/requirements.txt .
# Compiled here, or every start of a container compiles all libraries again.
RUN uv pip install --system --no-cache --compile-bytecode -r requirements.txt

COPY backend/ .
RUN python -m compileall -q app alembic scripts

EXPOSE 8000

CMD ["sh", "-c", "python scripts/migrate.py && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
