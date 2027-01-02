#!/bin/bash
# GitHub Actions fija la versión de Linux al publicar install.sh.
set -euo pipefail

fail() { printf '%s\n' "$1" >&2; exit 1; }

case "$#:${1:-}" in
    0:) mode=native ;;
    1:--docker) mode=docker ;;
    *) fail "Uso: bash install.sh [--docker]" ;;
esac
[[ -d /run/systemd/system ]] || fail "Se requiere un sistema arrancado con systemd."
if [[ "$mode" == native ]]; then
    [[ ! -e /opt/modulinkr-compose && ! -L /opt/modulinkr-compose ]] ||
        fail "Ya existe /opt/modulinkr-compose. Se conserva la instalación de Docker Compose."
    [[ -r /etc/os-release ]] || fail "Se requiere Debian o Ubuntu de 64 bits."
    . /etc/os-release
    arch=$(dpkg --print-architecture)
    case "${ID:-}:$arch:$(uname -m)" in
        debian:amd64:x86_64|ubuntu:amd64:x86_64|debian:arm64:aarch64|ubuntu:arm64:aarch64) ;;
        *) fail "Se requiere Debian o Ubuntu de 64 bits para amd64 o arm64." ;;
    esac
    if [[ -r /proc/device-tree/model ]] && grep -aq 'Raspberry Pi' /proc/device-tree/model; then
        fail "Para Raspberry Pi se utiliza la imagen del Gateway."
    fi
    tools=(apt-get)
else
    case "$(uname -s):$(uname -m)" in
        Linux:x86_64) arch=amd64 ;;
        Linux:aarch64) arch=arm64 ;;
        *) fail "Docker Compose requiere Linux de 64 bits para amd64 o arm64." ;;
    esac
    [[ -t 1 ]] || fail "Ejecuta bash install.sh --docker en una terminal privada sin redirigir la salida."
    tools=(python3 docker ip systemctl)
fi
for path in /opt/modulinkr /var/lib/modulinkr-{data,web} /etc/modulinkr /var/lib/modulinkr-native.pending /usr/lib/modulinkr-gateway/install.sh; do
    [[ ! -e "$path" && ! -L "$path" ]] || fail "Ya existe $path. Se conserva la instalación."
done
for tool in curl openssl sha256sum sudo "${tools[@]}"; do
    command -v "$tool" >/dev/null || fail "Falta $tool."
done

releases=https://github.com/sloaiza86/modulinkr/releases
version=@VERSION@
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] ||
    fail "Descarga install.sh desde la publicación de ModuLinkr en GitHub."
if [[ "$mode" == native ]]; then
    file="modulinkr-gateway_${version}_$arch.deb"
else
    file="compose-$arch.tar.gz"
fi
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
cd "$dir"
cat > update-catalog.pub <<'KEY'
-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAyyKeLC52tpDYGX7DoyBewMe5v+M7HBspCc3gZaGML9E=
-----END PUBLIC KEY-----
KEY

download() {
    curl -q -fL --proto '=https' --proto-redir '=https' --progress-bar -o "$1" "$releases/download/v$version/$1"
}
download SHA256SUMS
download SHA256SUMS.sig
openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub -in SHA256SUMS -sigfile SHA256SUMS.sig ||
    fail "La firma de la lista de sumas no es válida."
digest=$(awk -v file="$file" '$2 == file { print $1 }' SHA256SUMS)
[[ "$digest" =~ ^[a-f0-9]{64}$ ]] || fail "No se pudo identificar el paquete en la lista firmada."
download "$file"
printf '%s  %s\n' "$digest" "$file" | sha256sum --strict -c -
if [[ "$mode" == native ]]; then
    sudo apt-get update
    sudo apt-get install --no-install-recommends --no-remove "./$file"
    sudo /usr/lib/modulinkr-gateway/install.sh
    exit 0
fi

# La descarga de install.sh es autónoma. El paquete contiene el servicio de actualizaciones.
sudo /usr/bin/python3 -IB - "$PWD/$file" "$digest" "$version" "$arch" <<'COMPOSE'
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path('/opt/modulinkr-compose')
PROJECT = 'modulinkr-gateway'
UNIT = 'modulinkr-compose-updates-gateway.service'
GATEWAY = ROOT / 'deploy/gateway'
FILES = ('compose.yml', 'compose.usb.yml', 'compose.installation.yml')
SERVICE_PATHS = ('/etc/systemd/system/' + UNIT, '/usr/local/libexec/modulinkr-compose-updates/gateway',
                 '/var/lib/modulinkr-compose-updates/gateway', '/run/modulinkr-compose-updates/gateway')
