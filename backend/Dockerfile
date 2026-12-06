FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.10.11 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --locked
COPY . .
USER 10001
EXPOSE 8000
CMD ["uvicorn", "opspilot.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
