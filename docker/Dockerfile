# Development image for the GaN LED web app.
#
# Stage 1 (uv-tool):   Python plus uv. `make lock` runs uv here, so the first
#                      Python lock needs no lock file.
# Stage 2 (node-tool): Node and npm. `make lock` runs npm here, so the first
#                      frontend lock needs no lock file.
# Stage 3 (frontend):  installs exactly the frontend libraries in
#                      package-lock.json.
# Stage 4 (app):       Python plus exactly the dependencies in uv.lock, and the
#                      frontend files from stage 3 under /opt/vendor.
#
# The image never copies src/: the repository is mounted at /work at run time.
# Frontend files live outside /work so the mount cannot hide them.

FROM python:3.14-slim AS uv-tool
COPY --from=ghcr.io/astral-sh/uv:0.8.15 /uv /uvx /usr/local/bin/
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_CACHE_DIR=/tmp/uv-cache
WORKDIR /work/docker

FROM node:24-slim AS node-tool
ENV npm_config_cache=/tmp/npm-cache \
    npm_config_update_notifier=false \
    npm_config_fund=false \
    npm_config_audit=false
WORKDIR /work/docker

FROM node-tool AS frontend
WORKDIR /opt/frontend
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts \
    && echo "Installed exactly the versions recorded in docker/package-lock.json." \
    || { echo "docker/package-lock.json does not match docker/package.json: run 'make lock' and commit both files."; exit 1; }

FROM uv-tool AS app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1
WORKDIR /opt/build
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-cache \
    && echo "Installed exactly the versions recorded in docker/uv.lock." \
    || { echo "docker/uv.lock does not match docker/pyproject.toml: run 'make lock' and commit both files."; exit 1; }
COPY --from=frontend \
    /opt/frontend/node_modules/plotly.js-basic-dist-min/plotly-basic.min.js \
    /opt/vendor/
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/work/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VENDOR_DIR=/opt/vendor
WORKDIR /work
EXPOSE 8000
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
