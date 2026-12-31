# syntax=docker/dockerfile:1
FROM --platform=$BUILDPLATFORM node:24-bookworm-slim AS interface
WORKDIR /build/gateway/pi-web/frontend
COPY gateway/pi-web/frontend/ ./
COPY gateway/pi-web/static/ ../static/
COPY gateway/pi-web/get_vendor.sh ../get_vendor.sh
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && bash ../get_vendor.sh && npm ci
COPY gateway/pi-web/firmware-attempts.es.json ../firmware-attempts.es.json
COPY LICENSE LICENSING.md THIRD_PARTY_NOTICES.md /build/
COPY licensing/ /build/licensing/
COPY docs/help/ /build/docs/help/
ARG VITE_MODULINKR_SOURCE_REVISION
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates openssh-client openssl iproute2 iw tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 modulinkr \
    && useradd --system --uid 10001 --gid 10001 --home-dir /var/lib/modulinkr-data --shell /usr/sbin/nologin modulinkr \
    && install -d -o 10001 -g 10001 -m 0700 /var/lib/modulinkr-data /var/lib/modulinkr-web /etc/modulinkr \
    && install -d -o 0 -g 0 -m 0755 /etc/modulinkr-ai
WORKDIR /opt/modulinkr
COPY gateway/pi-service/ pi-service/
COPY shared/backup/archive.py pi-service/backup_archive.py
COPY server/consumer/durable_queue.py pi-service/durable_queue.py
COPY server/api/node_replacement_ticket.py pi-service/node_replacement_ticket.py
COPY gateway/pi-web/*.py gateway/pi-web/firmware-attempts.es.json pi-web/
COPY --from=interface /build/gateway/pi-web/static/rak-onboarding.js pi-web/static/
COPY --from=interface /build/gateway/pi-web/static/locales/*.json pi-web/static/locales/
COPY --from=interface /build/gateway/pi-web/static/vendor/esptool-bundle.js pi-web/static/vendor/
COPY --from=interface /build/gateway/pi-web/frontend/dist/ pi-web/frontend/dist/
RUN python -IB pi-service/verify_viewer_build.py --check-dist pi-web/frontend/dist
COPY deploy/gateway/container-entrypoint.sh /usr/local/bin/modulinkr-gateway
RUN pip install --no-cache-dir 'fastapi>=0.115,<1' 'uvicorn>=0.34,<1' 'httpx>=0.28,<1' \
    'pydantic>=2.7,<3' 'cryptography>=44,<51' 'PyJWT>=2.15,<3' pyserial paho-mqtt 'esptool==5.6.0' \
    'paramiko==5.1.0' 'smbprotocol==1.17.0' \
    && pip install --no-cache-dir --no-deps --require-hashes -r pi-service/bacnet-requirements.txt \
    && chmod 0755 /usr/local/bin/modulinkr-gateway \
    && install -m 0644 pi-service/update-catalog.pub /opt/modulinkr/update-catalog.pub
# Las fuentes y el archivo de confianza se montan solo para comprobar la copia.
RUN --mount=type=bind,target=/source \
    python -IB /source/tools/radio_package.py verify /opt/modulinkr/pi-service/lora-radio.bin
RUN --mount=type=bind,target=/source \
    --mount=type=secret,id=node_release_public_key,required=true \
    MODULINKR_FIRMWARE_RELEASE_PUBLIC_KEY=/run/secrets/node_release_public_key \
    python -IB - /source /opt/modulinkr/pi-service /etc/modulinkr-firmware-release.pem <<'VERIFY_NODE'
from pathlib import Path
import sys

source, service, destination = map(Path, sys.argv[1:])
sys.path.insert(0, str(source / 'tools'))
from node_package import public_key_bytes, verify_distribution

verify_distribution(source, service)
with destination.open('xb') as output:
    output.write(public_key_bytes())
destination.chmod(0o644)
VERIFY_NODE
COPY --chmod=0644 VERSION /opt/modulinkr/update-versions/gateway
RUN chmod 0755 /opt/modulinkr/update-versions
ARG MODULINKR_GATEWAY_VERSION
USER 10001:10001
RUN PYTHONPATH=/opt/modulinkr/pi-service python - "$MODULINKR_GATEWAY_VERSION" <<'VERIFY_VERSION'
from pathlib import Path
import sys
from update_catalog import version_number

installed = Path('/opt/modulinkr/update-versions/gateway').read_text().strip()
if not version_number(installed) or (sys.argv[1] and installed != sys.argv[1]):
    raise SystemExit('update_invalid_gateway_version')
VERIFY_VERSION
ENV MODULINKR_INSTALLATION_PLATFORM=container \
    MODULINKR_SETUP_PLATFORM=container \
    MODULINKR_SETUP_DIRECTORY=/var/lib/modulinkr-web/setup \
    MODULINKR_IDENTITY_CONFIG=/var/lib/modulinkr-web/identity.json \
    MODULINKR_DB=/var/lib/modulinkr-data/modulinkr_buffer.db \
    MODULINKR_WEB_SETTINGS=/var/lib/modulinkr-data/modulinkr_web_settings.json \
    MODULINKR_GUI_V2_BENCH=1 \
    MODULINKR_GUI_V2_DIST=/opt/modulinkr/pi-web/frontend/dist \
    MODULINKR_UPDATE_CATALOG_PUBLIC_KEY=/opt/modulinkr/update-catalog.pub \
    MODULINKR_WEB_CERT=/var/lib/modulinkr-web/tls/live/web-cert.pem \
    MODULINKR_WEB_KEY=/var/lib/modulinkr-web/tls/live/web-key.pem \
    MODULINKR_PORT=/dev/modulinkr-radio
EXPOSE 8443
ENTRYPOINT ["/usr/local/bin/modulinkr-gateway"]
CMD ["web"]
