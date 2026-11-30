# The Hisaab web app (call demo, partner console, /internal ledger), behind Caddy on EC2.
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYDANTIC_AI_NO_BANNER=1
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY scripts ./scripts
RUN uv sync --frozen --no-dev && mkdir -p /data && useradd --create-home app && chown -R app /app /data
USER app
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "hisaab.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
