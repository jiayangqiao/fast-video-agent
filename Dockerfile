FROM python:3.12-slim
WORKDIR /app
COPY --from=ghcr.io/astral-sh/uv:0.10.0 /uv /uvx /bin/
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev
ENV FVA_HOST=0.0.0.0 FVA_PORT=8015 FVA_RUNTIME_DIR=/data FVA_DATABASE_URL=sqlite+aiosqlite:////data/agent.sqlite3
RUN useradd --uid 10001 --create-home agent && mkdir -p /data && chown agent:agent /data
USER agent
VOLUME ["/data"]
EXPOSE 8015
CMD ["/app/.venv/bin/fast-video-agent"]
