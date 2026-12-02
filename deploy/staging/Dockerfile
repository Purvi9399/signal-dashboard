# Project Signal GCP staging image: the Live sandbox API (Cloud Run service) and the sandbox runner
# (Cloud Run Job, command `python -m cops.runner_job`). Built from the repository root.
FROM node:22-slim AS web
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY index.html vite.config.js ./
COPY public ./public
COPY src ./src
RUN npx vite build --outDir /web

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SIGNAL_API_HOST=0.0.0.0 SIGNAL_STATIC_DIR=/app/static \
    SIGNAL_SANDBOX_DIR=/tmp/signal-sandbox-runs \
    SIGNAL_SCENARIOS_DIR=/app/experiments/scenarios_handoff/scenarios
WORKDIR /app/collector
COPY collector/requirements-cops-runtime.txt collector/requirements-cloud.txt ./
RUN pip install --no-cache-dir -r requirements-cloud.txt
COPY collector /app/collector
COPY experiments/scenarios_handoff/scenarios /app/experiments/scenarios_handoff/scenarios
COPY docs/cops/metric_cop_mappings.json /app/docs/cops/metric_cop_mappings.json
COPY --from=web /web /app/static
ARG SIGNAL_COMMIT=unknown
ENV SIGNAL_COMMIT=${SIGNAL_COMMIT}
RUN useradd --uid 10001 --create-home signal && chown -R signal /app
USER signal
CMD ["python", "-m", "cops.live_api"]
