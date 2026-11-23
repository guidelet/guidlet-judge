FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/app/backend/.venv/bin:$PATH"

WORKDIR /app/backend

RUN pip install --no-cache-dir uv==0.9.5

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --python 3.12

COPY ktoxz ./ktoxz

RUN mkdir -p /data/harness && chmod 777 /data /data/harness

CMD ["uvicorn", "ktoxz.main:app", "--host", "127.0.0.1", "--port", "8084"]
