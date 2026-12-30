FROM python:3.12-slim AS builder

ARG INSTALL_DEV=false

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY pyproject.toml ./
# Install dependencies in a cached layer before copying application source.
RUN mkdir -p app && touch app/__init__.py && \
    pip install --upgrade pip && \
    if [ "$INSTALL_DEV" = "true" ]; then pip install ".[dev]"; else pip install .; fi && \
    pip uninstall --yes bifrost-backend && \
    rm -rf app

FROM python:3.12-slim AS runtime

ARG PRELOAD_MODELS=false

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    HF_HOME="/app/.cache/fastembed" \
    FASTEMBED_CACHE_PATH="/app/.cache/fastembed" \
    TIKTOKEN_CACHE_DIR="/app/.cache/tiktoken"

RUN groupadd --gid 10001 bifrost && \
    useradd --uid 10001 --gid bifrost --create-home --shell /usr/sbin/nologin bifrost

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=bifrost:bifrost pyproject.toml ./
COPY --chown=bifrost:bifrost app ./app
RUN mkdir -p /app/.cache/fastembed /app/.cache/tiktoken && \
    if [ "$PRELOAD_MODELS" = "true" ]; then \
      python -c "from fastembed import TextEmbedding; import tiktoken; \
TextEmbedding(model_name='BAAI/bge-small-en-v1.5', cache_dir='/app/.cache/fastembed', threads=2); \
tiktoken.get_encoding('o200k_base'); \
tiktoken.get_encoding('cl100k_base')"; \
    fi && \
    chown -R bifrost:bifrost /app

USER bifrost

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-server-header"]
