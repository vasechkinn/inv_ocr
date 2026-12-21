FROM python:3.12-slim-bookworm AS builder
ARG DEVICE=cpu
ARG INSTALL_OCR=false

WORKDIR /build
COPY pyproject.toml README.md ./
COPY app/ app/
COPY web_app/ web_app/
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" PIP_NO_CACHE_DIR=1
RUN case "$INSTALL_OCR:$DEVICE" in \
      false:cpu|false:gpu) pip install '.[mysql,postgresql]' ;; \
      true:cpu) pip install '.[mysql,postgresql,ocr]' ;; \
      true:gpu) pip install '.[mysql,postgresql]' 'paddleocr>=3.3,<4' \
        'paddlepaddle-gpu==3.3.1' \
        --find-links https://www.paddlepaddle.org.cn/packages/stable/cu126/paddlepaddle-gpu/ ;; \
      *) echo "Expected INSTALL_OCR=true|false, DEVICE=cpu|gpu" >&2; exit 1 ;; \
    esac && pip check

FROM python:3.12-slim-bookworm AS runtime
ARG DEVICE=cpu
ARG INSTALL_OCR=false
RUN if [ "$INSTALL_OCR" = true ]; then \
      apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
      && rm -rf /var/lib/apt/lists/*; \
    fi
RUN useradd --create-home --uid 10001 --user-group appuser \
    && install -d -o appuser -g appuser /data /home/appuser/paddlex_models

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/opt/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ALEMBIC_CONFIG=/opt/app/alembic.ini \
    OCR_DEVICE=${DEVICE} \
    PADDLEX_HOME=/home/appuser/paddlex_models

COPY --from=builder /opt/venv /opt/venv
COPY main.py alembic.ini /opt/app/
COPY alembic/ /opt/app/alembic/
WORKDIR /data
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=3).close()"]
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1"]
