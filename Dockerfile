# syntax=docker/dockerfile:1
FROM python:3.12-slim AS formblocks
ADD --checksum=sha256:c3013781866220a1a491c59f5c5eb9273be86c0c98b67910a702517d43e1907c https://codeload.github.com/nodemode-dev/formblocks/tar.gz/792ae9e274b6dd62220626e7ab301c2a181bffb2 /tmp/formblocks.tar.gz
RUN mkdir -p /opt/formblocks \
    && tar -xzf /tmp/formblocks.tar.gz --strip-components=1 -C /opt/formblocks \
    && rm /tmp/formblocks.tar.gz

FROM python:3.12-slim
ENV PYTHONPATH=/opt/formblocks/backend \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && install -d -m 0700 -o 10001 -g 10001 /data
COPY --from=formblocks /opt/formblocks/backend/app /opt/formblocks/backend/app
COPY --from=formblocks /opt/formblocks/LICENSE /opt/formblocks/NOTICE.md /opt/formblocks/
COPY lego_engine ./lego_engine
USER 10001:10001
EXPOSE 8000
VOLUME ["/data"]
CMD ["python", "-m", "lego_engine.mcp_server", "--transport", "http", "--host", "0.0.0.0", "--port", "8000", "--ldraw", "/ldraw", "--cache", "/data"]
