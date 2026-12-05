# Both digests are multi-architecture indexes (amd64 and arm64).
FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv
FROM node:24-bookworm-slim@sha256:dc26ae92c9fb15cf6b1d63e20f0944b2efe0f115b20e00be48fb23fceb061c54 AS app
COPY --from=uv /uv /uvx /usr/local/bin/
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
ENV UV_PROJECT_ENVIRONMENT=/opt/argus-venv UV_LINK_MODE=copy \
    UV_PYTHON_INSTALL_DIR=/opt/python PYTHONUNBUFFERED=1
WORKDIR /workspace
# Dependency layers are independent of application code.
COPY pyproject.toml uv.lock .python-version ./
COPY apps/backend/pyproject.toml apps/backend/pyproject.toml
COPY packages/contracts/pyproject.toml packages/contracts/pyproject.toml
COPY packages/detection/pyproject.toml packages/detection/pyproject.toml
RUN uv sync --frozen --all-packages --no-install-workspace
COPY apps/dashboard/package*.json apps/dashboard/
COPY apps/dashboard/tools/openapi-types/package*.json apps/dashboard/tools/openapi-types/
RUN npm --prefix apps/dashboard ci && npm --prefix apps/dashboard run gen:api:install
COPY . .
RUN uv sync --frozen --all-packages
ENV GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=/workspace
ENTRYPOINT ["/bin/bash", "/workspace/docker/app-entrypoint.sh"]
CMD ["backend"]
