# This image contains its own Python, PyTorch runtime and model cache. It never
# mounts or imports a host Python/venv/model directory.
FROM python:3.12.10-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple \
    HF_HOME=/models/huggingface \
    TRANSFORMERS_CACHE=/models/huggingface

WORKDIR /app
RUN groupadd --gid 10002 embedding && useradd --uid 10002 --gid 10002 --create-home embedding \
    && mkdir -p /models/huggingface && chown -R embedding:embedding /models
COPY services/embedding/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=embedding:embedding services/embedding/app.py ./app.py
USER embedding
EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
