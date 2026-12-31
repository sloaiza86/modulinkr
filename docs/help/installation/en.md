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

<!-- figure:01 | Heltec, antenna and one USB data cable. Option A with Raspberry Pi, microSD card, reader, OTG adapter and power supply. Option B with a Docker host -->

The `nodes.tar.gz` archive contains firmware for the nodes. You do not need to download `lora-radio.bin` separately. The wizard uses the Heltec firmware image bundled with the Gateway.

Before selecting, enrolling or recovering equipment, read the printed model on the Heltec V3 and the node’s LoRa base. Check the label or manufacturer’s data to confirm that each radio and antenna supports the selected band.

EU868 requires a Heltec HF and CN470 a Heltec LF. For AS923, check the regional variant and base model. If the model is illegible or the band does not match, stop until the equipment and antenna are identified.

Confirmation only means that the radio accepted the settings: it does not identify the antenna or prove the physical variant is correct. A lost link during operation does not by itself prove incompatibility.

## 2. Install ModuLinkr on Linux

Use this procedure for a new installation. If the Gateway already has a ModuLinkr identity, use the update procedure to preserve it.

### Before you start

| Component | Requirement |
| --- | --- |
| Linux | Debian / Ubuntu · amd64 / arm64 |
| Python | 3.11+ · systemd |
| Network | Ethernet · IPv4 · TCP 443 |
| LoRa | Heltec WiFi LoRa 32 V3 · USB |

Use a dedicated PC running 64-bit Debian or Ubuntu (amd64 or arm64) with system Python 3.11 or later, systemd and administrator access. Make sure the PC has a stable IPv4 address, TCP port 443 is free and the distribution repositories and PyPI are reachable. Connect Ethernet before you start. The installer adds NetworkManager. Wi-Fi recovery requires an adapter that supports access point mode.

With the host powered off, attach the antenna first, then connect the Heltec to a USB data port. Power on the host and open a private terminal.

<!-- figure:06 | USB data cable connecting the radio to the Gateway host -->

[Connect the radio to the Gateway](#chapter-5)

### Download and verify the package

**ModuLinkr 1.0.0**

- [gateway-linux.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/gateway-linux.tar.gz)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS.sig)

> **Important**
>
> Verify the signature on the checksum file and check the SHA-256 digest of each download before use. Stop if any check fails.

Get the catalogue’s Ed25519 public key, `update-catalog.pub`, through a trusted channel independent of the download. The node key, `firmware-release.pem`, cannot verify this list.

On the Linux host, open Bash in a new directory containing the trusted key. You need curl, OpenSSL 3 or later and sha256sum. Run the commands in order. Stop on any error.

