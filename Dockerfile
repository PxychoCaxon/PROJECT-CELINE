FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

FROM base AS voice-dependencies
RUN apt-get update && apt-get install -y --no-install-recommends curl libopus0 libsndfile1 \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install torch==2.8.0+cu128 torchaudio==2.8.0+cu128 \
      --extra-index-url https://download.pytorch.org/whl/cu128
COPY requirements-discord-voice.txt requirements-voice.txt ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements-discord-voice.txt && pip check \
    && python -c "import voice_recv_dave"
ENV CELINE_VOICE_CACHE=/var/cache/celine/models \
    HF_HOME=/var/cache/celine/huggingface HF_HUB_OFFLINE=1 \
    XDG_CACHE_HOME=/var/cache/celine LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib
RUN install -d -o 65532 -g 65532 /var/cache/celine /var/cache/celine/models

FROM base AS source
COPY celine/ celine/
COPY config/ config/
COPY migrations/ migrations/
COPY tests/ tests/
COPY celine_original_verbatim.json .

FROM voice-dependencies AS voice
COPY --from=source /app /app
USER 65532:65532
CMD ["python","-m","celine.app"]

FROM source AS gateway
USER 65532:65532
CMD ["python","-m","celine.app"]
