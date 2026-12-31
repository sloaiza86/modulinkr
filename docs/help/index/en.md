# Task index · ModuLinkr 1.0.0

[Languages](../README.md)

Use this index to browse chapters and images. Links to Gateway screens only work when you open Help in ModuLinkr.

[Illustrations and screenshots](#illustrations-and-screenshots)

## Getting started

- Before installing the Gateway, [check the requirements](../installation/en.md#1-check-the-requirements).
- If the wizard is open, go to [initial setup](#set-up-the-system).
- If your network is up and running, [check your first reading](../manual/en.md#1-start-using-modulinkr).

## Install the Gateway

- [2. Choose a Gateway installation](../installation/en.md#2-choose-a-gateway-installation)
  - [Install the Gateway on a Linux PC](../installation/en.md#install-the-gateway-on-a-linux-pc). Check the requirements and the release list. The installer will be available for download once published.
- [3. Write the image with Raspberry Pi Imager](../installation/en.md#3-prepare-the-raspberry-pi). Writing the image erases the entire microSD card. Back up any files you need first.
- [4. Deploy the Gateway with Docker Compose](../installation/en.md#4-deploy-the-gateway-in-a-container). You need a host with Docker and access to the USB port for the radio.
  - [Prepare the host and variables](../installation/en.md#prepare-the-host-and-variables)
  - [Start and check](../installation/en.md#start-and-check)
- [5. Connect the LoRa radio](../installation/en.md#5-connect-the-lora-radio)
- [6. Power up the Gateway](../installation/en.md#6-power-up-the-gateway)
- [7. Open the setup wizard](../installation/en.md#7-open-the-setup-wizard)
- [8. Troubleshoot installation](../installation/en.md#8-troubleshoot-installation)

## Set up the system

- [1. Start a new installation](../setup/en.md#1-start-a-new-installation)
- [2. Restore from a backup](../setup/en.md#2-restore-from-a-backup). Restoring the backup replaces the data on the devices you select.
- [3. Check the Gateway connection](../setup/en.md#3-check-the-gateway-connection)
- [4. Obtain the setup code](../setup/en.md#4-obtain-the-setup-code)
- [5. Choose how to install the Server](../setup/en.md#5-choose-how-to-install-the-server)
  - [Install the Server natively](../setup/en.md#install-the-server-natively)
  - [Install the Server in containers](../setup/en.md#install-the-server-in-containers)
- [6. Link an existing Server](../setup/en.md#6-link-an-existing-server)
- [7. Check SSH access](../setup/en.md#7-check-ssh-access)
- [8. Configure certificates](../setup/en.md#8-configure-certificates)
- [9. Create the administrator account](../setup/en.md#9-create-the-administrator-account)
- [10. Set up two-step verification](../setup/en.md#10-set-up-two-step-verification)
- [11. Complete activation](../setup/en.md#11-complete-activation)
- [12. Troubleshoot setup](../setup/en.md#12-troubleshoot-setup)

## Monitor the network and operate devices

- [2. Monitor the network](../manual/en.md#2-monitor-the-network)
- [3. View the network topology and map](../manual/en.md#3-view-the-network-topology-and-map)
- [6. Add and configure nodes](../manual/en.md#6-add-and-configure-nodes)
  - [Enrol over USB](../manual/en.md#enrol-over-usb)
  - [Interpret the Atom Lite LED](../manual/en.md#interpret-the-atom-lite-led)
- [7. Configure LoRa and NB-IoT](../manual/en.md#7-configure-lora-and-nb-iot)
- [8. Add Modbus devices](../manual/en.md#8-add-modbus-devices)
  - [Connect the bus](../manual/en.md#connect-the-bus)
  - [Define and check the catalogue](../manual/en.md#define-and-check-the-catalogue)
  - [Configure with Lirki](../manual/en.md#configure-with-lirki)
- [9. View readings and send commands](../manual/en.md#9-view-readings-and-send-commands)
- [10. View historical data](../manual/en.md#10-view-historical-data)
- [11. Configure alarms and notifications](../manual/en.md#11-configure-alarms-and-notifications)

## Manage access and services

- [4. Configure the Gateway](../manual/en.md#4-configure-the-gateway)
- [5. Administer the Server](../manual/en.md#5-administer-the-server)
- [13. Manage users and permissions](../manual/en.md#13-manage-users-and-permissions)
- [14. Configure security and certificates](../manual/en.md#14-configure-security-and-certificates)
- [15. Personalise ModuLinkr](../manual/en.md#15-personalise-modulinkr)
- [12. Connect other tools](../manual/en.md#12-connect-other-tools)
  - [BACnet/IP](../manual/en.md#bacnetip)
  - [External MQTT](../manual/en.md#external-mqtt)
  - [Read-only PostgreSQL](../manual/en.md#read-only-postgresql)
  - [MCP for external assistants](../manual/en.md#mcp-for-external-assistants)

## Maintain the system and recover data

- [18. Inspect diagnostics and operations](../manual/en.md#18-inspect-diagnostics-and-operations)
- [19. Troubleshoot problems](../manual/en.md#19-troubleshoot-problems)
  - [Can’t reach the Gateway](../manual/en.md#cant-reach-the-gateway)
  - [History is missing](../manual/en.md#history-is-missing)
  - [A node is missing](../manual/en.md#a-node-is-missing)
  - [Modbus reading fails](../manual/en.md#modbus-reading-fails)
  - [The browser cannot detect the Atom over USB](../manual/en.md#the-browser-cannot-detect-the-atom-over-usb)
  - [Write is unconfirmed](../manual/en.md#write-is-unconfirmed)
  - [No email alert](../manual/en.md#no-email-alert)
- [16. Update the system and devices](../manual/en.md#16-update-the-system-and-devices)
- [17. Create and restore backups](../manual/en.md#17-create-and-restore-backups)
  - [Create and schedule backups](../manual/en.md#create-and-schedule-backups)
  - [Check a node backup](../manual/en.md#check-a-node-backup)
  - [Restore the Server from a session](../manual/en.md#restore-the-server-from-a-session)
  - [Recover the Server from the sign-in screen](../manual/en.md#recover-the-server-from-the-sign-in-screen)

## Reference

- [20. Reference and glossary](../manual/en.md#20-reference-and-glossary)

## Illustrations and screenshots

### 1. Check the requirements

- [Heltec, antenna and one USB data cable. Option A with Raspberry Pi, microSD card, reader, OTG adapter and power supply. Option B with a Docker host](../figures/installation/01.svg)

### 3. Prepare the Raspberry Pi

- [Inserting the microSD card into the powered-off Raspberry Pi](../figures/installation/02.svg)

### 5. Connect the LoRa radio

- [Enlarged view of the rotated Heltec showing the LoRa socket and antenna connection](../figures/installation/03.svg)
- [Two views numbered in circles. 1, detail from figure 03 showing the LoRa antenna on the rotated Heltec. 2, a micro-USB to female USB-A OTG adapter in the Raspberry Pi USB data port and a USB-A to USB-C cable to the Heltec](../figures/installation/04.svg)
- [Two numbered views in circles. 1, common figure 03 detail of the LoRa antenna on the rotated Heltec. 2, one USB data cable to the physical host. Main view with host USB-A and an inset showing the USB-A to USB-C and USB-C to USB-C alternatives](../figures/installation/06.svg)

### 6. Power up the Gateway

- [The Heltec is connected to the Raspberry Pi through OTG. Connect the power supply to PWR IN and then to the power outlet. An HDMI display is optional if you can verify the TLS fingerprint through another independent and trusted channel](../figures/installation/05.svg)

### 7. Open the setup wizard

- Initial setup wizard with language selection · [Desktop](../screens/en/setup-entry.png) · [Mobile](../screens/en/setup-entry-mobile.png)

### 1. Start a new installation

- Language choice and options to start or restore an installation · [Desktop](../screens/en/setup-entry.png) · [Mobile](../screens/en/setup-entry-mobile.png)

### 2. Restore from a backup

- Selection of backup scope and source in the recovery wizard · [Desktop](../screens/en/setup-recovery.png) · [Mobile](../screens/en/setup-recovery-mobile.png)

### 3. Check the Gateway connection

- Gateway address and network status in the wizard · [Desktop](../screens/en/setup-gateway.png) · [Mobile](../screens/en/setup-gateway-mobile.png)

### 4. Obtain the setup code

- Gateway LoRa radio region and variant settings · [Desktop](../screens/en/setup-radio.png) · [Mobile](../screens/en/setup-radio-mobile.png)
- [IP address and eight-digit setup code on the radio OLED](../figures/setup/07.en.svg)

### 5. Choose how to install the Server

- Selection of Server installation on a virtual machine · [Desktop](../screens/en/setup-server.png) · [Mobile](../screens/en/setup-server-mobile.png)
- Server installation settings for containers · [Desktop](../screens/en/setup-container.png) · [Mobile](../screens/en/setup-container-mobile.png)

### 6. Link an existing Server

- Linking an existing Server · [Desktop](../screens/en/setup-link.png) · [Mobile](../screens/en/setup-link-mobile.png)

### 7. Check SSH access

- Host SSH key fingerprint in the verification dialog · [Desktop](../screens/en/setup-ssh.png) · [Mobile](../screens/en/setup-ssh-mobile.png)

### 10. Set up two-step verification

- Field for entering the two-step verification code · [Desktop](../screens/en/setup-two-factor.png) · [Mobile](../screens/en/setup-two-factor-mobile.png)

### 11. Complete activation

- Activation summary and link to the Gateway · [Desktop](../screens/en/setup-ready.png) · [Mobile](../screens/en/setup-ready-mobile.png)

### 1. Start using ModuLinkr

- Gateway sign-in screen · [Desktop](../screens/en/manual-login.png) · [Mobile](../screens/en/manual-login-mobile.png)
- Network overview showing equipment, communications and latest reading · [Desktop](../screens/en/manual-overview.png) · [Mobile](../screens/en/manual-overview-mobile.png)
- Lirki with suggested questions and provider notice · [Desktop](../screens/en/manual-lirki.png) · [Mobile](../screens/en/manual-lirki-mobile.png)

### 6. Add and configure nodes

- [Node Atom Lite, base and antenna; additional supernode modem, SIM and cellular antenna](../figures/manual/08.svg)
- [Atom Lite fitted to the DTU base with connectors correctly aligned](../figures/manual/09.svg)
- [LoRa antenna attached to the node base](../figures/manual/10.svg)
- [Atom USB data cable connected to the computer running the browser](../figures/manual/14.svg)
- Node enrollment screen with the USB selection option · [Desktop](../screens/en/manual-node-usb.png) · [Mobile](../screens/en/manual-node-usb-mobile.png)
- [Location of the Atom Lite status LED on the node and supernode](../figures/manual/24.svg)

### 7. Configure LoRa and NB-IoT

- [U111-B rear cover with three screws, board turned over, internal reader, OPEN/LOCK latch and nano-SIM](../figures/manual/11.svg)
- [External cellular antenna connected to the SMA connector on the closed U111-B](../figures/manual/12.svg)
- [Grove cable from NB-IoT 2 Unit to the Atom Lite port, distinct from the base port](../figures/manual/13.svg)

### 8. Add Modbus devices

- [Wire entries on the orange four-pole terminal block, identified by the markings on the base](../figures/manual/15.svg)
- [Preparing the A/B pair and tightening the screws, viewed from below without turning the block](../figures/manual/16.svg)
- [Example temperature probe with a separate signal common and its own power supply](../figures/manual/20.svg)
- [Four-wire temperature probe. This connection applies only if the manufacturer states that the negative lead of the probe’s power supply also serves as the bus common.](../figures/manual/20B.svg)
- [Signal common connection to GND for each power option. A/B omitted for clarity](../figures/manual/18.svg)
- [Termination between A and B only where needed](../figures/manual/17.svg)
- [Modbus chain with signal common and termination at both ends](../figures/manual/21.svg)
- [Fitting the terminal block with the power off. A/B and signal common wired for the USB-C option](../figures/manual/19.svg)
- [Node with LoRa radio, USB-C power and temperature probe](../figures/manual/22.svg)
- [Node powered through the base. The close-up shows the negative lead from the node’s power supply connected to the bus common. The negative lead from the probe’s power supply remains separate.](../figures/manual/22B.svg)
- [Supernode with modem, USB-C power and temperature probe](../figures/manual/23.svg)
- Modbus console with destination selection and a prepared request · [Desktop](../screens/en/manual-modbus.png) · [Mobile](../screens/en/manual-modbus-mobile.png)

### 10. View historical data

- Weather station wind history from 14 to 20 December 2026 · [Desktop](../screens/en/manual-history.png) · [Mobile](../screens/en/manual-history-mobile.png)

### 11. Configure alarms and notifications

- Active wind alarm in Vega Clara · [Desktop](../screens/en/manual-alarm.png) · [Mobile](../screens/en/manual-alarm-mobile.png)

### 13. Manage users and permissions

- Installation users and access list · [Desktop](../screens/en/manual-users.png) · [Mobile](../screens/en/manual-users-mobile.png)

### 16. Update the system and devices

- Component update status · [Desktop](../screens/en/manual-updates.png) · [Mobile](../screens/en/manual-updates-mobile.png)

### 17. Create and restore backups

- Backups and recovery page in settings · [Desktop](../screens/en/manual-backup.png) · [Mobile](../screens/en/manual-backup-mobile.png)
- Gateway recovery code field for restoring the Server · [Desktop](../screens/en/manual-recovery.png) · [Mobile](../screens/en/manual-recovery-mobile.png)
