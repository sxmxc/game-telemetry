FROM python:3.12.16-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.11.26 \
    && uv sync --locked --no-dev
USER 10001:10001
EXPOSE 8000
CMD [".venv/bin/python", "-m", "mcp_clickhouse.main"]
