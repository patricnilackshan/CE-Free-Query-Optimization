# DB Internals Project — Reproducibility Image
#
# This image bundles PostgreSQL 16, Python 3.11, and pinned scientific
# dependencies. It does NOT pre-load IMDB / TPC-DS data (datasets are >5GB
# and licensed; see README.md for download links).
#
# Build:
#   docker build -t db-internals .
#
# Run interactively (loads data, runs analysis):
#   docker run -it --rm \
#     -v /path/to/imdb-csv:/data/imdb \
#     -v /path/to/tpcds-data:/data/tpcds \
#     -v $(pwd)/results:/work/results \
#     db-internals bash

FROM postgres:16

# ── System packages ─────────────────────────────────────────────────
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3.11 python3.11-venv python3-pip \
        wget curl ca-certificates git make build-essential \
    && rm -rf /var/lib/apt/lists/*

# ── PostgreSQL config (matches reported experiments) ────────────────
# These match the g4dn.4xlarge configuration in EC2_SETUP.md.
# Tune shared_buffers and work_mem to your container memory limits.
ENV POSTGRES_PASSWORD=postgres \
    POSTGRES_USER=postgres
RUN echo "shared_buffers = 8GB"            >> /etc/postgresql/postgresql.conf && \
    echo "work_mem = 2GB"                  >> /etc/postgresql/postgresql.conf && \
    echo "effective_cache_size = 24GB"     >> /etc/postgresql/postgresql.conf && \
    echo "from_collapse_limit = 1"         >> /etc/postgresql/postgresql.conf && \
    echo "join_collapse_limit = 1"         >> /etc/postgresql/postgresql.conf && \
    echo "track_io_timing = on"            >> /etc/postgresql/postgresql.conf

# ── Project code ────────────────────────────────────────────────────
WORKDIR /work
ENV DBPROJ_ROOT=/work
COPY requirements.txt /work/requirements.txt
RUN python3.11 -m pip install --no-cache-dir -r /work/requirements.txt
COPY . /work/

# ── Default command: open shell with venv pre-activated ─────────────
CMD ["bash"]