```bash
base=https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0
package=gateway-linux.tar.gz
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

### Install the Gateway

In the same terminal, extract the package into a new directory and start the installer.

```bash
mkdir gateway-linux &&
tar -xzf gateway-linux.tar.gz -C gateway-linux &&
cd gateway-linux &&
sudo bash ./install.sh
```

If the installer lists several ports, identify the Heltec port. Run the command again with `--radio` followed by the port path. Use the persistent link under `/dev/serial/by-id/` if available. If no ports appear, check the data cable and USB connection.

### Check the installation

Once the services pass their checks, the terminal displays `URL`, `TLS SHA-256` and `CODE`. The code expires after 15 minutes. If you need the code and no setup session is active, run `sudo bash ./install.sh --setup-code` in the same directory without redirecting the output. If a session is open, continue there.

If the initial installation stops partway through, fix the problem and rerun the command with the same verified package. If the contents have changed, extract it again into an empty directory. Keep `/var/lib/modulinkr-native.pending`, the keys and the data intact. The installer will not overwrite an existing Gateway identity.

### Open the setup wizard

The eight-digit code expires after 15 minutes. Open the URL ending in `/setup`. Once you have verified the certificate and unlocked the Gateway, prepare the Heltec before setting up the LoRa network.

> Before entering a code or credentials, compare the SHA-256 fingerprint of the Gateway certificate or its trusted authority, as applicable, with `TLS SHA-256` from the console or with an independent, trusted reference for the same Gateway.

[Verify the Gateway certificate](#chapter-7) · [Start a new installation](../setup/en.md#chapter-1) · [Restore from a backup](../setup/en.md#chapter-2)

## 3. Install ModuLinkr on Raspberry Pi

The image includes the operating system and Gateway services. Write it to a microSD card on another computer and connect the radio before powering on the Raspberry Pi.

### Before you start

| Component | Requirement |
| --- | --- |
| Raspberry Pi | 5, 4, 3, Zero 2 W |
| microSD card and reader | [Raspberry Pi Imager](https://www.raspberrypi.com/software/) |
| Network | Ethernet / Wi-Fi · IPv4 |
| LoRa | Heltec WiFi LoRa 32 V3 · SX1262 |
| Display | HDMI · Zero 2 W (mini HDMI) |

The illustrated wiring and power supply use Zero 2 W as an example. For another model, check its ports and power supply before connecting the radio. Do not assume it needs the Zero 2 W OTG adapter or PWR IN port.

For a Raspberry Pi Zero 2 W you need a microSD card, a reader for the computer, a suitable power supply for the Pi, a micro-USB to female USB-A OTG adapter and one USB-A to USB-C data cable. If a USB Ethernet adapter, keyboard or other peripherals are also needed, an OTG hub with enough ports for all devices is required instead of the simple adapter.

The Gateway uses a [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) with an SX1262. Check the board model, revision and frequency band before connecting it. Choose a radio variant and antenna that match your nodes and comply with local regulations.

If the Heltec already runs ModuLinkr firmware, its built-in display may show the address and setup code. If it stays blank, use the HDMI monitor. The console also shows the TLS fingerprint.

### Download the image

**ModuLinkr 1.0.0**

- [Image · modulinkr-gateway.img.xz](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/modulinkr-gateway.img.xz)
- [Catalogue · imager.json](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/imager.json)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS.sig)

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
   - If Imager offers Wi-Fi customisation for this image, enter the network name, password and country. If it does not, obtain a catalogue that supports it or prepare Ethernet before first boot.
   - For Ethernet on Zero 2 W, with the Pi powered off, connect the network cable to a compatible adapter and connect the adapter to the USB OTG hub shared with the radio. If you will need a local keyboard, connect it to the same hub before first boot.
4. Start writing, confirm erasure and wait for verification. If it fails, resolve the error before using the card.
5. If Imager has not ejected it, safely eject the card. Insert it into the powered-off Raspberry Pi in the orientation indicated by the slot.

<!-- figure:02 | Inserting the microSD card into the powered-off Raspberry Pi -->

### Connect the radio and power on the Raspberry Pi

If the antenna is already fitted, check that the connection is seated. If it is loose, centre the cable or antenna connector over the board connector and press straight down without forcing it. Do not screw it onto the board. A paddle antenna may use an adapter cable with a threaded connector at the other end. The supplied antenna may be different. Check that it is suitable for the band.

<!-- figure:03 | Enlarged view of the rotated Heltec showing the LoRa socket and antenna connection -->

With the Zero 2 W powered off, plug the OTG adapter or hub into the port marked USB. Connect the Heltec to the adapter with the USB data cable. Connect the monitor to the mini HDMI port. Leave PWR IN disconnected until the last step.

<!-- figure:04 | LoRa antenna and data cable linking the Heltec to the Zero 2 W OTG adapter -->

For another Raspberry Pi, check that model’s ports and power supply. With the machine off, connect the antenna and then the radio to a suitable USB data port. Prepare the power supply and display according to the manufacturer’s documentation before switching on.

1. Connect a suitable power supply to the micro USB port marked PWR IN on the Raspberry Pi Zero 2 W.
2. Plug the power supply into a power outlet. The Raspberry Pi starts when power is supplied.

<!-- figure:05 | The Heltec is connected to the Raspberry Pi through OTG. Connect the power supply to PWR IN and then to the power outlet. An HDMI display is optional if you can verify the TLS fingerprint through another independent and trusted channel -->

\* If the Heltec already runs ModuLinkr firmware, its built-in display may show the address and setup code. If it stays blank, use the HDMI monitor. The console also shows the TLS fingerprint.

[Find the setup code on Raspberry Pi](#chapter-6)

### Open the setup wizard

The eight-digit code expires after 15 minutes. Open the URL ending in `/setup`. Once you have verified the certificate and unlocked the Gateway, prepare the Heltec before setting up the LoRa network.

> Before entering a code or credentials, compare the SHA-256 fingerprint of the Gateway certificate or its trusted authority, as applicable, with `TLS SHA-256` from the console or with an independent, trusted reference for the same Gateway.

[Verify the Gateway certificate](#chapter-7) · [Start a new installation](../setup/en.md#chapter-1) · [Restore from a backup](../setup/en.md#chapter-2)

<!-- screen:installation-open-setup | Initial setup wizard with language selection -->

### If the wizard won’t open

If the Raspberry Pi does not boot, check power, that the written image is for the Raspberry Pi model, the microSD orientation and Imager verification. If the browser cannot open the page, check the network connection of both computers and use the IPv4 address and port shown by the Gateway. If the browser warns about the certificate, verify its fingerprint. Do not accept a different identity.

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

With the host powered off, attach the antenna first, then connect the Heltec to a USB data port. Power on the host and open a private terminal.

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

**ModuLinkr 1.0.0**

- [compose-amd64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/compose-amd64.tar.gz)
- [compose-arm64.tar.gz](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/compose-arm64.tar.gz)
- [SHA256SUMS](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS) · [SHA256SUMS.sig](https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0/SHA256SUMS.sig)

> **Important**
>
> Verify the signature on the checksum file and check the SHA-256 digest of each download before use. Stop if any check fails.

Get the catalogue’s Ed25519 public key, `update-catalog.pub`, through a trusted channel independent of the download. The node key, `firmware-release.pem`, cannot verify this list.

On the Linux host, open Bash in a new directory containing the trusted key. You need curl, OpenSSL 3 or later and sha256sum. Run the commands in order. Stop on any error.

```bash
base=https://github.com/sloaiza86/modulinkr/releases/download/v1.0.0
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

