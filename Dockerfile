# The Hisaab voice agent, as LiveKit Cloud builds and runs it (`lk agent deploy`).
FROM python:3.13-slim AS base
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYDANTIC_AI_NO_BANNER=1
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev
RUN useradd --create-home agent && chown -R agent /app
USER agent
CMD ["uv", "run", "--no-sync", "hisaab-agent", "start"]
