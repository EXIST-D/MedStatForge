# Full, self-contained execution image. It intentionally starts from the
# project's Canonical-rootfs image rather than inheriting R from WSL, the
# desktop host, or Docker Hub. The R binary is downloaded during image build.
FROM medstatforge/ubuntu-noble:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH=/opt/venv/bin:/opt/R/4.4.2/bin:$PATH \
    MEDICAL_SKILL_ROOT=/opt/medical-skill

ADD https://cdn.posit.co/r/ubuntu-2404/pkgs/r-4.4.2_1_amd64.deb /tmp/r.deb

RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      /tmp/r.deb python3 python3-venv fonts-noto-cjk fontconfig \
      libfreetype6-dev libfontconfig1-dev libharfbuzz-dev libfribidi-dev libxml2-dev \
    && python3 -m venv /opt/venv \
    && fc-cache -f \
    && rm -rf /var/lib/apt/lists/* /tmp/r.deb

WORKDIR /app
COPY services/api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt Pillow==11.1.0

# qgraph pulls Hmisc/rmarkdown via its declared dependency graph; `fs` in
# that graph compiles against libuv and `jpeg` needs the image-format headers.
# Install all of them before resolving R dependencies, never in a study run.
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      libuv1-dev libpng-dev libtiff-dev libjpeg-dev libwebp-dev \
    && rm -rf /var/lib/apt/lists/*

# Packages are installed at image-build time, never dynamically in a study run.
# `qgraph` is required by the ready network-analysis module (EBICglasso and
# bootstrap re-estimation), so it belongs in the isolated execution image.
RUN R -q -e 'install.packages(c("yaml", "jsonlite", "digest", "openxlsx2", "ggplot2", "patchwork", "svglite", "png", "qgraph"), repos="https://cloud.r-project.org")' \
    && R -q -e 'stopifnot(requireNamespace("qgraph", quietly=TRUE), packageVersion("qgraph") >= "1.9.8")'

# The Skill records a run-local `renv.lock` after execution.  Bundle renv in
# the image so this audit step never attempts a network installation during a
# confirmed study run.
RUN R -q -e 'install.packages("renv", repos="https://cloud.r-project.org")' \
    && R -q -e 'stopifnot(requireNamespace("renv", quietly=TRUE))'

# ragg needs image-format headers that are intentionally not pulled by the R
# distribution.  Install it in a separate cached layer so a failed optional
# device compilation never forces a re-download of all other R packages.
RUN R -q -e 'install.packages("ragg", repos="https://cloud.r-project.org")' \
    && R -q -e 'stopifnot(requireNamespace("ragg", quietly=TRUE))'

# Application and Skill sources come after the immutable language runtimes.
# Routine code edits therefore do not invalidate the expensive R dependency
# layers, while every final Worker image still carries a complete source copy.
COPY services/api ./
COPY integrations/medical-analysis-skill /opt/medical-skill

RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --create-home app \
    && chown -R app:app /app /opt/medical-skill
USER app
CMD ["python", "-m", "app.worker"]
