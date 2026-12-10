FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv-dist

# Python runtime: keep in sync with .python-version; Renovate updates both.
FROM python:3.12-slim@sha256:090ba77e2958f6af52a5341f788b50b032dd4ca28377d2893dcf1ecbdfdfe203 AS builder

WORKDIR /tmp

COPY --from=uv-dist /uv /uvx /usr/local/bin/

COPY pyproject.toml uv.lock README.md ./
COPY src src/

RUN uv export --no-dev --no-emit-project --extra headless -o requirements.txt \
 && uv build

FROM python:3.12-slim@sha256:090ba77e2958f6af52a5341f788b50b032dd4ca28377d2893dcf1ecbdfdfe203

ARG UID=1000
ARG GID=1000
ARG APP_USER=appuser

LABEL org.opencontainers.image.source=https://github.com/hugobatista/kleys
LABEL security.scan="true"
LABEL maintainer="Hugo Batista <code@hugobatista.com>"

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_ROOT_USER_ACTION=ignore \
    XDG_DATA_HOME=/app/data

RUN addgroup --system --gid ${GID} ${APP_USER} \
 && adduser --system --uid ${UID} --gid ${GID} --home /app --shell /sbin/nologin ${APP_USER} \
 && mkdir -p /app/data && chown -R ${APP_USER}:${APP_USER} /app

WORKDIR /app

COPY --chown=${UID}:${GID} --from=builder /tmp/requirements.txt ./
RUN pip install --no-cache --require-hashes -r ./requirements.txt \
 && python -c "import jeepney, keyrings.alt, secretstorage"

COPY --chown=${UID}:${GID} --from=builder /tmp/dist/*.whl /tmp/
RUN pip install --no-cache /tmp/*.whl && rm /tmp/*.whl

# Fail the build if pip stops compiling bytecode: the app user cannot
# write to site-packages and PYTHONDONTWRITEBYTECODE is set at runtime.
RUN python - <<'PY'
import importlib.util
import os

missing = []
for name in ("kleys", "keyring", "typer"):
    spec = importlib.util.find_spec(name)
    if spec is None or spec.origin is None:
        raise SystemExit(f"cannot locate module: {name}")
    pyc = importlib.util.cache_from_source(spec.origin)
    if not os.path.exists(pyc):
        missing.append(pyc)
if missing:
    raise SystemExit(f"missing bytecode: {missing}")
PY

USER ${APP_USER}

HEALTHCHECK --interval=300s --timeout=10s --start-period=5s --retries=3 \
    CMD kleys --help || exit 1

ENTRYPOINT ["kleys"]
