# This image contains its own Python, PyTorch runtime and model cache. It never
# mounts or imports a host Python/venv/model directory.
FROM medstatforge-api:latest

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=3 \
    HF_HOME=/models/huggingface \
    TRANSFORMERS_CACHE=/models/huggingface \
    HF_ENDPOINT=https://hf-mirror.com \
    EMBEDDING_MODEL_SOURCE=modelscope \
    EMBEDDING_MODEL_CACHE=/models/bge-m3

WORKDIR /app
USER root
RUN groupadd --gid 10002 embedding && useradd --uid 10002 --gid 10002 --create-home embedding \
    && mkdir -p /models/huggingface && chown -R embedding:embedding /models
COPY services/embedding/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --prefer-binary -r requirements.txt
COPY --chown=embedding:embedding services/embedding/app.py ./embedding_server.py
COPY --chown=embedding:embedding services/embedding/entrypoint.py ./entrypoint.py
USER embedding
EXPOSE 8080
CMD ["python", "entrypoint.py"]
