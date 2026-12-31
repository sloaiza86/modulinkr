#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 022
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = aarch64 ] && [ "$(id -u)" = 0 ] ||
    { printf '%s\n' 'image_build_requires_root_on_linux_arm64' >&2; exit 2; }
if [ "$#" -ne 5 ]; then
    printf '%s\n' 'build-image.sh BASE.img SHA256 OUTPUT.img RADIO_IMAGE SIGNED_INSTALLATION_DIRECTORY|--gateway-only' >&2
    exit 2
fi
base="$(realpath -- "$1")"
sha="$2"
output="$(realpath -m -- "$3")"
source="$(cd "$(dirname "$0")/../.." && pwd)"
radio="$(realpath -- "$4")"
materials="$5"
if [ "$materials" = --gateway-only ]; then
    materials=''
elif [ -z "$materials" ] || [ ! -f "$materials/server-install.tar.gz" ] || [ ! -f "$materials/server-install.sig" ]; then
    printf '%s\n' 'install_material_incomplete' >&2
    exit 2
fi
python3 -IB - "$source" "$radio" <<'FIRMWARE'
from pathlib import Path
import sys
source = Path(sys.argv[1])
sys.path.insert(0, str(source / "gateway/pi-web"))
sys.path.insert(0, str(source / "tools"))
from node_package import verify_distribution
from radio_package import verify_distribution as verify_radio
from release_packages import viewer_assets
sys.path.insert(0, str(source / "gateway/pi-service"))
from update_catalog import version_number
if not version_number((source / "VERSION").read_text().strip()):
    raise SystemExit("update_invalid_gateway_version")
verify_distribution(source)
viewer_assets(source / "gateway/pi-web/frontend/dist")
image = Path(sys.argv[2])
verify_radio(source, image)
FIRMWARE
[[ "$sha" =~ ^[0-9a-fA-F]{64}$ && "$output" = *.img ]] &&
    [ -f "$base" ] && [ ! -e "$output" ] && [ ! -L "$output" ] &&
    [ -f "$source/gateway/pi-web/frontend/dist/index.html" ] ||
    { printf '%s\n' 'image_build_inputs_invalid' >&2; exit 2; }
base_hash="$(sha256sum -- "$base" | cut -d' ' -f1)"
[ "$base_hash" = "${sha,,}" ] || { printf '%s\n' 'base_image_hash_mismatch' >&2; exit 1; }

staging="$(mktemp --tmpdir="$(dirname "$output")" '.modulinkr-image.XXXXXXXX')"
work="$(mktemp -d)"
loop=''
cleanup() {
    if mountpoint -q "$work/root"; then umount "$work/root"; fi
    if [ -n "$loop" ]; then losetup -d "$loop"; fi
    if [ -e "$staging" ]; then rm -- "$staging"; fi
    if [ -d "$work/install-material" ]; then
        rm -f -- "$work/install-material/server-install.tar.gz" "$work/install-material/server-install.sig" \
            "$work/install-material/update-catalog.pub"
        rmdir "$work/install-material"
    fi
    rmdir "$work/root" "$work"
}
trap cleanup EXIT
mkdir "$work/root"
if [ -n "$materials" ]; then
    mkdir "$work/install-material"
    install -m 0644 "$materials/server-install.tar.gz" "$materials/server-install.sig" \
        "$source/gateway/pi-service/update-catalog.pub" "$work/install-material/"
    python3 -IB "$source/tools/build_install_bundle.py" verify "$work/install-material" \
        "$work/install-material/update-catalog.pub"
fi
cp --sparse=always -- "$base" "$staging"
truncate -s +3G "$staging"
loop="$(losetup --find --show --partscan "$staging")"
boot="${loop}p1"
root="${loop}p2"
[ "$(blkid -s TYPE -o value "$boot")" = vfat ] &&
    [ "$(blkid -s TYPE -o value "$root")" = ext4 ] ||
    { printf '%s\n' 'base_image_partition_layout_invalid' >&2; exit 1; }
growpart "$loop" 2
partprobe "$loop"
e2fsck -fy "$root" || [ "$?" -eq 1 ]
resize2fs "$root"
mount "$root" "$work/root"
rootfs="$work/root"
grep -Eq '^(ID|ID_LIKE)=.*(debian|raspbian)' "$rootfs/etc/os-release" &&
    grep -Eq '^VERSION_CODENAME=trixie$' "$rootfs/etc/os-release" &&
    [ -f "$rootfs/etc/fstab" ] &&
    grep -q '/boot/firmware' "$rootfs/etc/fstab" ||
    { printf '%s\n' 'base_image_requires_raspberry_pi_os_trixie' >&2; exit 1; }

destination="$rootfs/usr/local/lib/modulinkr-image"
install -d -m 0755 "$destination/gateway" "$rootfs/opt/modulinkr/update-versions"
install -m 0644 "$source/VERSION" "$rootfs/opt/modulinkr/update-versions/gateway"
if [ -n "$materials" ]; then
    install -d -m 0755 "$rootfs/opt/modulinkr/install-material"
    install -m 0644 "$work/install-material/server-install.tar.gz" "$work/install-material/server-install.sig" \
        "$rootfs/opt/modulinkr/install-material/"
