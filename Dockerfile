FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data


WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY templates ./templates
COPY static ./static
COPY strings ./strings
COPY scripts ./scripts
COPY config ./config

RUN useradd --create-home --uid 1000 fox \
    && mkdir -p /data \
    && chown -R fox:fox /data
USER fox

VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; from app.config import get_settings; urllib.request.urlopen(f'http://127.0.0.1:{get_settings().port}/healthz', timeout=4)" || exit 1

CMD ["python", "-m", "app"]
