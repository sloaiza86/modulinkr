FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d \
    && chmod 0755 /usr/sbin/policy-rc.d \
    && apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gpg openssl python3 python3-venv \
        postgresql-16 postgresql-client-16 nginx mosquitto openjdk-21-jdk-headless certbot openssh-client \
    && install -d /etc/apt/keyrings \
    && curl -fsSL https://packages.smallstep.com/keys/apt/repo-signing-key.gpg -o /etc/apt/keyrings/smallstep.asc \
    && printf '%s\n' 'Types: deb' 'URIs: https://packages.smallstep.com/stable/debian' \
        'Suites: debs' 'Components: main' 'Signed-By: /etc/apt/keyrings/smallstep.asc' > /etc/apt/sources.list.d/smallstep.sources \
    && apt-get update && apt-get install -y --no-install-recommends step-cli step-ca \
    && rm -rf /var/lib/apt/lists/* \
    && for account in modulinkr-api modulinkr-consumer modulinkr-keycloak modulinkr-pki modulinkr-query modulinkr-mcp; do \
        useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$account"; done \
    && useradd --system --user-group --no-create-home --shell /usr/sbin/nologin --groups mosquitto modulinkr-external \
    && install -d /var/lib/modulinkr /var/lib/modulinkr-keycloak /etc/modulinkr /etc/modulinkr-keycloak \
    && ln -s /var/lib/modulinkr/api /var/lib/modulinkr-api \
    && ln -s /var/lib/modulinkr/pki /var/lib/modulinkr-pki
WORKDIR /opt/modulinkr
COPY --chmod=0644 VERSION /opt/modulinkr/update-versions/server
RUN chmod 0755 /opt/modulinkr/update-versions
COPY server/api/ api/
COPY server/requirements-mcp.txt ./
COPY server/consumer/ consumer/
COPY server/db/ db/
COPY server/keycloak/ keycloak/
COPY gateway/pi-service/update_catalog.py gateway/pi-service/node_locations.py ./
COPY gateway/pi-service/modbus_command.py gateway/pi-service/node_locations.py gateway/pi-web/host_resources.py consumer/
COPY deploy/server/container_runtime.py /opt/modulinkr/container_runtime.py
COPY deploy/server/renew_certificate.py /opt/modulinkr/renew_certificate.py
COPY gateway/pi-service/setup_tls.py gateway/pi-service/certificate_root_transition.py /opt/modulinkr/
RUN python3 -m venv /opt/modulinkr/.venv \
    && /opt/modulinkr/.venv/bin/pip install --no-cache-dir -r requirements-mcp.txt paho-mqtt \
    && /opt/modulinkr/.venv/bin/python -B -c 'import api.mcp_service'
RUN install -d /opt/modulinkr-identity \
    && python3 -c 'from pathlib import Path; from keycloak.artifacts import pinned_release,download_archive,prepare_runtime; release=pinned_release(); stage=Path("/tmp"); archive=stage/release.archive; runtime=stage/release.directory; download_archive(archive,release); prepare_runtime(archive,runtime,release); runtime.rename(Path("/opt/modulinkr-identity")/release.directory); archive.unlink()' \
    && runtime="$(find /opt/modulinkr-identity -mindepth 1 -maxdepth 1 -type d -name 'keycloak-*')" \
    && chmod 0755 "$runtime" \
    && ln -s "$runtime" /opt/modulinkr-identity/runtime
RUN java_home="$(dirname "$(dirname "$(readlink -f /usr/bin/javac)")")" \
    && runtime="$(readlink -f /opt/modulinkr-identity/runtime)" \
    && python3 -m keycloak.embedded.build --java-home "$java_home" --keycloak-home "$runtime" --output /tmp/modulinkr-provider \
    && install -m 0644 /tmp/modulinkr-provider/modulinkr-embedded.jar /opt/modulinkr-identity/runtime/providers/ \
    && rm -rf /tmp/modulinkr-provider \
    && /opt/modulinkr-identity/runtime/bin/kc.sh build --db=postgres --health-enabled=true \
        --spi-login--provider=modulinkr-embedded --spi-email-template--provider=modulinkr-embedded
ENTRYPOINT ["/opt/modulinkr/.venv/bin/python", "/opt/modulinkr/container_runtime.py"]
