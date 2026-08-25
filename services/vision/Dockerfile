# A local-only visual processor.  It inherits Torch/Transformers from the
# project embedding image, never an application installed on the host.
FROM medstatforge-embedding:latest

USER root
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple \
    HF_HOME=/models/huggingface \
    TRANSFORMERS_CACHE=/models/huggingface
# Reuse the reachable domestic Debian mirror already used by the OCR image.
# This keeps the vision image independent of a transient deb.debian.org 502.
RUN sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-chi-sim tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY services/vision/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY services/vision/app.py ./vision_server.py
COPY services/vision/prewarm.py ./prewarm.py
RUN useradd --uid 10003 --create-home vision && chown -R vision:vision /app /models
USER vision
EXPOSE 8091
CMD ["uvicorn", "vision_server:app", "--host", "0.0.0.0", "--port", "8091"]