fi
(
    cd "$source/gateway"
    shopt -s nullglob
    exclusions=(--exclude='*/__pycache__' --exclude='*/.env*' --exclude='.impeccable' --exclude='*~')
    for suffix in orig bak backup old rej save swp swo tmp; do
        exclusions+=("--exclude=*.$suffix" "--exclude=*.$suffix.*")
    done
    tar "${exclusions[@]}" \
        -cf - pi-service/*.py pi-service/*.sh pi-service/*.version pi-service/*.bin pi-service/*.sha256 \
        pi-service/*.json pi-service/*.pub pi-service/*requirements.txt pi-service/installer/install.sh \
        pi-service/installer/lib/*.py pi-service/installer/lib/*.sh pi-service/systemd/*.service pi-web/*.py pi-web/*.sh \
        pi-web/firmware-attempts.es.json pi-web/frontend/dist pi-web/static/rak-onboarding.js pi-web/static/locales/*.json
) | tar --directory "$destination/gateway" --no-same-owner --no-same-permissions --extract --file=-
install -m 0644 "$radio" "$destination/gateway/pi-service/lora-radio.bin"
# Se contrasta lo copiado antes de incorporar la raíz pública al sistema de destino.
python3 -IB - "$source" "$destination" "$rootfs" "$radio" <<'NODE'
from pathlib import Path
import sys

source, destination, rootfs, image = map(Path, sys.argv[1:])
sys.path.insert(0, str(source / "tools"))
from node_package import public_key_bytes, verify_distribution
from radio_package import distribution_record, verify_distribution as verify_radio

verify_distribution(source, destination / 'gateway/pi-service')
verify_radio(source, destination / 'gateway/pi-service/lora-radio.bin', distribution_record(source, image))
key = public_key_bytes()
with (rootfs / 'etc/modulinkr-firmware-release.pem').open('xb') as output:
    output.write(key)
NODE
install -m 0644 "$source/shared/backup/archive.py" "$destination/gateway/pi-service/backup_archive.py"
install -m 0644 "$source/server/consumer/durable_queue.py" "$destination/gateway/pi-service/durable_queue.py"
install -m 0644 "$source/server/api/node_replacement_ticket.py" "$destination/gateway/pi-service/node_replacement_ticket.py"
[ ! -e "$rootfs/usr/sbin/policy-rc.d" ] && [ ! -L "$rootfs/usr/sbin/policy-rc.d" ]
cat > "$rootfs/usr/sbin/policy-rc.d" <<'POLICY'
#!/bin/sh
exit 101
POLICY
chmod 0755 "$rootfs/usr/sbin/policy-rc.d"
chroot "$rootfs" /bin/bash -eu <<'PREPARE'
export DEBIAN_FRONTEND=noninteractive
image=/usr/local/lib/modulinkr-image
apt-get update
apt-get -o Dpkg::Use-Pty=0 install -y python3 python3-venv python3-pip python3-serial python3-cryptography \
    network-manager dnsmasq-base nftables iw iproute2 python3-dbus ca-certificates curl unzip avahi-daemon openssh-client
python3 -m venv /tmp/modulinkr-image-build
venv=/tmp/modulinkr-image-build/bin
"$venv/python" -m pip download --only-binary=:all: --dest "$image/wheels" \
    pip fastapi uvicorn 'httpx>=0.28,<1' 'pydantic>=2.7,<3' 'cryptography>=44,<51' \
    'PyJWT>=2.15,<3' paho-mqtt pyserial 'paramiko==5.1.0' 'smbprotocol==1.17.0'
# La distribución de esptool se compila durante la preparación, con acceso a la red.
"$venv/python" -m pip wheel --wheel-dir "$image/wheels" --only-binary=:all: --no-binary=esptool 'esptool==5.6.0'
"$venv/python" -m pip install --no-index --find-links "$image/wheels" 'esptool==5.6.0'
"$venv/python" -m esptool version
"$venv/python" -m pip download --no-deps --only-binary=:all: --require-hashes --dest "$image/wheels" \
    -r "$image/gateway/pi-service/bacnet-requirements.txt"
(
    cd "$image/gateway/pi-web"
    /bin/bash get_vendor.sh --runtime-only
)
rm -rf /tmp/modulinkr-image-build
apt-get clean
PREPARE
rm -- "$rootfs/usr/sbin/policy-rc.d"
install -m 0755 "$source/deploy/raspberry-pi/first-boot.sh" "$destination/first-boot.sh"
install -m 0644 "$source/deploy/raspberry-pi/modulinkr-first-boot.service" \
    "$source/deploy/raspberry-pi/modulinkr-first-boot.timer" "$rootfs/etc/systemd/system/"
install -d -m 0755 "$rootfs/etc/systemd/system/timers.target.wants"
ln -s ../modulinkr-first-boot.timer "$rootfs/etc/systemd/system/timers.target.wants/modulinkr-first-boot.timer"
sync
umount "$rootfs"
losetup -d "$loop"
loop=''
chmod 0644 "$staging"
mv -T --no-clobber "$staging" "$output"
[ ! -e "$staging" ]
sha256sum -- "$output"
