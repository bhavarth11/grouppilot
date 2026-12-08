# One image for the API and the mock TBO server; docker-compose picks the command.
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
COPY services ./services
RUN uv sync --frozen --no-dev
COPY seeds ./seeds
COPY policy ./policy
EXPOSE 8000 8001
CMD ["uvicorn", "grouppilot.main:app", "--host", "0.0.0.0", "--port", "8000"]
