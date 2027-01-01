# Installing the ModuLinkr Gateway

Set up the Gateway on a Raspberry Pi, directly on a Linux PC or with Docker Compose, then open the setup wizard.

## 1. Choose an installation method

The Gateway receives LoRa frames from nodes and forwards readings to the Server. Choose a host for the Gateway. During setup you can install a Server or link an existing one.

| Hardware | Method |
| --- | --- |
| Dedicated Raspberry Pi with a microSD card you can erase | [Install ModuLinkr on Raspberry Pi](#chapter-3) |
| Debian or Ubuntu PC running systemd | [Install ModuLinkr on Linux](#chapter-2) |
| Linux host with Docker, Compose and USB access to the radio | [Install ModuLinkr with Docker Compose](#chapter-4) |

The radio remains connected to the Gateway. The browser may run on another computer on the same network.

The Gateway uses a [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) with an SX1262. Check the board model, revision and frequency band before connecting it. Choose a radio variant and antenna that match your nodes and comply with local regulations.

<!-- figure:01 | LoRa radio, antenna and one USB data cable. Option A with Raspberry Pi, microSD card, reader, OTG adapter and power supply. Option B with a Docker host -->

The `nodes.tar.gz` archive contains firmware for the nodes. You do not need to download `lora-radio.bin` separately. The wizard uses the LoRa radio firmware image bundled with the Gateway.

Before selecting, enrolling or recovering equipment, read the printed model on the LoRa radio and the node’s LoRa base. Check the label or manufacturer’s data to confirm that each radio and antenna supports the selected band.

EU868 requires an HF LoRa radio and CN470 an LF LoRa radio. For AS923, check the regional variant and base model. If the model is illegible or the band does not match, stop until the equipment and antenna are identified.

Confirmation only means that the radio accepted the settings: it does not identify the antenna or prove the physical variant is correct. A lost link during operation does not by itself prove incompatibility.

## 2. Install ModuLinkr on Linux

To set up a new Gateway on Debian or Ubuntu, use the latest installer available for Linux. For an existing Gateway, check the release notes and update it from the web interface.

### Before you start

| Component | Requirement |
| --- | --- |
| Linux | Debian / Ubuntu · amd64 / arm64 |
| Python | 3.11+ · systemd |
| Network | Ethernet · IPv4 · TCP 443 |
| Tools | Bash · `curl` · OpenSSL 3 · `sudo` |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Use a dedicated PC running 64-bit Debian or Ubuntu (amd64 or arm64) with system Python 3.11 or later, systemd and administrator access. Make sure the PC has a stable IPv4 address, TCP port 443 is free and the distribution repositories and PyPI are reachable. Connect Ethernet before you start. The installer adds NetworkManager. Wi-Fi recovery requires an adapter that supports access point mode.

With the host powered off, attach the antenna first, then connect the LoRa radio to a USB data port. Power on the host and open a private terminal.

<!-- figure:06 | USB data cable connecting the radio to the Gateway host -->

[Connect the radio to the Gateway](#chapter-5)

### Download, verify and install the Gateway

> Download `install.sh` only from the official ModuLinkr repository on GitHub over HTTPS. It contains the public key used to verify the signature on the checksum file.

You need Internet access. In the terminal, switch to an empty directory and paste both lines together. The second command runs only if the download succeeds.

```bash
curl -fsSLO https://github.com/sloaiza86/modulinkr/releases/latest/download/install.sh &&
bash install.sh
```

The installer detects your distribution and CPU architecture. Before requesting administrator privileges, it verifies the signature and checks the package’s SHA-256 digest against the checksum file for the same release. Stop if either check fails. If both pass, APT installs the package and its dependencies.

### Advanced manual installation

Use this alternative only if you need the specific release shown below. Run just one of the two procedures.

**ModuLinkr 1.2.0**

- [modulinkr-gateway_1.2.0_amd64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_amd64.deb)
- [modulinkr-gateway_1.2.0_arm64.deb](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway_1.2.0_arm64.deb)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Important**
>
> Verify the signature on the checksum file and check the SHA-256 digest of each download before use. Stop if any check fails.

Get the catalogue’s Ed25519 public key, `update-catalog.pub`, through a trusted channel independent of the download. The node key, `firmware-release.pem`, cannot verify this list.

On the Linux host, open Bash in the directory containing the trusted key. You need curl, OpenSSL 3 or later, sha256sum and sudo. The commands detect the architecture and download the matching package, checksum list and signature. You are only asked to authorise installation through APT after the signature and package checksum have been verified.

```bash
(
  set -eu
  . /etc/os-release
  arch=$(dpkg --print-architecture)
  case "$ID:$arch" in debian:amd64|debian:arm64|ubuntu:amd64|ubuntu:arm64) ;; *) echo "$ID $arch" >&2; exit 1 ;; esac
  key="$PWD/update-catalog.pub"
  version=1.2.0
  file="modulinkr-gateway_${version}_$arch.deb"
  dir=$(mktemp -d)
  trap 'rm -rf -- "$dir"' EXIT
  cd "$dir"
  for f in SHA256SUMS SHA256SUMS.sig "$file"; do
    curl -q -fsSLO --proto '=https' "https://github.com/sloaiza86/modulinkr/releases/download/v$version/$f"
  done
  openssl pkeyutl -verify -rawin -pubin -inkey "$key" -in SHA256SUMS -sigfile SHA256SUMS.sig
  awk -v f="$file" '$2 == f {print $1 "  " f}' SHA256SUMS | sha256sum --strict -c -
  sudo apt-get update
  sudo apt-get install --no-install-recommends --no-remove --reinstall "./$file"
  sudo /usr/lib/modulinkr-gateway/install.sh
)
```

Look for `OK` next to the package name. If verification fails, stop and check the key and download source.

### Check the result and resume setup

If several ports appear, enter the path of the LoRa radio port. If no board is detected, check the antenna and USB data cable.

Once the services start, find `URL` · `TLS SHA-256` · `CODE` in the terminal. If the code expires and no setup session is active, run `sudo /usr/lib/modulinkr-gateway/install.sh --setup-code` in a private terminal without redirecting the output.

If APT installed the package but setup was interrupted, resolve the issue and run `sudo /usr/lib/modulinkr-gateway/install.sh` on the same host. Keep the installation files, keys and data. Use the viewer for subsequent updates.

### Open the setup wizard

The eight-digit code expires after 15 minutes. Open the URL ending in `/setup`. Once you have verified the certificate and unlocked the Gateway, prepare the LoRa radio before setting up the LoRa network.

> Before entering a code or credentials, compare the SHA-256 fingerprint of the Gateway certificate or its trusted authority, as applicable, with `TLS SHA-256` from the console or with an independent, trusted reference for the same Gateway.

[Verify the Gateway certificate](#chapter-7) · [Start a new installation](../setup/en.md#chapter-1) · [Restore from a backup](../setup/en.md#chapter-2)

## 3. Install ModuLinkr on Raspberry Pi

The image includes the operating system and Gateway services. Write it to a microSD card on another computer and connect the radio before powering on the Raspberry Pi.

The Gateway needs the LoRa radio to reach nodes on the LoRa network. Read the setup code on the radio display or on an HDMI monitor connected to the Raspberry Pi.

### Before you start

| Component | Requirement |
| --- | --- |
| Raspberry Pi | 5, 4, 3, Zero 2 W |
| microSD card and reader | [Raspberry Pi Imager](https://www.raspberrypi.com/software/) |
| Network | Ethernet / Wi-Fi · IPv4 |
| LoRa | Heltec WiFi LoRa 32 V3 · SX1262 |
| Monitor | HDMI. You can set up the Pi without a monitor if you configure the Raspberry Pi OS account in Imager and can verify the TLS fingerprint independently. The Zero 2 W uses mini HDMI. |

The illustrated wiring and power supply use Zero 2 W as an example. For another model, check its ports and power supply before connecting the radio. Do not assume it needs the Zero 2 W OTG adapter or PWR IN port.

For a Raspberry Pi Zero 2 W you need a microSD card, a reader for the computer, a suitable power supply for the Pi, a micro-USB to female USB-A OTG adapter and one USB-A to USB-C data cable. If a USB Ethernet adapter, keyboard or other peripherals are also needed, an OTG hub with enough ports for all devices is required instead of the simple adapter.

The Gateway uses a [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) with an SX1262. Check the board model, revision and frequency band before connecting it. Choose a radio variant and antenna that match your nodes and comply with local regulations.

Before you start, make sure you can view DHCP leases on the router or ask the network administrator for the Raspberry Pi’s IPv4 address. Have an HDMI monitor ready if you have no independent way to verify the Gateway certificate.

### Download the image

**ModuLinkr 1.2.0**

- [Image · modulinkr-gateway.img.xz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/modulinkr-gateway.img.xz)
- [Catalogue · imager.json](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/imager.json)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Important**
>
> Verify the signature on the checksum file and check the SHA-256 digest of each download before use. Stop if any check fails.

### How to verify the image

Download `SHA256SUMS` and `SHA256SUMS.sig` from the same release. Get the catalogue’s Ed25519 public key, `update-catalog.pub`, through a trusted channel independent of the download. The node key, `firmware-release.pem`, cannot verify this list.

Place the files and the key in an empty directory. Open a Linux terminal there with OpenSSL 3 or later and verify the signature on the checksum list first.

```bash
(
  set -eu
  openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub \
    -in SHA256SUMS -sigfile SHA256SUMS.sig
  for file in modulinkr-gateway.img.xz imager.json; do
    awk -v file="$file" '$2 == file { print }' SHA256SUMS | LC_ALL=C sha256sum --strict -c -
  done
)
```

Check that each file name is followed by `OK`. If the signature is invalid or a result is missing, do not extract the package or write the card.

### Write the microSD card

With Raspberry Pi Imager installed on Linux, open a terminal in the directory containing the verified files. To load the local catalogue, start Imager with this command. If you already have the verified image, you can also open Imager from the applications menu and select the local file.

```bash
rpi-imager --repo "$PWD/imager.json"
```

> **Important**
>
> Writing the image erases the selected microSD card. Save any needed data first.

1. Insert the microSD into the computer’s card reader. Open Raspberry Pi Imager and select the model you will use, for example Raspberry Pi Zero 2 W.

<!-- screen:installation-imager-device | Raspberry Pi model · Imager in English | Raspberry Pi Zero 2 W is selected in the list of four models. -->

2. Select the verified local image or **ModuLinkr Gateway** in the verified catalogue. Check the name and capacity of the microSD card.

<!-- screen:installation-imager-os | Gateway image · Imager in English | ModuLinkr Gateway is selected in the imager.json catalogue. -->

<!-- screen:installation-imager-storage | No storage device detected · Imager in English | The list is empty and the Next button is disabled. -->

3. Before writing, prepare a connection with an available, stable management IPv4 address, for example a DHCP reservation. Choose 2.4 GHz Wi-Fi or Ethernet.
   - If you’re setting up the Raspberry Pi without a monitor, use Raspberry Pi Imager to set a username and password for Raspberry Pi OS. If you can’t do this, connect a monitor and keyboard to create the account on first boot. You’ll create your ModuLinkr account later in the Gateway setup wizard.
   - If Imager offers Wi-Fi customisation for this image, enter the network name, password and country. If it does not, obtain a catalogue that supports it or prepare Ethernet before first boot.
   - For Ethernet on Zero 2 W, with the Pi powered off, connect the network cable to a compatible adapter and connect the adapter to the USB OTG hub shared with the radio. If you will need a local keyboard, connect it to the same hub before first boot.
4. Start writing, confirm erasure and wait for verification. If it fails, resolve the error before using the card.
5. If Imager has not ejected it, safely eject the card. Insert it into the powered-off Raspberry Pi in the orientation indicated by the slot.

<!-- figure:02 | Inserting the microSD card into the powered-off Raspberry Pi -->

### Connect the radio and power on the Raspberry Pi

If the antenna is already fitted, check that the connection is seated. If it is loose, centre the cable or antenna connector over the board connector and press straight down without forcing it. Do not screw it onto the board. A paddle antenna may use an adapter cable with a threaded connector at the other end. The supplied antenna may be different. Check that it is suitable for the band.

<!-- figure:03 | Enlarged view of the rotated LoRa radio showing the LoRa socket and antenna connection -->

With the Zero 2 W powered off, plug the OTG adapter or hub into the port marked USB. Connect the LoRa radio to the adapter with the USB data cable. If you use a monitor, connect it to the mini HDMI port. Leave PWR IN disconnected until the last step.

<!-- figure:04 | LoRa antenna and data cable linking the LoRa radio to the Zero 2 W OTG adapter -->

For another Raspberry Pi, check that model’s ports and power supply. With the machine off, connect the antenna and then the radio to a suitable USB data port.

1. Connect a suitable power supply to the micro USB port marked PWR IN on the Raspberry Pi Zero 2 W.
2. Plug the power supply into a power outlet. The Raspberry Pi starts when power is supplied.

<!-- figure:05 | The LoRa radio is connected to the Raspberry Pi through OTG. Connect the power supply to PWR IN and then to the power outlet -->

\* The HDMI console displays the TLS fingerprint. Once the firmware is ready, the LoRa radio displays the IP address and setup code.

### Open the setup wizard

Find the Raspberry Pi in the router’s DHCP client list. Check the IPv4 address against its reservation or the address supplied by your network administrator. From a device on the same network, open that address over HTTPS with the path `/setup`.

> The IP address helps you locate the Gateway. Before you approve a firmware installation or enter the code, check the TLS fingerprint against the HDMI console or another trusted, independent source for that Gateway. Stop if you cannot verify the fingerprint or it does not match.

[Find the setup code on Raspberry Pi](#chapter-6)

[Verify the Gateway certificate](#chapter-7) · [Start a new installation](../setup/en.md#chapter-1) · [Restore from a backup](../setup/en.md#chapter-2)

<!-- screen:installation-open-setup | Initial setup wizard with language selection -->

### If the wizard won’t open

If the Raspberry Pi does not boot, check power, that the written image is for the Raspberry Pi model, the microSD orientation and Imager verification.

If you didn’t set up a Raspberry Pi OS account in Imager, connect a monitor and keyboard to the Pi. If prompted, create the account so the Gateway can start.

If the browser cannot open the page, check the network connection of both computers and use the IPv4 address and port shown by the Gateway. If the browser warns about the certificate, verify its fingerprint. Do not accept a different identity.

[Troubleshoot installation problems](#chapter-8)

## 4. Install ModuLinkr with Docker Compose

To install from the package, use a Linux host with a stable IPv4 address, `sudo`, systemd, `python3-venv`, Docker and Docker Compose. The host needs access to package repositories and PyPI. Running the Server on the same host requires Compose 2.24.4 or later with `!override` support.

### Before you start

| Component | Requirement |
| --- | --- |
| Linux | x86_64 / aarch64 · systemd · sudo |
| Docker | Docker Engine · Docker Compose |
| Network | IPv4 · TCP 443 |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

With the host powered off, attach the antenna first, then connect the LoRa radio to a USB data port. Power on the host and open a private terminal.

<!-- figure:06 | USB data cable connecting the radio to the Gateway host -->

[Connect the radio to the Gateway](#chapter-5)

Open a terminal in the download directory on the host. Check the host architecture and Docker installation.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

### Download and verify the package

**ModuLinkr 1.2.0**

- [compose-amd64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-amd64.tar.gz)
- [compose-arm64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/compose-arm64.tar.gz)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0/SHA256SUMS.sig)

> **Important**
>
> Verify the signature on the checksum file and check the SHA-256 digest of each download before use. Stop if any check fails.

Get the catalogue’s Ed25519 public key, `update-catalog.pub`, through a trusted channel independent of the download. The node key, `firmware-release.pem`, cannot verify this list.

On the Linux host, open Bash in a new directory containing the trusted key. You need curl, OpenSSL 3 or later and sha256sum. Run the commands in order. Stop on any error.

```bash
base=https://github.com/sloaiza86/modulinkr/releases/download/v1.2.0
case "$(uname -m)" in
  x86_64) package=compose-amd64.tar.gz ;;
  aarch64) package=compose-arm64.tar.gz ;;
  *) package= ;;
esac
(
  set -eu
  test -n "$package"
  for file in SHA256SUMS SHA256SUMS.sig "$package"; do
    test ! -e "$file" && test ! -L "$file" || exit 1
    curl -fsSL --proto '=https' --proto-redir '=https' "$base/$file" -o "$file"
  done
  openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub \
    -in SHA256SUMS -sigfile SHA256SUMS.sig
  for file in "$package"; do
    awk -v file="$file" '$2 == file { print }' SHA256SUMS | LC_ALL=C sha256sum --strict -c -
  done
)
```

Check that each file name is followed by `OK`. If the signature is invalid or a result is missing, do not extract the package or write the card.

### Prepare the host and variables

```bash
tar -tvzf "$package"
ls -ld /opt
```

Inspect the listing before extracting anything. Stop if it contains links, absolute paths or `..` path components. Check that `/opt` is a real directory owned by `root`, with no group or other write access. If `/opt/modulinkr-compose` already exists, do not reuse or overwrite it. Stop on any error.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf "$package" \
  -C /opt/modulinkr-compose &&
sudo find /opt/modulinkr-compose \( ! -user root -o -perm /022 \
  -o ! \( -type f -o -type d \) -o \( -type f -links +1 \) \) -print
```

The `find` command should print nothing. All files and directories must be owned by `root`, with no links and no group or other write access. Once these checks pass, make the Server installation files readable.

```bash
sudo chmod 0755 /opt/modulinkr-compose /opt/modulinkr-compose/deploy \
  /opt/modulinkr-compose/deploy/gateway /opt/modulinkr-compose/install-material &&
sudo chmod 0644 /opt/modulinkr-compose/install-material/server-install.tar.gz \
  /opt/modulinkr-compose/install-material/server-install.sig
```

Keep `server-image` alongside `images.tar`. Before loading both images, check whether you need to preserve any local images with the same tags. If preparing a separate host for the Server, stop after loading the images.

```bash
sudo docker image load -i /opt/modulinkr-compose/images.tar
```

On the Gateway host, switch to the Compose directory. Create `.env` only if it does not exist. It must be owned by `root` with mode `0600`.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
test ! -e .env && test ! -L .env &&
sudo install -o root -g root -m 0600 /dev/null .env
```

In the Linux host terminal, run the following query. Use the radio’s stable link if one exists.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

If the directory does not exist or has no link for the radio, run this second query on the same Linux host.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

In both outputs, the first column is the path and the second is the group number. A serial port may belong to another device. Identify the radio with certainty and stop configuration if you cannot. The tty path can change after reconnection, so check it again.

Use `sudoedit .env` to complete the configuration. Keep passwords out of this file. Set `MODULINKR_RADIO_DEVICE` to the actual radio path and `MODULINKR_RADIO_GROUP` to the numeric group ID.

Add the following line so the Gateway can locate the Server package and verify its signature.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

Write one assignment per line in `.env`. For example, `MODULINKR_WEB_PORT=8443` sets external port 8443.

Set `MODULINKR_SETUP_ORIGIN` to one HTTPS origin using the host’s stable IPv4 address, without `/setup`. The default external port is 443. If using another port, set it in `MODULINKR_WEB_PORT` and include it in the origin. The web service uses 8443 inside the container. Reserve the IPv4 address on the network.

Preserve `gateway-data`, `gateway-web` and `gateway-connections`, which hold data, web state and connections. Do not delete them to restart. The wizard installs the Server later in its own project. If the Gateway and Server use Docker on the same host, enter that same IPv4 address for the Server in the wizard. Only if you use an additional name for that host, declare it in `MODULINKR_COHOSTED_SERVER_HOST`.

### Start and check

Save `.env` and validate the configuration in the same directory. If the first command fails, fix the error before starting the services.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  config --quiet &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  up -d --no-build --pull never --wait
```

With the services running, enable Gateway updates on the host. The installer adds `compose.updates.yml` and restarts the Gateway container. Check that the update service is running.

```bash
sudo python3 -I /opt/modulinkr-compose/deploy/install_compose_updates.py gateway \
  --compose-file /opt/modulinkr-compose/deploy/gateway/compose.yml \
  --compose-file /opt/modulinkr-compose/deploy/gateway/compose.usb.yml \
  --compose-file /opt/modulinkr-compose/deploy/gateway/compose.installation.yml \
  --env-file /opt/modulinkr-compose/deploy/gateway/.env
```

```bash
sudo systemctl is-active modulinkr-compose-updates-gateway.service
```

If the service status is not `active`, resolve the issue before continuing. Include `-f compose.updates.yml` in all subsequent Compose commands.

```bash
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml ps
```

Check that `communications` is running. A healthy web service alone does not prove radio communication. If `communications` does not start or the radio is missing, check the cable, device path and group before retrying.

In the same terminal and directory, using the same configuration, obtain the URL, fingerprint and code. Do not share the output.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

The output shows `URL` ending in `/setup`, `TLS SHA-256` and `CODE`. Compare the certificate fingerprint presented to the browser with `TLS SHA-256` before entering the code. The code expires after 15 minutes. If it expires or is invalidated without an active session, run the command again for a current code.

In the Vega Clara example, the Linux host runs the Gateway and the radio stays connected to it. The expected result is a wizard accessible at the displayed URL. If it does not open, check Compose status, the USB device and the network before trying again. After you unlock the Gateway, the wizard checks the LoRa radio through the USB port mapped to the container.

### Open the setup wizard

The eight-digit code expires after 15 minutes. Open the URL ending in `/setup`. Once you have verified the certificate and unlocked the Gateway, prepare the LoRa radio before setting up the LoRa network.

> Before entering a code or credentials, compare the SHA-256 fingerprint of the Gateway certificate or its trusted authority, as applicable, with `TLS SHA-256` from the console or with an independent, trusted reference for the same Gateway.

[Verify the Gateway certificate](#chapter-7) · [Start a new installation](../setup/en.md#chapter-1) · [Restore from a backup](../setup/en.md#chapter-2)

## 5. Connect the radio to the Gateway

With the computer and radio unpowered, check the LoRa antenna on the [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). On the stated revision, the small LoRa IPEX/U.FL connector is toward the end opposite the USB-C port. Check the markings on your board. The metal spring on the board is the Wi-Fi and Bluetooth antenna, not the LoRa connector.

Before selecting, enrolling or recovering equipment, read the printed model on the LoRa radio and the node’s LoRa base. Check the label or manufacturer’s data to confirm that each radio and antenna supports the selected band.

EU868 requires an HF LoRa radio and CN470 an LF LoRa radio. For AS923, check the regional variant and base model. If the model is illegible or the band does not match, stop until the equipment and antenna are identified.

If the antenna is already fitted, check that the connection is seated. If it is loose, centre the cable or antenna connector over the board connector and press straight down without forcing it. Do not screw it onto the board. A paddle antenna may use an adapter cable with a threaded connector at the other end. The supplied antenna may be different. Check that it is suitable for the band.

<!-- figure:03 | Enlarged view of the rotated LoRa radio showing the LoRa socket and antenna connection -->

For native Linux, connect the radio to the PC. For Docker Compose, connect it to the host.

Use a single data cable in either case. The LoRa radio end is USB-C. The host end can be USB-A or USB-C depending on its port, so use either a USB-A to USB-C or a USB-C to USB-C cable.

<!-- figure:06 | USB data cable connecting the radio to the Gateway host -->

With the Zero 2 W powered off, plug the OTG adapter or hub into the port marked USB. Connect the LoRa radio to the adapter with the USB data cable. If you use a monitor, connect it to the mini HDMI port. Leave PWR IN disconnected until the last step.

<!-- figure:04 | LoRa antenna and data cable linking the LoRa radio to the Zero 2 W OTG adapter -->

For another Raspberry Pi, check that model’s ports and power supply. With the machine off, connect the antenna and then the radio to a suitable USB data port. Prepare the power supply and display according to the manufacturer’s documentation before switching on.

[Install ModuLinkr on Raspberry Pi](#chapter-3) · [Install ModuLinkr on Linux](#chapter-2) · [Install ModuLinkr with Docker Compose](#chapter-4)

## 6. Find the setup code on Raspberry Pi

Read the IP address and setup code on the LoRa radio display. The Raspberry Pi’s HDMI console also shows both values and the TLS fingerprint. You need the radio for LoRa communication whichever display you use.

Find the Raspberry Pi in the router’s DHCP client list. Check the IPv4 address against its reservation or the address supplied by your network administrator. From a device on the same network, open that address over HTTPS with the path `/setup`.

> The IP address helps you locate the Gateway. Before you approve a firmware installation or enter the code, check the TLS fingerprint against the HDMI console or another trusted, independent source for that Gateway. Stop if you cannot verify the fingerprint or it does not match.

### Raspberry Pi · If the LoRa radio does not display a code

If you can see the code, keep the installed firmware. If the radio is new or its display is blank, you can prepare it before entering the code. This option is only available during initial setup with the Raspberry Pi image.

> Installing firmware overwrites the board’s contents. Stop if you cannot identify both the model and the USB port.

<!-- screen:setup-first-radio | Model and firmware replacement confirmation before unlocking the Gateway | I confirm this is a Heltec WiFi LoRa 32 V3 and authorize replacing its firmware · Confirm and continue -->

1. On the setup code screen, select **Prepare the LoRa radio**. Check that the board is marked **Heltec WiFi LoRa 32 V3**.
2. Select **I confirm this is a Heltec WiFi LoRa 32 V3 and authorize replacing its firmware**, then select **Confirm and continue**. Leave the antenna connected.
3. Wait for the prompt. From that moment, you have 90 seconds in total to disconnect the radio from the Raspberry Pi and reconnect the same board to the same USB port.
4. Wait while the Gateway checks the port and compatibility. Keep the USB cable and power connected while the Gateway installs the bundled firmware. After the radio restarts, read the current code on its display.

If more than one device matches, the board has changed or confirmation fails, check the connection before trying again. You can still read the code over HDMI.

### Enter the setup code

The eight-digit code expires after 15 minutes. Enter the code in **Setup code** and select **Unlock Gateway**.

After you verify the code, the Gateway performs its usual LoRa radio checks on Raspberry Pi, Linux and Docker Compose.

### Renew the setup code

On Raspberry Pi, if the code has expired or been invalidated and no setup session is active, you need administrative access to the Pi to renew it. Use a terminal with `sudo`, through an existing remote session or an HDMI display and a local keyboard on a suitable port. On Zero 2 W, use the OTG hub shared with the radio. Run this command. The service output appears on the HDMI console, not in the remote session. The OLED may show the code again if the radio is connected.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

[Verify the Gateway certificate](#chapter-7)

## 7. Verify the Gateway certificate

The eight-digit code expires after 15 minutes. Open the URL ending in `/setup`. Once you have verified the certificate and unlocked the Gateway, prepare the LoRa radio before setting up the LoRa network.

Before entering a code or credentials, compare the SHA-256 fingerprint of the Gateway certificate or its trusted authority, as applicable, with `TLS SHA-256` from the console or with an independent, trusted reference for the same Gateway.

The `TLS SHA-256` value may correspond to a certificate authority. In that case, also check that the Gateway certificate has a valid chain to that authority and covers the access address.

> If you cannot verify the above, lack a trusted reference or the fingerprint does not match, stop. If they match, proceed to language selection.

<!-- screen:installation-open-setup | Initial setup wizard with language selection -->

[Start a new installation](../setup/en.md#chapter-1) · [Restore from a backup](../setup/en.md#chapter-2)

## 8. Troubleshoot installation problems

### If the wizard won’t open

If the Raspberry Pi does not boot, check power, that the written image is for the Raspberry Pi model, the microSD orientation and Imager verification.

If you didn’t set up a Raspberry Pi OS account in Imager, connect a monitor and keyboard to the Pi. If prompted, create the account so the Gateway can start.

If the browser cannot open the page, check the network connection of both computers and use the IPv4 address and port shown by the Gateway. If the browser warns about the certificate, verify its fingerprint. Do not accept a different identity.

[Verify the Gateway certificate](#chapter-7) · [Find the setup code on Raspberry Pi](#chapter-6)

### The radio is missing or a service won’t start

If the radio is missing, check the antenna and USB data cable. On Raspberry Pi, check that the radio is connected to the USB data port and, if using an OTG adapter or hub, inspect its connection. If you use Docker Compose, also check the device assignment, group and communications service. If a service fails to start, inspect its Compose status and correct the reported requirement. Do not delete volumes to fix startup.

[Connect the radio to the Gateway](#chapter-5) · [Install ModuLinkr with Docker Compose](#chapter-4)
