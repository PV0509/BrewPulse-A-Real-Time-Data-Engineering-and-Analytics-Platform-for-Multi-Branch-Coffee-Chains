# One image for every BrewPulse Python service (stream, anomaly, notifier, simulator, batch, liveboard,
# connector-init, metabase-init, app-init, reports); docker-compose.yml picks the command.

# --- Stage 1: build the React Live Ops Board -------------------------------
FROM node:22-alpine AS web
WORKDIR /web
COPY liveboard/web/package.json liveboard/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY liveboard/web ./
RUN npm run build   # writes to /static/dist and /static/mini

# --- Stage 2: Python runtime -----------------------------------------------
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 TZ=UTC
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY common ./common
COPY stream ./stream
COPY simulator ./simulator
COPY batch ./batch
COPY liveboard/*.py ./liveboard/
COPY liveboard/static/index.html ./liveboard/static/index.html
COPY --from=web /static/dist ./liveboard/static/dist
COPY --from=web /static/mini ./liveboard/static/mini
COPY metabase ./metabase
COPY cdc ./cdc
COPY access ./access
COPY telegram_bot ./telegram_bot
COPY reports ./reports

RUN useradd --create-home --uid 10001 brewpulse && mkdir -p /app/data/raw /app/reports_out \
    && chown -R brewpulse /app/data /app/reports_out
USER brewpulse
