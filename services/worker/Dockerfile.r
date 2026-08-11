# Full, self-contained execution image.  It intentionally starts from an R
# image instead of inheriting R from WSL or the desktop host.  Build it once
# when Docker Hub/CRAN access is available, then retain the image locally.
FROM rocker/r-ver:4.4.2

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH=/opt/venv/bin:$PATH \
    MEDICAL_SKILL_ROOT=/opt/medical-skill

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-venv build-essential libcurl4-openssl-dev libssl-dev libxml2-dev \
    && python3 -m venv /opt/venv \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY services/api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt Pillow==11.1.0
COPY services/api ./
COPY integrations/medical-analysis-skill /opt/medical-skill

# The first release executes common descriptive and regression workflows.
# Packages are installed at image-build time, never dynamically in a study run.
RUN R -q -e 'install.packages(c("yaml", "jsonlite", "digest", "openxlsx2", "ggplot2", "patchwork", "ragg", "svglite", "png"), repos="https://cloud.r-project.org")'

RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --create-home app \
    && chown -R app:app /app /opt/medical-skill
USER app
CMD ["python", "-m", "app.worker"]
