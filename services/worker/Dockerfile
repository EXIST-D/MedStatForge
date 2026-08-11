# The Worker has R 4.4 for the external medical skill; the API never executes R.
FROM rocker/r-ver:4.4.2
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip && rm -rf /var/lib/apt/lists/* && useradd --create-home --uid 10001 app
COPY services/api/requirements.txt ./requirements.txt
RUN pip3 install --break-system-packages -r requirements.txt
COPY services/api ./
RUN chown -R app:app /app
USER app
CMD ["python3", "-m", "app.worker"]
