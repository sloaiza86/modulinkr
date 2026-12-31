# Installing the ModuLinkr Gateway

Set up the Gateway on a Raspberry Pi, directly on a Linux PC or with Docker Compose, then open the setup wizard.

## 1. Check the requirements

Prepare the computer, a compatible LoRa radio and its antenna. Check that you have network access.

For a Raspberry Pi Zero 2 W you need a microSD card, a reader for the computer, a suitable power supply for the Pi, a micro-USB to female USB-A OTG adapter and one USB-A to USB-C data cable. If a USB Ethernet adapter, keyboard or other peripherals are also needed, an OTG hub with enough ports for all devices is required instead of the simple adapter.

A container installation needs a host with Docker and Docker Compose, suitable power for the host, terminal access, access to the USB device and a suitable USB data cable for the radio.

If the Heltec OLED doesn’t show the setup code, you’ll need an HDMI display to read it on the Raspberry Pi console. Have one ready if the radio isn’t running ModuLinkr firmware yet. For the Zero 2 W, use a mini HDMI to HDMI cable or adapter. You also need the console if you have no other trusted, independent source for the Gateway’s TLS fingerprint.

Installation images and packages are not yet available for public download. Once they are published, go to [ModuLinkr releases](https://github.com/sloaiza86/modulinkr/releases) and select the file for your hardware.

- Linux PC · `gateway-linux.tar.gz`
- Raspberry Pi · `modulinkr-gateway.img.xz`, `imager.json`
- Docker Compose on Linux · `compose-amd64.tar.gz`, `compose-arm64.tar.gz`. Choose the archive that matches the host architecture.

The `nodes.tar.gz` archive contains firmware for the nodes. You do not need to download `lora-radio.bin` separately. The wizard uses the Heltec firmware image bundled with the Gateway.

**Verify the files before use**

Download `SHA256SUMS` and `SHA256SUMS.sig` from the same release. Get the catalogue’s Ed25519 public key, `update-catalog.pub`, through a trusted channel independent of the download. The node key, `firmware-release.pem`, cannot verify this list.

Place the files and the key in an empty directory. Open a Linux terminal there with OpenSSL 3 or later and verify the signature on the checksum list first.

```bash
openssl pkeyutl -verify -rawin -pubin -inkey update-catalog.pub \
  -in SHA256SUMS -sigfile SHA256SUMS.sig
```

Proceed only if OpenSSL confirms the signature is valid. Then check each downloaded file against its entry. This example checks the Linux package.

```bash
entry=$(awk '$2 == "gateway-linux.tar.gz"' SHA256SUMS)
test -n "$entry" && printf '%s\n' "$entry" | LC_ALL=C sha256sum -c -
```

Replace `gateway-linux.tar.gz` with the exact filename for each check. For Raspberry Pi, check the image and the catalogue separately. Look for the filename followed by `OK`. Stop if the key, signature or entry is missing, the command prints nothing or any check fails. Do not extract or use the file.

The Gateway uses a [Heltec WiFi LoRa 32 V3](https://docs.heltec.org/en/node/esp32/wifi_lora_32/hardware_update_log.html) with an SX1262. Check the board model, revision and frequency band before connecting it. Choose a radio variant and antenna that match your nodes and comply with local regulations.

<!-- figure:01 | Heltec, antenna and one USB data cable. Option A with Raspberry Pi, microSD card, reader, OTG adapter and power supply. Option B with a Docker host -->

Before selecting, enrolling or recovering equipment, read the printed model on the Heltec V3 and the node’s LoRa base. Check the label or manufacturer’s data to confirm that each radio and antenna supports the selected band.

EU868 requires a Heltec HF and CN470 a Heltec LF. For AS923, check the regional variant and base model. If the model is illegible or the band does not match, stop until the equipment and antenna are identified.

Confirmation only means that the radio accepted the settings: it does not identify the antenna or prove the physical variant is correct. A lost link during operation does not by itself prove incompatibility.

The Imager catalogue lists Raspberry Pi 5, Pi 4, Pi 3 and Zero 2 W. A catalogue listing does not establish physical testing of every model. The illustrated wiring and power supply use Zero 2 W as an example. For another model, check its ports and power supply before connecting the radio. Do not assume it needs the Zero 2 W OTG adapter or PWR IN port.

## 2. Choose a Gateway installation

For Raspberry Pi, prepare the card in chapter 3, connect the radio with power disconnected as described in chapter 5, then continue with chapter 6. For a container, follow chapter 4, which includes the radio connection, then chapter 6. Chapter 5 gives more physical connection details. Always connect the antenna before powering the radio.

The radio remains connected to the Gateway. The browser may run on another computer on the same network.

Choose the image if you will dedicate a Raspberry Pi to the Gateway and can erase the microSD. Choose Compose if you already have a Linux host with Docker and prefer to run the Gateway in containers. To run the services directly on a dedicated PC, follow the steps below.

### Install the Gateway on a Linux PC

Use a dedicated PC running 64-bit Debian or Ubuntu (amd64 or arm64) with system Python 3.11 or later, systemd and administrator access. Make sure the PC has a stable IPv4 address, TCP port 443 is free and the distribution repositories and PyPI are reachable. Connect Ethernet before you start. The installer adds NetworkManager. Wi-Fi recovery requires an adapter that supports access point mode.

Use this procedure for a fresh installation only. For Raspberry Pi, use the image in chapter 3. If the PC already runs a configured Gateway, use the update procedure to preserve its data and identity.

1. Use `gateway-linux.tar.gz` to link an existing Server or install a new one from the wizard. The package includes the signed Server installer.
2. Before extracting the package, verify the signature on `SHA256SUMS` and check the package against its entry as described in chapter 1. The internal file list only detects changes after extraction.
3. With the PC off, attach the antenna to the Heltec first, then connect the radio to the PC with a USB data cable (chapter 5, figure 06). Turn on the PC. The wizard checks the Heltec after you unlock the Gateway.
4. Extract the package into an empty directory you control. Open a private terminal in that directory on the PC and run the installer.

```bash
sudo bash ./install.sh
```

If the installer lists several ports, identify the Heltec port. Run the command again with `--radio` followed by the port path. Use the persistent link under `/dev/serial/by-id/` if available. If no ports appear, check the data cable and USB connection.

Once the services pass their checks, the terminal displays `URL`, `TLS SHA-256` and `CODE`. The code expires after 15 minutes. If you need the code and no setup session is active, run `sudo bash ./install.sh --setup-code` in the same directory without redirecting the output. If a session is open, continue there.

Follow chapter 7 to verify the certificate before entering the code. In the wizard, check the Gateway identity, prepare the Heltec, confirm the band and link the Server. With a configured node, check that the Gateway receives frames and readings reach the Server.

If the initial installation stops partway through, fix the problem and rerun the command with the same verified package. If the contents have changed, extract it again into an empty directory. Keep `/var/lib/modulinkr-native.pending`, the keys and the data intact. The installer will not overwrite an existing Gateway identity.

## 3. Prepare the Raspberry Pi

Writing the image erases the selected microSD card. Save any needed data first.

1. Insert the microSD into the computer’s card reader. Open Raspberry Pi Imager and select the model you will use, for example Raspberry Pi Zero 2 W.
2. Verify `modulinkr-gateway.img.xz` and `imager.json` as described in chapter 1. In Imager, choose the verified local image or select **ModuLinkr Gateway** in the verified catalogue. Select the microSD card by name and capacity.
3. Before writing, prepare a connection with an available, stable management IPv4 address, for example a DHCP reservation. Choose 2.4 GHz Wi-Fi or Ethernet.
   - If Imager offers Wi-Fi customisation for this image, enter the network name, password and country. If it does not, obtain a catalogue that supports it or prepare Ethernet before first boot.
   - For Ethernet on Zero 2 W, with the Pi powered off, connect the network cable to a compatible adapter and connect the adapter to the USB OTG hub shared with the radio. If you will need a local keyboard, connect it to the same hub before first boot.
4. Start writing, confirm erasure and wait for verification. If it fails, resolve the error before using the card.
5. If Imager has not ejected it, safely eject the card. Insert it into the powered-off Raspberry Pi in the orientation indicated by the slot.

<!-- figure:02 | Inserting the microSD card into the powered-off Raspberry Pi -->

With the Raspberry Pi still off, connect the hardware in chapter 5 and then power it on in chapter 6.

A verified write prepares the card but does not yet start the Gateway. After connecting the radio and powering the Pi, check that the wizard opens as described in chapter 7. If writing the card fails, check the model and storage medium before powering on.

## 4. Deploy the Gateway in a container

To install from the package, use a Linux host with a stable IPv4 address, `sudo`, systemd, `python3-venv`, Docker and Docker Compose. The host needs access to package repositories and PyPI. Running the Server on the same host requires Compose 2.24.4 or later with `!override` support.

**Building from source.** Follow `docs/development/build.md` to prepare the full source tree and use `--build`. The YAML files in the package are insufficient for a build. The steps below use prebuilt images.

### Prepare the host and variables

1. With the host and radio unpowered, check the LoRa antenna and connect the USB data cable as described in chapter 5, figure 06.

2. Open a terminal in the download directory on the host. Check the host architecture and Docker installation.

```bash
uname -m
sudo docker --version
sudo docker compose version
sudo docker info
```

Choose only `compose-amd64.tar.gz` for `x86_64` or `compose-arm64.tar.gz` for `aarch64`. Verify the signature and checksum as described in chapter 1. The example uses amd64. For arm64, change the filename in both `tar` commands.

```bash
tar -tvzf compose-amd64.tar.gz
ls -ld /opt
```

Inspect the listing before extracting anything. Stop if it contains links, absolute paths or `..` path components. Check that `/opt` is a real directory owned by `root`, with no group or other write access. If `/opt/modulinkr-compose` already exists, do not reuse or overwrite it. Stop on any error.

```bash
sudo mkdir -m 0755 /opt/modulinkr-compose &&
sudo tar --no-same-owner --no-same-permissions -xzf compose-amd64.tar.gz \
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

3. In the Linux host terminal, run the following query. Use the radio’s stable link if one exists.

```bash
find /dev/serial/by-id -maxdepth 1 -type l -exec stat -Lc '%n %g' {} \;
```

If the directory does not exist or has no link for the radio, run this second query on the same Linux host.

```bash
find /dev -maxdepth 1 -type c \( -name 'ttyUSB*' -o -name 'ttyACM*' \) \
  -exec stat -Lc '%n %g' {} \;
```

In both outputs, the first column is the path and the second is the group number. A serial port may belong to another device. Identify the radio with certainty and stop configuration if you cannot. The tty path can change after reconnection, so check it again.

4. Use `sudoedit .env` to complete the configuration. Keep passwords out of this file. Set `MODULINKR_RADIO_DEVICE` to the actual radio path and `MODULINKR_RADIO_GROUP` to the numeric group ID.

Add the following line so the Gateway can locate the Server package and verify its signature.

`MODULINKR_INSTALL_MATERIAL=/opt/modulinkr-compose/install-material`

Write one assignment per line in `.env`. For example, `MODULINKR_WEB_PORT=8443` sets external port 8443.

5. Set `MODULINKR_SETUP_ORIGIN` to one HTTPS origin using the host’s stable IPv4 address, without `/setup`. The default external port is 443. If using another port, set it in `MODULINKR_WEB_PORT` and include it in the origin. The web service uses 8443 inside the container. Reserve the IPv4 address on the network.

6. Preserve `gateway-data`, `gateway-web` and `gateway-connections`, which hold data, web state and connections. Do not delete them to restart. The wizard installs the Server later in its own project. If the Gateway and Server use Docker on the same host, enter that same IPv4 address for the Server in the wizard. Only if you use an additional name for that host, declare it in `MODULINKR_COHOSTED_SERVER_HOST`.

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

## 5. Connect the LoRa radio

With the computer and radio unpowered, check the LoRa antenna on the [Heltec WiFi LoRa 32 V3](https://heltec.org/project/wifi-lora-32-v3). On the stated revision, the small LoRa IPEX/U.FL connector is toward the end opposite the USB-C port. Check the markings on your board. The metal spring on the board is the Wi-Fi and Bluetooth antenna, not the LoRa connector.

If the antenna is already fitted, check that the connection is seated. If it is loose, centre the cable or antenna connector over the board connector and press straight down without forcing it. Do not screw it onto the board. A paddle antenna may use an adapter cable with a threaded connector at the other end. The supplied antenna may be different. Check that it is suitable for the band.

With the Raspberry Pi Zero 2 W powered off, use the OTG adapter shown in figure 04. If you also need other peripherals, use an OTG hub instead. Insert the adapter’s or hub’s micro-USB plug into the data port marked USB. Connect the USB-A end of the data cable to the adapter’s female USB-A socket or a USB-A port on the hub, and connect the USB-C end to the Heltec. Reserve PWR IN for the Pi power supply connected in chapter 6.

For native Linux, connect the radio to the PC. For Docker Compose, connect it to the host.

Figure 04 shows the Raspberry Pi assembly and figure 06 shows the physical Gateway host, including a container deployment. In each illustration, number 1 shows the antenna and number 2 the USB connection.

Use a single data cable in either case. The Heltec end is USB-C. The host end can be USB-A or USB-C depending on its port, so use either a USB-A to USB-C or a USB-C to USB-C cable.

<!-- figure:03 | Enlarged view of the rotated Heltec showing the LoRa socket and antenna connection -->
<!-- figure:04 | Two views numbered in circles. 1, detail from figure 03 showing the LoRa antenna on the rotated Heltec. 2, a micro-USB to female USB-A OTG adapter in the Raspberry Pi USB data port and a USB-A to USB-C cable to the Heltec -->
<!-- figure:06 | Two numbered views in circles. 1, common figure 03 detail of the LoRa antenna on the rotated Heltec. 2, one USB data cable to the physical host. Main view with host USB-A and an inset showing the USB-A to USB-C and USB-C to USB-C alternatives -->

For native Linux, turn on the PC and return to step 4 of chapter 2. For a container installation, once the radio is connected to the host, power it on. When Linux has started, continue at step 2 of chapter 4. For Raspberry Pi, keep it powered off and follow chapter 6.

For another Raspberry Pi, check that model’s ports and power supply. With the machine off, connect the antenna and then the radio to a suitable USB data port. Prepare the power supply and display according to the manufacturer’s documentation before switching on.

## 6. Power up the Gateway

If you use a Raspberry Pi Zero 2 W, check that the microSD is inserted and the Heltec is connected to the data port through OTG, as described in chapter 5. If you use an HDMI display for the console, connect it to mini HDMI before supplying power.

1. Connect a suitable power supply to the micro USB port marked PWR IN on the Raspberry Pi Zero 2 W.
2. Plug the power supply into a power outlet. The Raspberry Pi starts when power is supplied.

Check the Raspberry Pi’s HDMI console for the URL, `TLS SHA-256` and `CODE`. Use these details even if the OLED is blank. The OLED may display the IPv4 address and the current code, but it does not display the TLS fingerprint. The wizard checks the Heltec after you enter the code.

<!-- figure:05 | The Heltec is connected to the Raspberry Pi through OTG. Connect the power supply to PWR IN and then to the power outlet. An HDMI display is optional if you can verify the TLS fingerprint through another independent and trusted channel -->

\* The HDMI display is optional. The Heltec OLED may show the address and setup code.

If you use Docker Compose, the host and services were already started in chapter 4. Check their status there and use the command provided to obtain the URL, fingerprint and code. Do not restart them merely to read this information.

On Raspberry Pi, if the code has expired or been invalidated and no setup session is active, you need administrative access to the Pi to renew it. Use a terminal with `sudo`, through an existing remote session or an HDMI display and a local keyboard on a suitable port. On Zero 2 W, use the OTG hub shared with the radio. Run this command. The service output appears on the HDMI console, not in the remote session. The OLED may show the code again if the radio is connected.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

## 7. Open the setup wizard

Connect the computer to a network from which you can reach the Gateway. On Raspberry Pi, if the OLED shows the IPv4 address, enter `https://` followed by that address and `/setup` in the browser. If the OLED does not show an address, check the network connection or consult the HDMI console. If using the HDMI console or a container Gateway, enter the URL shown in its console or terminal. On a Linux PC running the Gateway directly, open the URL shown in the installer terminal.

Before entering a code or credentials, compare the SHA-256 fingerprint of the Gateway certificate or its trusted authority, as applicable, with `TLS SHA-256` from the console or with an independent, trusted reference for the same Gateway.

The `TLS SHA-256` value may correspond to a certificate authority. In that case, also check that the Gateway certificate has a valid chain to that authority and covers the access address.

If you cannot verify the above, lack a trusted reference or the fingerprint does not match, stop. If they match, proceed to language selection.

<!-- screen:installation-open-setup | Initial setup wizard with language selection -->

## 8. Troubleshoot installation

If the Raspberry Pi does not boot, check power, that the written image is for the Raspberry Pi model, the microSD orientation and Imager verification. If the browser cannot open the page, check the network connection of both computers and use the IPv4 address and port shown by the Gateway. If the browser warns about the certificate, verify its fingerprint. Do not accept a different identity.

If the radio is missing, check the antenna and USB data cable. On Raspberry Pi, check that the radio is connected to the USB data port and, if using an OTG adapter or hub, inspect its connection. If you use Docker Compose, also check the device assignment, group and communications service. If a service fails to start, inspect its Compose status and correct the reported requirement. Do not delete volumes to fix startup.
