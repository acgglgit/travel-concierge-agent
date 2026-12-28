# syntax=docker/dockerfile:1.7
FROM python:3.11-slim AS builder

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir --upgrade pip hatchling

COPY pyproject.toml README.md ./
COPY travel_concierge ./travel_concierge

RUN pip wheel --no-cache-dir --wheel-dir /wheels .

FROM python:3.11-slim AS runtime

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

RUN useradd --create-home --shell /usr/sbin/nologin appuser

COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels

COPY travel_concierge ./travel_concierge
COPY evals ./evals
COPY scripts ./scripts

RUN mkdir -p /app/data && chown -R appuser:appuser /app
USER appuser

EXPOSE 8080

# Serves the ADK API & optional web UI with Cloud Trace / OTLP telemetry enabled
CMD ["adk", "api_server", "--host", "0.0.0.0", "--port", "8080", "--trace_to_cloud", "."]
