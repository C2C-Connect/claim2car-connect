FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv/claim2car-ocr
RUN groupadd --gid 10001 claim2car && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin claim2car
COPY workers/document_ocr/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY workers/document_ocr/main.py ./main.py
USER 10001:10001
EXPOSE 8081
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/health/live', timeout=3).read()"
CMD ["uvicorn","main:app","--host","0.0.0.0","--port","8081","--no-access-log"]
