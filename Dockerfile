# DiscloDesk お試し用コンテナ
#   docker build -t disclodesk .
#   docker run --rm -p 8080:8080 -v disclodesk-data:/data disclodesk
# デモデータで試す場合は -e DD_DEMO=1 を付ける
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DD_DATA_DIR=/data \
    DD_HOST=0.0.0.0 \
    DD_PORT=8080

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY disclodesk ./disclodesk
COPY templates ./templates
COPY static ./static
COPY manage.py wsgi.py LICENSE ./

RUN useradd --system --uid 10001 disclodesk \
    && mkdir -p /data && chown disclodesk /data
USER disclodesk
VOLUME ["/data"]
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,sys;urllib.request.urlopen('http://127.0.0.1:8080/health');" || exit 1
CMD ["python", "manage.py", "run"]
