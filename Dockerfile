# Pinned to the manifest resolved during the production image build.
ARG BASE_IMAGE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install postgresql-client for pg_dump/psql backup & restore support and create non-root user
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd -r gerege && useradd -r -g gerege -d /app gerege

# Phase 36: install from the locked set of exact versions, not the ranges.
#
# `requirements.txt` allows `fastapi>=0.115.0,<1.0.0`, so two builds of one commit could
# ship different code. `requirements.lock` pins all 47 packages in the transitive closure
# to the versions that pass the suite in CI, so a rebuild installs the same code.
#
# Phase 37: hash-verified. `--require-hashes` was removed in Phase 36 because the lock's
# hashes described cp311 wheels while this image is 3.12, so nothing was installable.
# The hashes are now resolved for this image's interpreter (cp312) across a
# manylinux_2_28 / 2_27 / 2014 / 2_17 platform matrix, which the header of
# requirements.lock documents. Verified before enabling: with
# `--require-hashes` and a cp312 target, pip matched all 47 packages, and the resolved
# wheel versions are identical to the pins.
#
# `--no-deps` stays: the lock already contains the full transitive closure, so pip should
# never resolve anything the lock does not mention.
COPY requirements.lock .
RUN pip install --no-cache-dir --no-deps --require-hashes -r requirements.lock

# requirements.txt is still copied for the dev/test path and for auditability; the
# production layer above does not read it.
COPY requirements.txt requirements-dev.txt ./

COPY . .

# Windows checkouts may supply CRLF. Keep shell entry points executable on Linux.
RUN sed -i 's/\r$//' scripts/*.sh && \
    mkdir -p /app/static/qrcodes /app/backups && \
    chown -R gerege:gerege /app

USER gerege

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/ready', timeout=4)" || exit 1

# E-02 Phase 3: `--no-proxy-headers` is load-bearing, not cosmetic.
#
# With uvicorn's default (`--proxy-headers` on, trusting 127.0.0.1/::1) any request whose
# TCP peer is inside the container network has `scope["client"]` overwritten from
# `X-Forwarded-For` — port forced to 0, right-most entry, no validation. The application
# then cannot tell the real peer from a forged one, and its trusted-proxy policy would be
# built on a value an attacker controls.
#
# Disabling it keeps `scope["client"]` as the actual socket peer. Forwarding is then
# handled in exactly one place, `core.rate_limit.resolve_client_ip()`, governed by
# TRUSTED_PROXIES (empty by default = trust nothing).
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--no-proxy-headers"]
