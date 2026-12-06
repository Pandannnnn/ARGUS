FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv
FROM node:24-bookworm-slim@sha256:dc26ae92c9fb15cf6b1d63e20f0944b2efe0f115b20e00be48fb23fceb061c54 AS node
FROM ros:jazzy-ros-base@sha256:8eed0a4669bbf43ee331878a4c39bd8ebddea8e3312a58b4fae8edb14526b617 AS toolchain
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ENV DEBIAN_FRONTEND=noninteractive ARGUS_DEPS=/opt/argus-deps \
    UV_PROJECT_ENVIRONMENT=/opt/argus-venv UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1
COPY --from=uv /uv /uvx /usr/local/bin/
COPY --from=node /usr/local/ /usr/local/
ARG ARGUS_BUILD_JOBS=2
COPY dependencies/simulation-candidate.json /opt/argus-pins.json
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates
COPY docker/fetch-upstreams.sh /opt/fetch-upstreams.sh
RUN bash /opt/fetch-upstreams.sh
COPY docker/build-simulation.sh /opt/build-simulation.sh
# All upstream downloads/builds precede ARGUS sources. Never copy a host dependency tree.
RUN bash /opt/build-simulation.sh "$ARGUS_BUILD_JOBS"
COPY docker/build-dds.sh /opt/build-dds.sh
RUN bash /opt/build-dds.sh "$ARGUS_BUILD_JOBS"
# Cache the pinned people at build time. Keep the cache outside /workspace and /data
# so source/data mounts cannot hide it and fresh containers need no Fuel download.
ENV GZ_FUEL_CACHE_PATH=/opt/argus-fuel
COPY simulation/scenes/assets.json /opt/argus-scene-assets.json
COPY docker/cache-scene-assets.py /opt/cache-scene-assets.py
RUN python3 /opt/cache-scene-assets.py --assets /opt/argus-scene-assets.json --cache-dir "$GZ_FUEL_CACHE_PATH"
# Preserve resolved transitive source revisions as well as the declared pins.
RUN find "$ARGUS_DEPS/Micro-XRCE-DDS-Agent/build" -type d -name .git -print0 | \
    while IFS= read -r -d '' metadata; do \
      printf '%s %s\n' "${metadata%/.git}" "$(git -C "${metadata%/.git}" rev-parse HEAD)"; \
    done > "$ARGUS_DEPS/dds-dependencies.txt"
WORKDIR /workspace
COPY pyproject.toml uv.lock .python-version ./
COPY apps/backend/pyproject.toml apps/backend/pyproject.toml
COPY packages/contracts/pyproject.toml packages/contracts/pyproject.toml
COPY packages/detection/pyproject.toml packages/detection/pyproject.toml
RUN uv sync --frozen --all-packages --no-install-workspace
COPY . .
RUN uv sync --frozen --all-packages
ENV ARGUS_ROS_INSTALL=/opt/argus-runtime/install
ENV GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=/workspace
ENTRYPOINT ["/bin/bash", "/workspace/docker/simulation-entrypoint.sh"]
CMD ["external"]
