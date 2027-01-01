FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HOME=/opt/claim2car
WORKDIR /srv/claim2car-ocr
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 claim2car \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /opt/claim2car --shell /usr/sbin/nologin claim2car \
    && mkdir -p /opt/claim2car \
    && chown -R 10001:10001 /opt/claim2car
COPY workers/document_ocr/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
# Download and initialize the exact OCR pipeline at image-build time so a live
# request does not trigger an uncontrolled model download or runtime egress.
RUN HOME=/opt/claim2car python -c "from paddleocr import PaddleOCR; PaddleOCR(use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False)" && chown -R 10001:10001 /opt/claim2car
COPY workers/document_ocr/main.py ./main.py
USER 10001:10001
EXPOSE 8081
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/health/ready', timeout=3).read()"
CMD ["uvicorn","main:app","--host","0.0.0.0","--port","8081","--no-access-log"]