ENV = {'HOME': '/root', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin', 'LC_ALL': 'C'}


def run(*command, capture=False, timeout=90):
    return subprocess.run(command, env=ENV, check=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE if capture else None).stdout


def lines(*command):
    return run(*command, capture=True).splitlines()


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def trusted(path, directory=False):
    info = path.lstat()
    kind = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    check(kind and info.st_uid == 0 and not info.st_mode & 0o022, f'Comprueba el propietario y los permisos de {path}.')


def choose(label, choices):
    if len(choices) == 1:
        return choices[0]
    with open('/dev/tty', 'r') as terminal:
        for index, value in enumerate(choices, 1):
            print(f'{index}. {value}')
        print(label, end=' ', flush=True)
        number = terminal.readline().strip()
    check(number in map(str, range(1, len(choices) + 1)), 'Selección no válida. Vuelve a ejecutar el instalador.')
    return choices[int(number) - 1]


def radio():
    ports = {}
    for port in sorted(Path('/dev').glob('tty*')):
        if re.fullmatch(r'tty(?:USB|ACM)\d+', port.name) and not port.is_symlink() and port.is_char_device():
            ports[port] = port
    for link in sorted(Path('/dev/serial/by-id').glob('*')):
        device = link.resolve()
        if device in ports and ports[device] == device and re.fullmatch(r'[A-Za-z0-9._:+-]+', link.name):
            ports[device] = link
    check(ports, 'Conecta la antena y la radio LoRa por USB. Vuelve a ejecutar el instalador.')
    path = choose('Indica el número de la radio LoRa.', list(ports.values()))
    info = path.stat()
    check(ports.get(path.resolve()) == path and stat.S_ISCHR(info.st_mode) and info.st_gid > 0
          and info.st_mode & 0o060 == 0o060, f'Comprueba el dispositivo y el acceso de su grupo a {path}.')
    return path, info.st_gid


def address():
    interfaces = json.loads(run('ip', '-j', '-4', 'address', 'show', 'up', 'scope', 'global', capture=True))
    addresses = []
    for interface in interfaces:
        if interface['ifname'].startswith(('docker', 'veth', 'br-')):
            continue
        for item in interface.get('addr_info', []):
            ip = ipaddress.IPv4Address(item['local'])
            if not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified):
                addresses.append(str(ip))
    check(addresses, 'Comprueba que el equipo tenga una IPv4 estable y vuelve a ejecutar el instalador.')
    return choose('Indica el número de la IPv4 estable del Gateway.', addresses)


def check_empty():
    check(not any(os.path.lexists(p) for p in SERVICE_PATHS),
          'Ya hay archivos del servicio de actualizaciones. Se conserva la instalación.')
    containers = lines('docker', 'ps', '-a', '--filter', 'label=com.docker.compose.project=' + PROJECT, '-q')
    volumes = lines('docker', 'volume', 'ls', '-q')
    networks = lines('docker', 'network', 'ls', '--format', '{{.Name}}')
    check(not containers and not any(v.startswith(PROJECT + '_') for v in volumes)
          and not {PROJECT + '_default', PROJECT + '-identity'}.intersection(networks),
          'Ya existe un proyecto o hay datos del Gateway en Docker. Se conserva la instalación.')
    with socket.socket() as sock:
        try:
            sock.bind(('0.0.0.0', 443))
        except OSError:
            raise SystemExit('El puerto TCP 443 no está disponible. Comprueba qué servicio lo utiliza.') from None


