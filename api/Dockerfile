# syntax=docker/dockerfile:1
FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt && python -c "import starlette,sys; v=tuple(map(int,starlette.__version__.split('.')[:2])); sys.exit(0 if v>=(1,1) else 1)"
COPY app ./app

# test stage: tests live OUTSIDE this build context (repo-root tests/), supplied as a BuildKit named context:
#   docker build --target test --build-context tests=tests api      (see tests/scripts/test.sh)
# The runtime stage never sees them; the runtime build needs no extra context.
FROM base AS test
COPY --from=tests api/requirements-test.txt ./
RUN pip install -r requirements-test.txt
COPY --from=tests . ./tests
# tests/config/ and tests/scripts/ need repo files (caddy/, keycloak/, Dockerfiles) that are not in this image. tests/config
# runs via tests/scripts/static/pytest-guards.sh.
RUN python -m pytest -q -c tests/api/pytest.ini --ignore=tests/config --ignore=tests/scripts tests

FROM base AS runtime
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin api
USER 10001:10001
EXPOSE 8000
# read-only rootfs friendly: no bytecode writes, no tmp needed. Compose may still add a tmpfs /tmp.
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/healthz', timeout=2).status==200 else 1)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--no-access-log"]
