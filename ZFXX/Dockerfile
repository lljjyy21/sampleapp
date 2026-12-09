FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-chi-sim antiword fonts-noto-cjk ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /srv/zfxx
COPY server/requirements*.txt server/
RUN pip install --no-cache-dir -r server/requirements.txt -c server/requirements-verified.txt && useradd --create-home --uid 10001 zfxx && install -d -o zfxx -g zfxx /var/lib/zfxx
COPY server/ server/
COPY web/ web/
USER zfxx
ENV ZFXX_DATA_DIR=/var/lib/zfxx
EXPOSE 8080
CMD ["uvicorn","server.app:app","--host","0.0.0.0","--port","8080","--proxy-headers","--forwarded-allow-ips","*","--no-access-log"]
