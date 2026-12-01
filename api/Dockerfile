FROM python:3.12.16-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.11.26 \
    && uv sync --locked --no-dev \
    && groupadd --gid 10001 telemetry \
    && useradd --uid 10001 --gid 10001 --no-create-home telemetry \
    && install -d -o telemetry -g telemetry -m 0700 /data
COPY app ./app
COPY migrations ./migrations
USER telemetry
EXPOSE 8000 8001
CMD [".venv/bin/python", "-m", "app.server"]