In the Vega Clara example, the Linux host runs the Gateway and the radio stays connected to it. The expected result is a wizard accessible at the displayed URL. If it does not open, check Compose status, the USB device and the network before trying again. After you unlock the Gateway, the wizard checks the Heltec through the USB port mapped to the container.

### Open the setup wizard

The eight-digit code expires after 15 minutes. Open the URL ending in `/setup`. Once you have verified the certificate and unlocked the Gateway, prepare the Heltec before setting up the LoRa network.

> Before entering a code or credentials, compare the SHA-256 fingerprint of the Gateway certificate or its trusted authority, as applicable, with `TLS SHA-256` from the console or with an independent, trusted reference for the same Gateway.

[Verify the Gateway certificate](#chapter-7) · [Start a new installation](../setup/en.md#chapter-1) · [Restore from a backup](../setup/en.md#chapter-2)

## 5. Connect the radio to the Gateway

With the computer and radio unpowered, check the LoRa antenna on the [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). On the stated revision, the small LoRa IPEX/U.FL connector is toward the end opposite the USB-C port. Check the markings on your board. The metal spring on the board is the Wi-Fi and Bluetooth antenna, not the LoRa connector.

Before selecting, enrolling or recovering equipment, read the printed model on the Heltec V3 and the node’s LoRa base. Check the label or manufacturer’s data to confirm that each radio and antenna supports the selected band.

EU868 requires a Heltec HF and CN470 a Heltec LF. For AS923, check the regional variant and base model. If the model is illegible or the band does not match, stop until the equipment and antenna are identified.

If the antenna is already fitted, check that the connection is seated. If it is loose, centre the cable or antenna connector over the board connector and press straight down without forcing it. Do not screw it onto the board. A paddle antenna may use an adapter cable with a threaded connector at the other end. The supplied antenna may be different. Check that it is suitable for the band.

<!-- figure:03 | Enlarged view of the rotated Heltec showing the LoRa socket and antenna connection -->

For native Linux, connect the radio to the PC. For Docker Compose, connect it to the host.

Use a single data cable in either case. The Heltec end is USB-C. The host end can be USB-A or USB-C depending on its port, so use either a USB-A to USB-C or a USB-C to USB-C cable.

<!-- figure:06 | USB data cable connecting the radio to the Gateway host -->

With the Zero 2 W powered off, plug the OTG adapter or hub into the port marked USB. Connect the Heltec to the adapter with the USB data cable. Connect the monitor to the mini HDMI port. Leave PWR IN disconnected until the last step.

<!-- figure:04 | LoRa antenna and data cable linking the Heltec to the Zero 2 W OTG adapter -->

For another Raspberry Pi, check that model’s ports and power supply. With the machine off, connect the antenna and then the radio to a suitable USB data port. Prepare the power supply and display according to the manufacturer’s documentation before switching on.

[Install ModuLinkr on Raspberry Pi](#chapter-3) · [Install ModuLinkr on Linux](#chapter-2) · [Install ModuLinkr with Docker Compose](#chapter-4)

## 6. Find the setup code on Raspberry Pi

If the Heltec already runs ModuLinkr firmware, its built-in display may show the address and setup code. If it stays blank, use the HDMI monitor. The console also shows the TLS fingerprint.

The eight-digit code expires after 15 minutes. Open the URL ending in `/setup`. Once you have verified the certificate and unlocked the Gateway, prepare the Heltec before setting up the LoRa network.

### Find the setup code

On Raspberry Pi, if the code has expired or been invalidated and no setup session is active, you need administrative access to the Pi to renew it. Use a terminal with `sudo`, through an existing remote session or an HDMI display and a local keyboard on a suitable port. On Zero 2 W, use the OTG hub shared with the radio. Run this command. The service output appears on the HDMI console, not in the remote session. The OLED may show the code again if the radio is connected.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

[Verify the Gateway certificate](#chapter-7)

## 7. Verify the Gateway certificate

The eight-digit code expires after 15 minutes. Open the URL ending in `/setup`. Once you have verified the certificate and unlocked the Gateway, prepare the Heltec before setting up the LoRa network.

Before entering a code or credentials, compare the SHA-256 fingerprint of the Gateway certificate or its trusted authority, as applicable, with `TLS SHA-256` from the console or with an independent, trusted reference for the same Gateway.

The `TLS SHA-256` value may correspond to a certificate authority. In that case, also check that the Gateway certificate has a valid chain to that authority and covers the access address.

> If you cannot verify the above, lack a trusted reference or the fingerprint does not match, stop. If they match, proceed to language selection.

<!-- screen:installation-open-setup | Initial setup wizard with language selection -->

[Start a new installation](../setup/en.md#chapter-1) · [Restore from a backup](../setup/en.md#chapter-2)

## 8. Troubleshoot installation problems

### If the wizard won’t open

If the Raspberry Pi does not boot, check power, that the written image is for the Raspberry Pi model, the microSD orientation and Imager verification. If the browser cannot open the page, check the network connection of both computers and use the IPv4 address and port shown by the Gateway. If the browser warns about the certificate, verify its fingerprint. Do not accept a different identity.

[Verify the Gateway certificate](#chapter-7) · [Find the setup code on Raspberry Pi](#chapter-6)

### The radio is missing or a service won’t start

If the radio is missing, check the antenna and USB data cable. On Raspberry Pi, check that the radio is connected to the USB data port and, if using an OTG adapter or hub, inspect its connection. If you use Docker Compose, also check the device assignment, group and communications service. If a service fails to start, inspect its Compose status and correct the reported requirement. Do not delete volumes to fix startup.

[Connect the radio to the Gateway](#chapter-5) · [Install ModuLinkr with Docker Compose](#chapter-4)
