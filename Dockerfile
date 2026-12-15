# Throughline, hosted copy. Plain Dockerfile: runs on Hugging Face Spaces (Docker SDK), Render,
# Railway or Fly. Listens on $PORT (default 7860). See docs/deploy.md.
#
#   docker build -t throughline .
#   docker run --rm -p 7860:7860 throughline          # no keys: example questions replay
#
# The built-in news graph is built into SQLite at image build time from the committed extraction
# cache (no provider call) and copied to $THROUGHLINE_DATA_DIR at start, so a cold start (a free
# host waking from sleep) takes seconds. The MultiHop-RAG data is downloaded at build time and
# hash-checked.

# --- build stage: compilers and git live here only -------------------------------------------
FROM python:3.11-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /app
COPY pyproject.toml ./
# An empty package keeps the dependency layer cached while the code changes; the runtime stage
# copies the real src/ to the same path, which the editable install points at.
RUN mkdir -p src/throughline && touch src/throughline/__init__.py \
 && pip install -e ".[graph,fetch,nlp]" \
 && python -m spacy download en_core_web_sm

# --- runtime stage ---------------------------------------------------------------------------
FROM python:3.11-slim
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=7860 \
    THROUGHLINE_HOSTED=1 \
    THROUGHLINE_GRAPH_BACKEND=sqlite \
    THROUGHLINE_DATA_DIR=/data \
    THROUGHLINE_GRAPH_SQLITE_PATH=/data/graph.sqlite \
    THROUGHLINE_DB_PATH=/data/app.db \
    THROUGHLINE_LLM_CACHE_DIR=/data/llm_cache
# Hugging Face Spaces runs the container as uid 1000.
RUN useradd --create-home --uid 1000 user \
 && mkdir -p /data /app/data \
 && chown -R user:user /data /app
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY --chown=user:user pyproject.toml ./
COPY --chown=user:user src ./src
COPY --chown=user:user web ./web
COPY --chown=user:user config ./config
COPY --chown=user:user cache ./cache
COPY --chown=user:user scripts ./scripts
COPY --chown=user:user data/results ./data/results
COPY --chown=user:user data/sample_ids.json ./data/sample_ids.json
USER user
RUN python scripts/fetch_multihop.py
# Bake the built-in graph (0 provider calls, a few minutes once, here instead of on every wake).
# The entrypoint copies it to the data directory; a graph already there (a volume) wins.
ENV THROUGHLINE_BAKED_DIR=/app/baked
RUN python -m throughline.hosting.bootstrap --data-dir /app/baked \
 && rm -f /app/baked/ingest_progress.json
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','7860'), timeout=4)"
CMD ["python", "scripts/docker_entrypoint.py"]
