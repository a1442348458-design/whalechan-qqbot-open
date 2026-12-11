FROM ghcr.io/astral-sh/uv:0.11.19 AS uv

FROM python:3.12-slim AS base

ENV LANG=C.UTF-8 \
    TZ=Asia/Shanghai \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}"

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk tzdata \
    && rm -rf /var/lib/apt/lists/*

FROM base AS dependencies

ENV UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

COPY --from=uv /uv /usr/local/bin/uv
COPY backend/pyproject.toml backend/uv.lock ./
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && uv sync --locked --no-dev --extra sqlite --no-install-project

FROM base

COPY --from=dependencies /opt/venv /opt/venv
COPY --chown=1000:1000 backend/ ./
RUN groupadd --gid 1000 whalechan \
    && useradd --uid 1000 --gid whalechan --create-home --shell /usr/sbin/nologin whalechan \
    && mkdir -p /app/data /app/static/upload /app/logs \
    && chown whalechan:whalechan /app/data /app/static/upload /app/logs

USER whalechan
EXPOSE 8001
CMD ["python", "main.py", "run", "--env=prod"]
