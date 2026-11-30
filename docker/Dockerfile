# Development image for the GaN LED stack visualizer.
#
# Stage 1 (uv-tool): Python plus uv. `make lock` runs here, so the first lock
#                    needs no lock file.
# Stage 2 (app):     the same, plus exactly the dependencies in uv.lock.
#
# The image never copies src/: the repository is mounted at /work at run time.
# There are no Node stages because the page uses no frontend libraries
# (see ARCHITECTURE.md).

FROM python:3.14-slim AS uv-tool
COPY --from=ghcr.io/astral-sh/uv:0.8.15 /uv /uvx /usr/local/bin/
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_CACHE_DIR=/tmp/uv-cache
WORKDIR /work/docker

FROM uv-tool AS app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1
WORKDIR /opt/build
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-cache \
    && echo "Installed exactly the versions recorded in docker/uv.lock." \
    || { echo "docker/uv.lock does not match docker/pyproject.toml: run 'make lock' and commit both files."; exit 1; }
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/work/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /work
EXPOSE 8000
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
