FROM node:24-slim AS frontend-build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json frontend/
COPY middleware/client/package.json middleware/client/package-lock.json middleware/client/
RUN npm --prefix middleware/client ci --no-audit --no-fund
RUN npm --prefix frontend ci --no-audit --no-fund
COPY frontend frontend
COPY middleware/client/src middleware/client/src
COPY demo-build demo-build
ARG BUILD_DIR=demo-build/03-build
ENV CONSOLE_BUILD_DIR=${BUILD_DIR}
WORKDIR /app/frontend
RUN npm run typecheck:source && npx vite build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.8 /uv /bin/uv
WORKDIR /app
ENV PATH="/app/middleware/gateway/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy
COPY middleware/gateway middleware/gateway
COPY middleware/replay middleware/replay
RUN uv sync --project middleware/gateway --frozen --no-dev
COPY demo-build demo-build
COPY console.config.toml console.config.toml
COPY --from=frontend-build /app/frontend/dist /app/site
ARG BUILD_DIR=demo-build/03-build
ARG CANONICAL_ORIGIN=http://127.0.0.1:8080
ENV CONSOLE_BUILD_DIR=${BUILD_DIR}
# Retain the default configuration and enable only hosted static delivery.
RUN python -c 'import json, os; from pathlib import Path; p = Path("console.config.toml"); text = p.read_text(); old = "allowed_origin = \"http://127.0.0.1:5173\""; assert text.count(old) == 1; p.write_text(text.replace(old, "allowed_origin = " + json.dumps(os.environ["CANONICAL_ORIGIN"])).replace("[server]\n", "[server]\nstatic_root = \"/app/site\"\nstatic_entrypoint = \"demo.html\"\n"))'
RUN groupadd --system console && useradd --system --gid console --home-dir /app console
USER console
EXPOSE 8080
STOPSIGNAL SIGINT
CMD ["sh", "-c", "exec uvicorn companion_gateway.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8080} --workers 1 --ws websockets --no-access-log"]
