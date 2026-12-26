FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    STATE_DIR=/data PORT=8000 REQUIRE_PERSISTENT_STATE=true
WORKDIR /app
RUN groupadd --gid 10001 ndr && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin ndr \
    && mkdir -p /data && chown 10001:10001 /data
COPY requirements.txt /app/
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY app /app/app
COPY config /app/config
COPY scripts/container_start.py /app/scripts/container_start.py
EXPOSE 8000
# The entrypoint prepares the mounted volume then drops root privileges before importing FastAPI.
HEALTHCHECK --interval=30s --timeout=8s --start-period=30s --retries=3 \
 CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/healthz',timeout=5).close()"
CMD ["python", "/app/scripts/container_start.py"]
