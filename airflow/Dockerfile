# Two Python environments in one image:
#   * Airflow and Cosmos: the image's own Python (requirements.txt)
#   * dbt, dlt and the loaders: /opt/pipeline-venv, from the repo's uv.lock
# Tasks start the second one as a separate process, so the two never share packages.

# --- Stage 1: the pipeline's venv. Rebuilt only when pyproject.toml or uv.lock changes. ---
FROM astrocrpublic.azurecr.io/runtime:3.3-14-python-3.12-base AS pipeline-venv
USER root
WORKDIR /build
COPY pyproject.toml uv.lock ./
# The base image points uv at Astronomer's package index, but uv.lock was made with PyPI.
# The cache mount keeps downloads between builds without adding them to the image.
RUN --mount=type=cache,target=/uv-cache \
    env -u UV_NO_CACHE \
        UV_CACHE_DIR=/uv-cache \
        UV_LINK_MODE=copy \
        UV_DEFAULT_INDEX=https://pypi.org/simple \
        UV_PROJECT_ENVIRONMENT=/opt/pipeline-venv \
    uv sync --locked --no-config --no-default-groups --group dbt --group ai \
        --python /usr/local/bin/python --compile-bytecode

# --- Stage 2: Airflow. This base image installs packages.txt and requirements.txt by itself. ---
FROM astrocrpublic.azurecr.io/runtime:3.3-14-python-3.12
COPY --from=pipeline-venv /opt/pipeline-venv /opt/pipeline-venv

# A copy of the dbt project, so DAGs also import without the mounts (astro dev parse, CI).
# When Airflow runs, docker-compose.override.yml mounts the live dbt/ folder over it.
COPY .build/dbt /opt/pipeline/dbt

# Containers run as your own user id, so they can read a private key that only you can read,
# and the files they write in landing/ belong to you. That id needs a name and a home folder.
# If `id -u` does not print 1000 on your machine, change HOST_UID here.
USER root
ARG HOST_UID=1000
RUN useradd --non-unique --uid ${HOST_UID} --gid 0 --create-home pipeline
USER astro