def unpack(package, digest, directory):
    # Se verifica una copia privada antes de interpretar el archivo con permisos de administración.
    with tempfile.TemporaryFile(dir=directory) as archive:
        checksum = hashlib.sha256()
        fd = os.open(package, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as source:
            check(stat.S_ISREG(os.fstat(fd).st_mode), 'Se requiere un archivo de instalación normal.')
            while block := source.read(1024 * 1024):
                checksum.update(block)
                archive.write(block)
        check(checksum.hexdigest() == digest, 'El paquete ha cambiado. Repite la descarga.')
        archive.seek(0)
        with tarfile.open(fileobj=archive, mode='r:gz') as kit:
            for member in kit:
                path = Path(member.name)
                check(not path.is_absolute() and '..' not in path.parts and (member.isdir() or member.isfile()),
                      'El paquete contiene una ruta o un tipo de archivo no permitido.')
                target = directory / path
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with kit.extractfile(member) as data, target.open('xb') as output:
                        shutil.copyfileobj(data, output, 1024 * 1024)
                    target.chmod(0o644)
    # Las ACL predeterminadas de /opt pueden prevalecer sobre la umask.
    # Solo se ajusta la copia nueva, todavía dentro del directorio privado.
    for folder, _, _ in os.walk(directory):
        os.chmod(folder, 0o755)
    for name in ('images.tar', 'server-image', 'VERSION', 'install-material/server-install.tar.gz',
                 'install-material/server-install.sig', 'deploy/install_compose_updates.py',
                 'gateway/service/update-catalog.pub', *('deploy/gateway/' + f for f in (*FILES, 'compose.updates.yml'))):
        trusted(directory / name)


def prepare_images(directory, version, arch, *, load):
    record = (directory / 'server-image').read_text().split()
    check((directory / 'VERSION').read_text().strip() == version and record[:3] == [version, 'linux', arch]
          and len(record) == 4 and re.fullmatch('sha256:[0-9a-f]{64}', record[3]),
          'El paquete no corresponde a esta versión y arquitectura.')
    tags = ('modulinkr/gateway:local', 'modulinkr/server:local')
    if load:
        current = lines('docker', 'image', 'ls', '--format', '{{.Repository}}:{{.Tag}}')
        for tag in tags:
            check(tag not in current and 'docker.io/' + tag not in current,
                  f'Ya existe la imagen {tag}. Consérvala con otra etiqueta antes de continuar.')
        run('docker', 'image', 'load', '-i', directory / 'images.tar', timeout=900)
    gateway, server = lines('docker', 'image', 'inspect', '--format', '{{.Os}} {{.Architecture}} {{.Id}}', *tags)
    check(server.split() == record[1:] and gateway.split()[:2] == ['linux', arch],
          'Las imágenes no coinciden con la edición y la arquitectura del equipo.')
    return gateway.split()[2]


def verify_stack(stack, ip):
    run('systemctl', 'is-active', '--quiet', UNIT)
    print('Servicio de actualizaciones activo.', flush=True)
    for service in ('communications', 'gateway'):
        ids = lines(*stack, 'ps', '--quiet', service)
        check(len(ids) == 1, f'Comprueba el contenedor {service}.')
        status = lines('docker', 'inspect', '--format', '{{.State.Status}}', ids[0])
        check(status == ['running'], f'El contenedor {service} no está en ejecución.')
    run(*stack, 'exec', '-T', 'communications', 'sh', '-ec',
        'test -c /dev/modulinkr-radio && test -r /dev/modulinkr-radio && test -w /dev/modulinkr-radio')
    print('Comunicaciones en ejecución con acceso al puerto USB.', flush=True)
    certificate = run(*stack, 'exec', '-T', 'gateway', 'openssl', 'x509', '-in',
                      '/var/lib/modulinkr-web/tls/live/web-cert.pem', '-outform', 'PEM', capture=True)
    tls = ssl.create_default_context(cadata=certificate)
    client = http.client.HTTPSConnection(ip, 443, timeout=10, context=tls)
    try:
        client.request('GET', '/setup')
        check(client.getresponse().status == 200, 'Comprueba el acceso HTTPS al asistente del Gateway.')
    finally:
        client.close()
    print('Visor disponible por HTTPS.', flush=True)


def install(package, digest, version, arch):
    os.umask(0o022)
    os.chdir('/')
    trusted(ROOT.parent, directory=True)
    check(sys.version_info >= (3, 11), 'El servicio de actualizaciones requiere Python 3.11 o posterior con venv.')
    try:
        run(sys.executable, '-I', '-c', 'import venv, ensurepip')
    except subprocess.CalledProcessError:
        sys.exit('Instala el módulo venv de Python 3 y vuelve a ejecutar el instalador.')
    os.environ.clear()
    os.environ.update(ENV)
    check(os.isatty(1), 'Se requiere una terminal privada.')
    endpoint = run('docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}', capture=True).strip()
    check(endpoint in ('unix:///var/run/docker.sock', 'unix:///run/docker.sock'),
          'Selecciona el motor Docker local para el administrador y vuelve a ejecutar el instalador.')
    run('docker', 'info', '--format', '{{.ServerVersion}}')
    compose_version = run('docker', 'compose', 'version', '--short', capture=True).strip()
    match = re.match(r'v?(\d+)\.(\d+)\.(\d+)', compose_version)
    check(match and int(match[1]) >= 2, 'Se requiere Docker Compose v2 o posterior.')
    if tuple(map(int, match.groups())) < (2, 24, 4):
        print('Para instalar también el Servidor en este equipo se requiere Docker Compose 2.24.4 o posterior.')
    pending = ROOT / '.installing'
    if os.path.lexists(ROOT):
        trusted(ROOT, directory=True)
        check(pending.is_file(), f'Ya existe {ROOT}. Se conserva la instalación.')
        trusted(pending)
        saved, image, ip = pending.read_text().split()
        check(saved == digest, 'Reanuda con el instalador de la misma versión. Se conservan los datos.')
        for name in ('deploy', 'deploy/gateway'):
            trusted(ROOT / name, directory=True)
        trusted(GATEWAY / '.env')
        trusted(ROOT / 'deploy/install_compose_updates.py')
        for name in (*FILES, 'compose.updates.yml'):
            trusted(GATEWAY / name)
        trusted(ROOT / 'server-image')
        trusted(ROOT / 'VERSION')
        check(prepare_images(ROOT, version, arch, load=False) == image,
              'La imagen del Gateway ha cambiado. Se conserva la instalación pendiente.')
        print('Se reanuda la instalación pendiente.', flush=True)
    else:
        check_empty()
        port, gid = radio()
        ip = address()
        with tempfile.TemporaryDirectory(dir=ROOT.parent) as work:
            folder = Path(work) / 'kit'
            folder.mkdir()
            unpack(package, digest, folder)
            env = folder / 'deploy/gateway/.env'
            with env.open('x') as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(f'MODULINKR_RADIO_DEVICE={port}\nMODULINKR_RADIO_GROUP={gid}\n'
                             f'MODULINKR_WEB_BIND={ip}\nMODULINKR_WEB_PORT=443\nMODULINKR_SETUP_ORIGIN=https://{ip}\n'
                             f'MODULINKR_INSTALL_MATERIAL={ROOT}/install-material\n')
            image = prepare_images(folder, version, arch, load=True)
            (folder / 'images.tar').unlink()
            with (folder / pending.name).open('x') as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(f'{digest} {image} {ip}\n')
            folder.rename(ROOT)

    files = [GATEWAY / name for name in FILES]
    stack = ['docker', 'compose', '--project-name', PROJECT, '--project-directory', GATEWAY, '--env-file', GATEWAY / '.env']
    update = [sys.executable, '-I', ROOT / 'deploy/install_compose_updates.py', 'gateway', '--env-file', GATEWAY / '.env']
    for path in files:
        stack.extend(['--file', path])
        update.extend(['--compose-file', path])
    run(*stack, 'config', '--quiet')
    run(*stack, 'up', '-d', '--no-build', '--pull', 'never', '--no-recreate', '--wait', timeout=240)
    run(*update, timeout=1200)
    stack.extend(['--file', GATEWAY / 'compose.updates.yml'])
    verify_stack(stack, ip)
    run(*stack, 'exec', '-T', 'gateway', '/usr/local/bin/modulinkr-gateway', 'code')
    pending.unlink()


if __name__ == '__main__':
    try:
        with open('/run/modulinkr-compose-install.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            install(*sys.argv[1:])
    except BlockingIOError:
        sys.exit('Hay otra instalación en curso.')
    except (OSError, ValueError, KeyError, http.client.HTTPException, tarfile.TarError, subprocess.SubprocessError) as error:
        sys.exit(f'No se pudo completar la instalación ({error}). Corrige el problema y repite bash install.sh --docker.')
COMPOSE
