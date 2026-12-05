FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY ui/package*.json ./
RUN npm ci --no-audit --no-fund
COPY ui/ ./
COPY backend/translations.json /backend/translations.json
RUN npm run build

FROM python:3.12-slim-bookworm AS riotx
ARG RIOTX_VERSION=2.0.0
ARG RIOTX_SHA256=24a0d6e79f76a5db7f18f0d1ba21cef136fa7b980980f7febcf4e9feeee26179
RUN python -c "import urllib.request,hashlib,zipfile; urllib.request.urlretrieve('https://github.com/redis/riotx-dist/releases/download/v${RIOTX_VERSION}/riotx-${RIOTX_VERSION}.zip','/tmp/riotx.zip'); actual=hashlib.sha256(open('/tmp/riotx.zip','rb').read()).hexdigest(); assert actual=='${RIOTX_SHA256}',actual; zipfile.ZipFile('/tmp/riotx.zip').extractall('/opt');"

FROM eclipse-temurin:21-jdk-jammy AS adapter
COPY --from=riotx /opt/riotx-2.0.0/lib /opt/riotx/lib
COPY backend/java/WorkbenchRiotx.java /build/WorkbenchRiotx.java
RUN javac --release 21 -cp '/opt/riotx/lib/*' -d /build/classes /build/WorkbenchRiotx.java

FROM eclipse-temurin:21-jre-jammy AS java
FROM python:3.12-slim-bookworm
ENV JAVA_HOME=/opt/java/openjdk PATH="/opt/riotx/bin:/opt/java/openjdk/bin:$PATH" PYTHONUNBUFFERED=1 DATA_DIR=/data
COPY --from=java /opt/java/openjdk /opt/java/openjdk
COPY --from=riotx /opt/riotx-2.0.0 /opt/riotx
RUN chmod +x /opt/riotx/bin/riotx && useradd --uid 10001 --create-home workbench && mkdir /data && chown workbench /data
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./backend/
COPY --from=adapter /build/classes ./reactive-adapter/
COPY runtime.json ./
COPY --from=ui /ui/dist/client ./static/
USER workbench
EXPOSE 8088
HEALTHCHECK --interval=15s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8088/api/health')"
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8088", "--workers", "1"]
