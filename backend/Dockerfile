# O backend continua interno: a interface passa a pertencer ao LibreChat.
FROM python:3.12-slim-bookworm
ARG AEGISBOX_RELEASE_VERSION=2.1.3
LABEL org.opencontainers.image.title="AegisBox Europe" org.opencontainers.image.version="${AEGISBOX_RELEASE_VERSION}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data
WORKDIR /app
COPY requirements.txt .
# O UID coincide com a primeira versao, preservando o acesso ao volume existente.
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 ttd \
    && useradd --uid 10001 --gid 10001 --no-create-home ttd \
    && mkdir -p /data \
    && chown -R ttd:ttd /data
COPY talk_to_data ./talk_to_data
COPY migrations ./migrations
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "talk_to_data.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
