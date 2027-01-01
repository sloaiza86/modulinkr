# ModuLinkr user manual

## 1. Start using ModuLinkr

This manual assumes an activated Gateway and Server. Available actions depend on the account and its permissions.

[Complete activation](../setup/en.md#chapter-11)

Open the Gateway HTTPS address and sign in with your account and second factor when requested. If you do not recognise the certificate, check the address and authority before entering credentials. If you forget your password, use the recovery link when available or ask the administrator for help. If you lose your second factor, use your saved single-use recovery codes.

<!-- screen:manual-login | Gateway sign-in screen -->

<!-- screen:manual-overview | Network overview showing equipment, communications and latest reading -->

Open **Lirki** to search the manual or check data you have permission to view. To change the IP address or Wi-Fi network, open the Gateway settings. The change may interrupt your connection.

### Get your first reading

1. For the first reading, prepare the node with every power source disconnected, including USB.
2. Assemble the equipment in [Add and configure nodes](#chapter-6), prepare the modem in [Configure LoRa and NB-IoT](#chapter-7) for a supernode, and wire the RS-485 bus and power leads in [Add Modbus devices](#chapter-8) without applying power.
3. Then connect the Atom by USB, configure the node and catalogue, save the changes and confirm the transfer as in [Add and configure nodes](#chapter-6).
4. Check the reading in the node details as described in [View readings and send commands](#chapter-9).

### Vega Clara

The examples describe a fictional irrigation installation called Vega Clara. Node 3, Sector A, has a Modbus device at address 1. Its example readings are 21.5 °C, 32% soil moisture and 2.4 bar pressure. The temperature comes from a raw value of 215 with a scale of 0.1.

<!-- screen:manual-reading | Readings from node 3 in sector A at Vega Clara | Sector A · Node 3 · Temperature · 21.5 °C -->

Node 8, Weather station, measures wind at 6.4 m/s. The example history runs from 14 to 20 December 2026, with the last sample at 10:30 CET on 20 December. An alarm above 6 m/s illustrates the procedure and is not a recommended threshold.

[Use Lirki](#chapter-21)

## 2. Monitor the network

In [**Network summary**](/?screen=overview), view the Gateway, node and communication status. To inspect equipment, select **View details** on its card. The [**Gateway**](/?screen=settings&section=system&equipment=gateway) or [**Server**](/?screen=settings&section=system&equipment=server) card opens **System status**. The node card opens details with **Overview**, **Activity** and **Diagnostics**. The counts are informational.

Select a metric on the Gateway or Server card. Tap the line or hover over it to see the time, value and unit. A gap means samples are missing. A single dot represents an isolated reading. To examine a peak, expand the chart and select a time range.

Recent communication does not prove that every reading is valid. Check their status in the node details as described in [View readings and send commands](#chapter-9) and their capture time in [**Historical data**](/?screen=visualization), [View historical data](#chapter-10). If there are no nodes yet, add one as described in [Add and configure nodes](#chapter-6).

### Find a node

To find Sector A, enter its name in **Search nodes**. Check the displayed range of nodes and use pagination if there are more. To compare trends, choose a period on the card’s chart. If nodes are missing, clear the search and select **Write type** to remove the write-type filter. To open Sector A details, select the arrow on its card.

- [View the network topology and map](#chapter-3)
- [Inspect diagnostics and operations](#chapter-18)

## 3. View the network topology and map

Open [**Topology**](/?screen=topology) to view devices and observed delivery routes. Selecting a device centres the graph on it. View activity in the node details as described in [View readings and send commands](#chapter-9).

On a phone, each card shows the device name above its type and number. If the name is cut off, tap the card to see the full name and route. Devices without a custom name show just their type and number.

<!-- screen:manual-topology | Radio links between the Gateway and the Vega Clara nodes | 2 · Nodes with active delivery · 2 · Via Gateway · 0 · Via NB-IoT -->

### Find nodes on the map

Open [**Node map**](/?screen=locations) and use **Find node** to find a node by name or ID. Only nodes with an available position can be located. A fixed or last known position is not necessarily a recent GPS position. Check the capture time when shown before interpreting the position.

- [Monitor the network](#chapter-2)

## 4. Configure the Gateway

> **Important**
>
> Before changing an address, record the current address, check the certificate and registered access origin, and prepare another way to recover access. If you use Docker Compose, the host manages the network interface.

With configuration permission, open [**Settings**](/?screen=settings&section=home). In [**Wi-Fi**](/?screen=settings&section=wifi), choose a network and select **Connect**. To change Wi-Fi or [**Ethernet**](/?screen=settings&section=ethernet) IP or DNS settings, open **Network parameters**, adjust the values and select **Apply settings**. If Ethernet is disconnected, select **Save settings**. The profile is retained.

<!-- screen:manual-ethernet | Ethernet interface status | eth0 · Connected · IPv4 address · 192.0.2.42/24 -->

<!-- screen:manual-wifi | Current and available Wi-Fi networks | Connected · Vega Clara · wlan0 · WPA2 · IPv4 address · 192.0.2.42/24 -->

When prompted, reopen the Gateway at the indicated address and select **Keep connection** within 120 seconds. If not confirmed in time, wait for the automatic rollback and try the previous address. Check sign-in, radio and Server connectivity.

### Set up the proxy

Configure [**Proxy**](/?screen=settings&section=proxy) separately. Choose **Connection mode**, use **Test connection** and then **Save**.

- [Configure security and certificates](#chapter-14)

## 5. Administer the Server

In [**Settings**](/?screen=settings&section=home), open [**Server**](/?screen=settings&section=server). Check the destination and status of each connection. The Gateway sends readings over internal MQTT and retrieves historical data through the API. A reading displayed on the Gateway may still be waiting to be stored on the Server.

### Test the connection to the internal broker

Open [**Internal MQTT**](/?screen=settings&section=mqtt). Check the hostname in **Server** and the value in **Port**. Use your installation’s internal service settings. External MQTT access is for other clients.

Select **Test connection**. The button shows when the test is in progress. Wait for the result. Testing does not save changes. If the test succeeds and you want to keep the new destination, select **Save connection**. If it fails, check the address and certificate before retrying.

### Check access to historical data

Open [**Historical data API**](/?screen=settings&section=database). Check the Server’s HTTPS address in **API URL**. You can include the `/api/v1` path. Do not enter a PostgreSQL address here.

Select **Test connection**. The button shows when the test is in progress. Wait for the result. Testing does not save changes. If the test succeeds and you want to keep the new destination, select **Save connection**. If it fails, check the address and certificate before retrying.

### System status

In [**Network summary**](/?screen=overview), select **View details** on the [**Gateway**](/?screen=settings&section=system&equipment=gateway) or [**Server**](/?screen=settings&section=system&equipment=server) card to open **System status**.

<!-- screen:manual-system | Gateway resource usage and service status | Gateway · Resources · CPU · 24.5% · Memory · 29% -->

The count separates failures, disabled core services and services with no data. Disabled optional services are excluded. BACnet/IP is shown on the Gateway. External MQTT, read-only PostgreSQL and MCP are shown on the Server when their statuses are available. If current data is missing, check its date, network and certificate.

**Change the web interface address**

In the Gateway details, **Access address** shows the address you used to open the web interface. **Configured address** is the sign-in address. Only an administrator can change it. This leaves the Gateway name and local IP address unchanged.

> First check that the new hostname already points to the same Gateway and that the certificate is valid for that hostname. ModuLinkr does not configure DNS, tunnels or certificates as part of this change.

1. Select **Change address** and enter the new HTTPS address without a path or query parameters.
2. Select **Check address**. Wait for ModuLinkr to confirm that the address points to this Gateway.
3. Select **Open new address** and sign in with the same administrator account you used to request the change. Check that you see the same Gateway and nodes.
4. In the new session, select **Confirm change**. The previous address remains valid until you confirm.

If you close the web interface, return to the Gateway details and select **Review change**. Finish the change from the new address or select **Cancel change** to keep the previous one.

If the certificate is invalid, you reach a different Gateway or you cannot sign in, stop. Keep using the previous address and check the destination and certificate before trying again.

- [Inspect diagnostics and operations](#chapter-18)
- [Create and restore backups](#chapter-17)

## 6. Add and configure nodes

A node uses Atom Lite and an Atom DTU LoRaWAN base. Choose a regional model and antenna for the band used at the installation site. The Gateway radio, base and antennas must support the same frequency under local regulations. M5Stack offers regional models including A152-EU868, A152-US915 and A152-CN470. A supernode adds NB-IoT 2 Unit, SIM, cellular antenna and Grove cable. Check the models and physical revision before assembly.

> **Important**
>
> Before selecting, enrolling or recovering equipment, read the printed model on the LoRa radio and the node’s LoRa base. Check the label or manufacturer’s data to confirm that each radio and antenna supports the selected band.

EU868 requires an HF LoRa radio and CN470 an LF LoRa radio. For AS923, check the regional variant and base model. If the model is illegible or the band does not match, stop until the equipment and antenna are identified.

Confirmation only means that the radio accepted the settings: it does not identify the antenna or prove the physical variant is correct. A lost link during operation does not by itself prove incompatibility.

The [M5Stack Atom Lite](https://docs.m5stack.com/en/core/Atom-Lite) contains an ESP32-PICO-D4. The [Atom DTU LoRaWAN-EU868](https://docs.m5stack.com/en/atom/Atom_DTU_LoRaWAN-EU868) is the A152-EU868 base, with RS-485, operating in the 863 to 870 MHz band. ModuLinkr requires a revision with RAK3172-E radio based on STM32WLE5. Confirm the model number before purchase. The earlier LoRaWAN868 base with ASR6501 is not equivalent. Use an antenna suitable for the band. The supernode [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) contains the SIM7028 modem. The Atom and RAK have separate firmware. Enrolment checks the radio and can prepare supported firmware.

The illustrations and assembly, wiring and radio preparation steps use A152-EU868 as an example. For another variant, check its wiring diagram, terminals, power, polarity and firmware compatibility before use or a radio update. Selecting a region does not establish compatibility.

<!-- figure:08 | Node Atom Lite, base and antenna; additional supernode modem, SIM and cellular antenna -->

With the assembly unpowered, align the Atom Lite connectors with those on the DTU base and fit them according to the shape of the connectors without forcing them. Connect the appropriate LoRa antenna to the base before powering it.

<!-- figure:09 | Atom Lite fitted to the DTU base with connectors correctly aligned -->
<!-- figure:10 | LoRa antenna attached to the node base -->

For a supernode, prepare the modem in [Configure LoRa and NB-IoT](#chapter-7) now. Then wire the bus and power leads using the physical instructions in [Add Modbus devices](#chapter-8), with all sources disconnected. Return to this section to enrol the node by USB. Do not power the assembly yet.

### Enrol over USB

1. Open the Gateway in Chrome or Edge on your computer. USB powers both the Atom and its base. Disconnect the external power supply from the base before connecting USB. Leave it disconnected while USB is in use. Connect the Atom to the computer with a USB data cable. Leave the LoRa radio connected to the Gateway.

<!-- figure:14 | Atom USB data cable connected to the computer running the browser -->

2. In [**Settings**](/?screen=settings&section=home), open [**Nodes**](/?screen=settings&section=nodes), choose **Add node** and click **Select node via USB**.
3. Select and authorise the Atom port in the browser. If it already has a configuration, the wizard offers **Edit settings** or **Set up as new**. Keep the existing configuration if you intend to edit it. A new Atom without an identity can be selected for initial preparation.

<!-- screen:manual-node-usb | Node enrollment screen with the USB selection option -->

4. Review **Identity**, assign an available number and configure **Communications**. In **Modbus** add the device and reading as in [Add Modbus devices](#chapter-8). Save the device in the draft.
5. In **Review and save**, select **Save settings**. In the confirmation, review the destination and the notice about preparing the Atom or updating the RAK. Confirm with **Save settings**. Keep the USB data cable connected until saving is confirmed.

If the USB connection drops or the transfer is still awaiting confirmation, reconnect the same node over USB and select **Read settings**. Compare the settings on the node with the changes you intended to save. Resend only if you confirm that the changes did not take effect.

If the node applied the changes but the backup is still awaiting acknowledgement, do not resend the settings. The Gateway retries the acknowledgement. With node firmware 1.1.0 and an active recovery key, the Gateway can remotely acknowledge a backup it has already recorded. If the backup is still pending, reconnect the same node over USB and select **Read settings**. Earlier firmware may require this step.

If the node rejects another transfer because it lacks space to protect the pending backup, resolve the backup over USB first. You also need a USB read to compare the full settings, including credentials. A remote acknowledgement only confirms receipt of the backup.

Once saving is confirmed, disconnect the USB data cable from the computer. Power the node from only one source, as selected in [Add Modbus devices](#chapter-8). For the A152-EU868, if using the Atom Lite’s USB-C port, connect a 5 V power supply and do not connect another power supply to the base power input. If using the base input, leave the Atom’s USB port disconnected. Power the Modbus device separately at the voltage and polarity specified by its manufacturer. Open the node details and check the reading as described in [View readings and send commands](#chapter-9).

To edit an existing node, open [**Settings**](/?screen=settings&section=home), [**Nodes**](/?screen=settings&section=nodes) and [**Edit node**](/?screen=settings&section=nodes&tab=edit), choose **Via USB** and select **Read settings** before making changes.

### Read and send settings over the network

Under **Connection method**, choose **Network (LoRa or NB-IoT)**, select the node and choose **Read settings**. While the screen shows **Connecting to the node**, the Gateway chooses the connection automatically. The progress dialog displays the connection type as soon as it is known.

Select **Close** to leave the editor and carry on working. The Gateway continues reading the settings. You can only select **Cancel** for a queued LoRa read that supports cancellation. Select **View progress** in the node details or editor to check progress.

When the notification arrives, open the notification bell, select **View node** and then **Open retrieved configuration**. You can also retrieve the result from **Select node**, even after signing in again. This does not start another read. The editor keeps any unsaved changes. Save or discard them before opening the result. Network reads omit credentials.

After sending the settings, check the date, time, connection type and operation ID in the node details. **Pending** means the Gateway is waiting for the node. **Sending** means the transfer is in progress. Only **Configuration applied** confirms that the node applied the changes. If the node rejects them, check the reason and follow the instructions.

If the status is **Unconfirmed**, check the original operation in the node details or open its notification. Checking the status does not repeat the command. If there is still no response, read the settings and compare the values before deciding whether to resend them.

Once the settings load, open **Communications**. If encryption is enabled, **Network key** shows **No change**. To change the key, open [**LoRa network**](/?screen=settings&section=mesh) and select **Schedule coordinated change**.

Under **Supernode NB-IoT connection**, leave **APN username** and **APN password** blank to keep their current values. The node stores both values but omits them from network responses. Empty fields are expected after a network read. You need a secure connection to send new values. To clear them, connect the node via USB.

A configuration saved in a draft has not yet been applied to the node. Check the result and Server synchronisation. Review the destination before replacing an identity.

### Interpret the Atom Lite LED

Check the Atom Lite LED on the node or supernode. When it is green, yellow or cyan, a steady light indicates a recent confirmation. If it blinks one second on and one second off, there is no recent confirmation.

<!-- figure:24 | Location of the Atom Lite status LED on the node and supernode -->

- **White.** The device is starting.
- **Blinking blue.** The device is waiting for its clock to synchronise or looking for a route to send data. If this continues, check the LoRa link and, on a supernode, NB-IoT registration.
- **Green.** The device is sending data over LoRa. A steady light means the Gateway has confirmed receipt.
- **Yellow.** The node sends data through a supernode. A steady light means the supernode has accepted the sample for forwarding. This does not confirm that it has reached the Server.
- **Cyan.** On a supernode, a steady light means the MQTT broker has confirmed publication over NB-IoT.
- **Steady red.** Configuration is missing or invalid, or a fault prevents communication from starting. Check the configuration and the radio.
- **Slow red blink.** The device has run out of retries and still has no route to send data. Check LoRa coverage and link status or, on a supernode, NB-IoT registration.
- **Two quick red flashes every 6 seconds.** These flashes interrupt the normal pattern after at least three consecutive Modbus cycles have failed. Check the bus and the device.
- **Rapid violet blink.** The device is receiving firmware. Keep the power connected.
- **Steady violet.** The device may be preparing the RAK radio or installing firmware before restarting. Keep the power connected.

If the issue persists, consult the USB diagnostics in [Inspect diagnostics and operations](#chapter-18).

- [Configure LoRa and NB-IoT](#chapter-7)
- [Add Modbus devices](#chapter-8)

## 7. Configure LoRa and NB-IoT

The base’s commercial name includes LoRaWAN. ModuLinkr uses LoRa P2P and does not require LoRaWAN infrastructure. **Act as a repeater** forwards LoRa traffic without a modem. **Share the cellular connection with nearby nodes** uses a supernode’s NB-IoT connection for neighbouring nodes. Shared settings are managed in [**LoRa network**](/?screen=settings&section=mesh). Choose these settings in **Communications** during node enrolment, after assembling the equipment.

In **LoRa network**, choose **Region** and set **Frequency (Hz)** for the location and local regulations. The Gateway and nodes must use the same frequency, within the bands supported by their radios and antennas. The selector offers EU868, US915, CN470 and AS923. Choosing one does not verify physical compatibility.

**Prepare the NB-IoT modem**

The supernode needs an operator nano-SIM with NB-IoT enabled that is ready to use at power-on without requesting a PIN. The firmware does not enter it, so if the SIM requests a PIN the NB-IoT connection cannot configure the APN or register. Ask the operator how to prepare the SIM before assembly.

The [NB-IoT 2 Unit](https://docs.m5stack.com/en/unit/Unit_NBIoT2) U111-B contains the SIM7028. Disconnect power and the Grove cable before opening it.

1. On the labelled rear face, remove the three screws with the supplied Allen key and carefully lift the cover.
2. The back of the board is now visible. Carefully remove the board and turn it over to reach the internal reader. Keep the thin antenna cable connected without pulling or straining it.
3. Slide the metal latch in the direction marked OPEN and lift it.
4. Place the nano-SIM with its contacts facing the reader contacts, matching its cut corner to the shape of the holder.
5. Lower the latch and slide it towards LOCK. If your revision differs, check its markings.
6. Turn the board back over and place it in its original position without pinching the cable. Replace the cover and fasten the three screws.

<!-- figure:11 | U111-B rear cover with three screws, board turned over, internal reader, OPEN/LOCK latch and nano-SIM -->

7. Once the modem is closed, connect the external cellular antenna to the U111-B SMA connector.

<!-- figure:12 | External cellular antenna connected to the SMA connector on the closed U111-B -->

8. Connect the Grove cable between the modem and the Atom Lite Grove port. The DTU base Grove port has different signals and is not interchangeable. If uncertain, check the markings and physical revision.

On the stated models, the Atom Lite Grove port exposes GPIO 26 and 32. The DTU base port exposes GPIO 25 and 21. The Atom receives data from the modem on GPIO 32 and sends data to it on GPIO 26. Check the signals and board version before connecting.

<!-- figure:13 | Grove cable from NB-IoT 2 Unit to the Atom Lite port, distinct from the base port -->

With the modem closed and all power sources disconnected, follow the wiring in [Add Modbus devices](#chapter-8) without powering the assembly.

### Set up the LoRa network

[Obtain the setup code](../setup/en.md#chapter-4)

Before adding the node, check that its region and frequency match the Gateway settings.

In [**LoRa network**](/?screen=settings&section=mesh), check the region, frequency in MHz and node count under **Shared settings**. Enter the frequency in Hz. While you edit, **In use** still shows the settings currently applied.

Read the warning before choosing **Save on the Gateway only** or **Schedule coordinated change**. Changing the Gateway alone can disconnect the nodes. You can only schedule a coordinated change within the same region.

### Configure the supernode

During USB enrolment in [Add and configure nodes](#chapter-6), in **Identity** choose **Type**, then **Node** or **Supernode (with NB-IoT)**. Configure the channels in **Communications**.

In **Communications**, under **Supernode NB-IoT connection**, enter the operator-supplied value in **APN**, up to 32 bytes. If the operator requires authentication, check with them that it is already configured on the SIM or modem. **APN username** and **APN password** do not unlock the SIM or replace the authentication configured by the operator on the modem. After saving in [Add and configure nodes](#chapter-6), check cellular registration and MQTT connectivity, and confirm a new sample reached the Server. Coverage alone does not prove delivery. Do not share credentials.

- [Add and configure nodes](#chapter-6)
- [Add Modbus devices](#chapter-8)

## 8. Add Modbus devices

Identify the model and revision of the base and the field device. Disconnect all power sources, including USB, and verify that no voltage is present. Check the markings and documentation for each device. The A152-EU868 base is marked `485B`, `485A`, `9-24V` and `GND`. Do not rely on the positions in the drawing or on wire colour alone.

The figures and wiring in this article refer to the A152-EU868. For another revision, check its wiring diagram and specifications before connecting or applying power.

With the Atom Lite on top and the wire entries facing you, the screws are underneath. Hold the detached terminal block in this position when you match the terminals to the markings on the base. If you turn the block over so that the screws face up, the order appears reversed.

> **Important**
>
> Check the voltage and polarity allowed for each device separately. Never apply field voltage to A, B, USB or Grove.

<!-- figure:15 | Wire entries on the orange four-pole terminal block, identified by the markings on the base -->

### Connect the bus

1. Check both wiring diagrams to identify the terminals for the data pair. Manufacturers may use different conventions for A and B. In addition to the pair, a two-wire Modbus bus needs a third conductor for the signal common. On the A152-EU868, this is `GND`.
2. With the terminal block detached and power off, insert each data wire into its terminal and tighten the screws, leaving no loose copper strands.

<!-- figure:16 | Preparing the A/B pair and tightening the screws, viewed from below without turning the block -->

Identify the common in the probe wiring diagram before connecting it. If the datasheet only lists A and B and does not clarify the reference, stop and consult the manufacturer.

- If there is a separate `COM` wire, use it as the bus common. If the RS-485 port is isolated, maintain the isolation between that common and the power supply.
- On a four-wire probe, use the power supply return as the common only if the manufacturer specifies it. If a common path is already provided between the devices, check it and do not duplicate it.

Connect the pair and common to the probe as shown in its wiring diagram. The illustrations show the bus connected. For now, leave the node end of the common wire free.

<!-- figure:20 | Example temperature probe with a separate signal common and its own power supply -->
<!-- figure:20B | Four-wire temperature probe. This connection applies only if the manufacturer states that the negative lead of the probe’s power supply also serves as the bus common. -->

3. With everything unpowered, choose only one of the following options and prepare the connections without connecting any power source yet.

   - For 5 V power through the Atom Lite USB-C port, connect the bus common to `GND` and leave `9-24V` free. Do not connect a power supply to the base input.
   - For power through the base, leave the USB cable disconnected. Connect the positive lead from the node’s supply to `9-24V`. The negative lead and the bus common share `GND`. Use an external three-port splice connector with electrically linked ports, rated for the wires and current. Connect a short wire from `GND` to one port, the negative lead from the node’s supply to another and the bus common to the third. Use one wire per terminal and per port.

   Prepare the Modbus device power supply separately, using the voltage and polarity specified by its manufacturer. In the examples with a separate `COM` wire, the negative lead from the probe’s power supply does not connect to the splice at the node. Keep all power sources disconnected.

<!-- figure:18 | Signal common connection to GND for each power option. A/B omitted for clarity -->

The Modbus serial line guide requires the common to be connected directly to protective earth (`PE`), preferably at one point on the bus. It requires shielded cable, with the shield connected to `PE` at one end of each cable. The shield does not replace the common. Check these connections against the installation diagram. Do not add jumpers that the diagram does not specify.

4. For multiple devices, wire the bus as a chain and assign a different Modbus address to each device. Avoid long branches.
5. Check both ends for built-in or enabled termination. If needed, fit a resistor suitable for the cable and devices between A and B at the relevant end. Do not duplicate termination or place it on intermediate devices.

<!-- figure:17 | Termination between A and B only where needed -->
<!-- figure:21 | Modbus chain with signal common and termination at both ends -->

6. With the power off, align the guides and insert the terminal block into the base with the screws facing down. Check that the block is secure and verify the power supply for each device. Leave all power sources disconnected.

<!-- figure:19 | Fitting the terminal block with the power off. A/B and signal common wired for the USB-C option -->
<!-- figure:22 | Node with LoRa radio, USB-C power and temperature probe -->
<!-- figure:22B | Node powered through the base. The close-up shows the negative lead from the node’s power supply connected to the bus common. The negative lead from the probe’s power supply remains separate. -->
<!-- figure:23 | Supernode with modem, USB-C power and temperature probe -->

With wiring complete and the assembly still unpowered, return to USB enrolment in [Add and configure nodes](#chapter-6). Configure the catalogue below during enrolment.

### Define and check the catalogue

During enrolment in [Add and configure nodes](#chapter-6), open **Modbus**. Set the baud rate, parity and other port settings for the device. Select **Add device** and enter its Modbus address.

<!-- screen:manual-modbus-port | Modbus port settings on the node | Baud rate · 9600 · Parity · None (N) · Stop bits · 1 · Add device -->

<!-- screen:manual-modbus-device | Modbus device identity and address | Modbus 1 · Modbus address 1 · Readings · Writes -->

Open **Readings**, select **Add reading** and define the reading from the manufacturer’s data. In this example, for the sensor at Modbus address 1 on node 3, select **Holding registers** for function 0x03. Use zero-based register 0, type `int16`, scale 0.1 and unit °C. A raw value of 215 represents 21.5 °C. First check the device manual and communication settings. Select **Save changes**. The reading remains in the draft.

<!-- screen:manual-modbus-read | Register, data type and scaling for the temperature reading | Holding registers · 0x03 · Register address · 0 · int16 · Scale · 0.1 · °C -->

<!-- screen:manual-modbus-draft | Temperature reading in the draft device configuration | Modbus 1 · Temperature · Holding registers · Save device -->

If the manufacturer supports a specific write, open **Writes** and select **Add write command**. Define the operation, address and permitted values. Configure confirmation and an associated reading where appropriate. Select **Save changes**. The write remains in the draft.

<!-- screen:manual-modbus-write | Option to add a write operation supported by the device | 0 writes · Add write command -->

Select **Save device**. The device remains in the draft. Then follow the save and confirmation sequence in [Add and configure nodes](#chapter-6) to apply the configuration to the node.

In [**Modbus console**](/?screen=modbus), choose **Guided** or [**Manual RAW**](/?screen=modbus&tab=manual) mode, then the node and device. Check that the register address is zero-based. Review the destination and command before selecting **Send command**, then inspect the response. An operation that changes equipment requires an additional confirmation. Do not execute a write as a test. If the result is unconfirmed, check the physical device before repeating.

<!-- screen:manual-modbus | Modbus console with destination selection and a prepared request | 0x03 · Read holding registers · Starting address (zero-based) · 0 · Number of registers · 1 · 01 03 00 00 00 01 84 0A -->

### Configure with Lirki

> **Important**
>
> Before using **Configure with Lirki**, check that the provider, model and API key are configured in [**AI assistant**](/?screen=settings&section=ai).

1. With the Modbus device open, select **Configure with Lirki** before **Save device**. If it is already saved, reopen it with **Edit**.
   - Enter the **Device model** or attach the **PDF manual**.
   - When you select **Analyze**, ModuLinkr sends the device model you enter, if any, and any attached PDF file to the configured provider. The analysis may incur charges.
   - Select **Analyze**. Proposals are requested in the current viewer language.

<!-- screen:manual-modbus-lirki | Device information you can send to Lirki for analysis | Enter the device model or attach its manual. · Other (OpenAI-compatible) will receive the device model to look up its documentation. Charges may apply. -->

2. Under **Readings** and **Writes**, select **Include** for the proposals you want. If the **Pending** tab appears, review its contents. Compare references, functions, addresses and formats with the manufacturer’s manual. Check scale and offset for digital readings too, when documented.

3. If grouped or individual reading mode and the pause between transactions are proposed for the device, check that they are documented and select only the settings you want to include. A pause between transactions is not the sampling period.

4. To review the pause between transactions, for example, select **Request review**, enter your request, select **Send to Lirki** and check the proposal before adding it to the draft.

5. Select **Edit control**. For register writes, choose **Numeric input**, **List of options** or **Action button**. For coils, use **Switch**. Check the allowed values, where the control appears, whether it prompts for confirmation and which reading provides feedback. You can try the control in the preview without sending commands. Select **Save changes** to return to the table.

6. With the write selected, choose **Add feedback readings** if available to include the missing readings. For an existing write, **Update presentation only** keeps the identifier and register unchanged.

7. Select **Review changes** and check the destination and changes. If there are presentation updates or changes to the mode or pause, select **Apply to draft**. If there are only new operations, select **Add to draft**. This does not execute writes or send configuration to the node.

Select **Save device**. The device remains in the draft. Then follow the save and confirmation sequence in [Add and configure nodes](#chapter-6) to apply the configuration to the node.

- [View readings and send commands](#chapter-9)
- [Use Lirki](#chapter-21)

## 9. View readings and send commands

In [**Network summary**](/?screen=overview), select the arrow on the Sector A node card. In the example, its Modbus device is at address 1. Find its configured temperature name under **Readings** on the **Overview** tab. With scale 0.1, the raw value 215 represents 21.5 °C. Compare **Last reading** with **Last activity**. The node may have transmitted after capturing the sample.

To check reading status, use the Modbus indicator at the bottom of the details. Hover over it or tap it on a touchscreen. If the next query fails, 21.5 °C remains the last valid value, not a new measurement. The row may show **No data**. To check when the temperature was recorded, open [**Historical data**](/?screen=visualization), [View historical data](#chapter-10).

### Check the write target

If the node has controls, the **Writes** section appears below **Readings** on the **Overview** tab. As a separate example, review a setpoint configured on another device and observe its destination and limits without touching the control or changing values.

> **Important**
>
> Before issuing a real command, check the node, device, value and possible physical effect.

A switch may send the command as soon as its state changes. Use **Apply** for values or options and **Run** for actions. An additional confirmation appears only when configured for that write. Check the result and any associated reading. Acceptance alone does not prove a physical change. If the result is unconfirmed, inspect the equipment before retrying.

In **Activity**, check the command date and result, including the verified value when available. In **Diagnostics**, check the data route, LoRa signal and last recorded failure if available.

- [Troubleshoot problems](#chapter-19)

## 10. View historical data

Open [**Historical data**](/?screen=visualization). Select the measurements or writes to inspect. On mobile, open **Data**; the number shows the current selection count. Choose the data and select **Done**. You can use **Search by name** and group **By node**.

For the Vega Clara example, select the Weather station wind. Under **Choose dates and times**, enter 14 December 2026 at 00:00 through 20 December at 10:30 CET and select **Show period**. Check the displayed range and the m/s unit. The last sample in the example is 6.4 m/s.

To export data, you need permission both to view readings and to export data.

Measurements appear on the chart and writes in a table. With measurements only, use **Download CSV**. When both measurements and writes are selected, **Measurements CSV** and **Writes CSV** appear. Exporting writes requires records in the table.

To keep the selection and period in this browser, open **Saved views**, select **Save current view**, enter a name and confirm with **Save view**. You can select the view again from that menu.

**If samples are missing**

If the chart says **No samples in this period**, keep the selection and try another period. Check the capture time and Server connection. A period without samples is not a zero value.

Ask **Lirki** for a point’s read attempts, a trend analysis or a CSV file. To schedule a private report, choose a point, a daily or weekly schedule and a local time. Check the time zone. The Gateway keeps the five most recent reports for each schedule. Ask Lirki to show your reports.

<!-- screen:manual-history | Weather station wind history from 14 to 20 December 2026 -->

- [Troubleshoot problems](#chapter-19)

## 11. Configure alarms and notifications

To manage rules and recipients, you need permission to view alarms and manage rules. Only an administrator can configure SMTP.

You can record alarms without setting up email, but every rule requires at least one recipient with a verified address. To receive email alerts, enter the mail server settings in [**SMTP settings**](/?screen=settings&section=smtp), select **Save settings**, enter the test recipient and use **Send test email**. Check that the message reaches the mailbox. If an address needs verification, save it in [**My account**](/?screen=settings&section=account). When it is pending verification and email delivery is available, select **Send verification link** and use the link in the message before choosing that recipient.

<!-- screen:manual-profile | Account email address and verification status | Personal information · Irene Alba · Contact · Email -->

In [**Alarm management**](/?screen=settings&section=alarms), open **Rules**, select **Create rule** and choose its source, condition, threshold where applicable and at least one recipient with a verified address. For an alarm when wind speed exceeds 6 m/s, choose the wind speed reading, select **Reading above the threshold** and enter 6 if the unit is m/s. Select **Enable rule** and then **Save rule**.

Use a safe test condition to check that the alarm opens in **Active** and then clears in **History**. If you configured email, inspect delivery status. Acceptance by the mail server alone does not guarantee mailbox delivery. Check [**Notifications**](/?screen=overview&panel=notifications) and their dates.

Recovery notification is optional. If enabled and email is configured, also check its delivery when the condition returns to normal.

**Delete a rule**

> **Important**
>
> Deleting a rule closes its open alarms and cancels pending alerts. Alarm history will be kept.

To delete a rule, select **Edit**, then **Delete rule**.

**Create a rule with Lirki**

To create a rule in the chat, ask **Lirki** to alert you when wind speed exceeds 6 m/s. Check the sensor, unit and recipients. A reading of exactly 6 m/s does not trigger this rule. If SMTP is missing, you can configure it and resume the rule or continue without email. Confirm each change separately and check the rule in [**Alarm management**](/?screen=settings&section=alarms).

In the Vega Clara example, 6.4 m/s exceeds the 6 m/s threshold. This comparison alone does not confirm that a notification was sent.

<!-- screen:manual-alarm | Active wind alarm in Vega Clara -->

- [Troubleshoot problems](#chapter-19)

## 12. Connect other tools

Each integration has its own permissions. To let someone turn external MQTT on and off without creating clients or changing BACnet/IP settings, grant only the permissions to view the status of external MQTT and to enable or disable it.

To select points when creating an external MQTT or MCP connection, you need permission to configure that service and manage its access and credentials. Only an administrator can authorise external writes or re-enable a service with existing write authorisations. Writing from the viewer is a separate permission.

External PostgreSQL is read-only. Creating the first client enables the service. This requires permission to manage access and credentials for PostgreSQL.

A write can change a physical device. Each external MQTT or MCP grant can include up to 256 readings and 256 writes. At least one point is required in total. Identity or catalogue changes may require points to be authorised again. Revoking an MQTT, PostgreSQL or MCP grant removes the client’s permission to use it. To revoke an MQTT, PostgreSQL or MCP grant, open its details, select **Revoke access** and confirm.

### BACnet/IP

In [**Settings**](/?screen=settings&section=home), open [**BACnet/IP**](/?screen=settings&section=bacnet) and the [**Service**](/?screen=settings&section=bacnet) tab. Check **Enable BACnet/IP**, select LAN interfaces with IPv4 and enter **Device name**, a unique **Device instance** and the **UDP port**.

<!-- screen:manual-bacnet | BACnet/IP device and network interface settings | Service · Disabled · Device instance · 1001 · UDP port · 47808 -->

With the service enabled, if you select any writes and check **Allow writes only from authorized IP addresses**, enter at least one authorised client IPv4 address in **IPv4 addresses with write access**. The list accepts up to 16 valid IPv4 addresses, separated by commas. This list is not required for read-only access. Without the restriction, any computer with BACnet/IP access can write enabled points.

If you have unsaved changes, select **Points** on the same screen to keep them. On the **Points** tab, for each selected point check **Publish** for readings or **Allow** for writes. Select **Save changes**. Check the service status and discover objects from the BACnet client.

To remove permissions, clear the read or write points that should no longer be exposed and save. You can also disable the service. Check from the client that the removed access no longer works.

### External MQTT

For an existing Server, confirm with its administrator that external MQTT is prepared and TCP 8885 is allowed.

1. In [**Settings**](/?screen=settings&section=home), under **Integrations**, open [**External MQTT**](/?screen=settings&section=external-mqtt). If prepared but not yet active, select **Enable external MQTT**. Then select **Grant access**.
2. Enter **Access name** and choose the required **Readings** and **Writes** by node and device. **Select all** applies to its list. With a filter, selecting or clearing **Select results** changes the matches and keeps the selection outside the filter. Check the proposed client ID before you create the grant. **SCADA** might be assigned `scada` or, if that ID is taken, `scada_2`.
3. Select **Grant access**. Save the password shown only once, then select **I’ve saved the password**. If it is lost, revoke the grant and create another.

<!-- screen:manual-external-mqtt | MQTT connection and authorised external access | Running · MQTT server with TLS · servidor.vegaclara.example:8885 · MQTT 5 · SCADA · Grant access -->

Under **Authorized connections**, open **SCADA** to check the connection settings and copy the topics. You can reopen these details at any time. The password is shown only when you create the grant.

Under **Connection details**, copy the Server hostname, TCP port `8885`, username and client ID. Download the CA certificate. Configure your client for MQTT 5 over TLS, use the CA to verify the Server certificate and enter the password you saved. In this example, both the username and the client ID are `scada`.

Under **Receive measurements**, expand the node and copy the topic for the variable. For a node named **Invernadero**, subscribe to one of the filters below. Wildcards cover only readings allowed by the grant.

| Subscription | Topic filter or topic |
| --- | --- |
| All readings | `scada/data/#` |
| Invernadero only | `scada/data/invernadero/#` |
| Temperature across all nodes | `scada/data/+/temp` |
| Invernadero temperature | `scada/data/invernadero/temp` |
| Invernadero humidity | `scada/data/invernadero/hum` |
| Invernadero pressure | `scada/data/invernadero/pres` |

Check for a fresh sample. If `quality` is anything other than `good`, `value` is `null`. If no samples arrive, check TLS, the grant and the topic.

Topics are assigned when you create the grant. **Depósito Norte** becomes `deposito-norte`. An unnamed node might use `nodo4` and a second Invernadero might use `invernadero-5`. The last segment identifies the reading, such as `temp1` or `temp2`.

If two devices on a node share the write ID `valvula`, the command and result topics distinguish `valvula-d1` from `valvula-d2`. Copy both topics from the same action.

Renaming a node or switching languages preserves its topics. Reauthorise affected points after replacing equipment or changing the catalogue.

**Send commands** appears only if the grant allows writes. For the pump, subscribe to `scada/result/invernadero/bomba` first, or use `scada/result/#` for all results.

> Check that it is safe to operate the output.

Use QoS 1 without retention and UTF-8 JSON containing `request_id`, `expires_at` in Unix UTC seconds and `value`. Expiry must be in the future and at most 300 seconds after receipt.

This example is for a Boolean output. Replace the expiry time and request ID before sending.

`{"request_id":"riego_27","expires_at":1800000060,"value":true}`

Then publish to `scada/set/invernadero/bomba`.

Match the `request_id` in the result to your request and check `state`. For example, a result containing `"request_id":"riego_27"` and `"state":"confirmed"` means the device acknowledged the write on the bus. A `queued` command is still waiting. Only `verified` means a linked reading confirmed the value.

The broker acknowledgement confirms receipt, not execution. Check the result message to learn whether the device confirmed or verified the action. Reuse `request_id` only for an identical request. If the result is uncertain, check the physical state before retrying. Test only granted permissions.

**Existing grants.** If the topics start with `modulinkr/v1/`, keep your current credentials and messages. Each grant uses one topic format. For readings, subscribe to `modulinkr/v1/{client_id}/measurements/{point_key}`. For writes, use the write key and subscribe to `modulinkr/v1/{client_id}/results/{point_key}` before publishing to `modulinkr/v1/{client_id}/commands/{point_key}`.

Replace `{client_id}` and `{point_key}` with the client ID and point key shown in the grant details. Read and write keys are different.

Disabling the service retains permissions. Revoking access blocks new requests using those credentials. A command already delivered to the Gateway may finish.

### Read-only PostgreSQL

**View the latest measurements in DBeaver**

Use the computer where you’ll run DBeaver. In [**Settings**](/?screen=settings&section=home), under **Integrations**, open [**External database access**](/?screen=settings&section=external-database).

> Keep the private key on this computer. Never paste it into the web interface or send it to anyone. The `.pem` file has no passphrase. Restrict access to your account.

1. Select **Grant access** and enter **DBeaver** in **Tool name**.
2. Select **Save key**. Your browser generates a key pair. Check that the `.pem` file has downloaded, then select **I’ve saved the private key**. ModuLinkr receives only the public key. If you already have a key pair, select **Use an existing key** and paste the public key into **SSH public key**. Use an OpenSSH public key, either Ed25519 or 3072 to 8192-bit RSA.
3. Select **Grant access**. Save the PostgreSQL password now. It’s displayed only once. If you lose it, revoke this connection and create another one.

If you reopen the DBeaver entry, use the password you saved when you created it.

<!-- screen:manual-external-database | Read-only PostgreSQL access and SSH tunnel settings | PostgreSQL · 127.0.0.1 · 5432 · SSH · servidor.vegaclara.example · 2222 -->

**Set up the connection in DBeaver**

1. Create a **PostgreSQL** connection and choose **Host**. Enter exactly `127.0.0.1` for the host and `5432` for the port. Copy the database name, username and password from the **PostgreSQL** section.
2. Select **+**, then **SSH**. Enter the host, port and username from the **SSH** section. Choose public key authentication and select the private key file you saved on this computer.

> Before accepting the first connection, compare the SHA-256 fingerprint in DBeaver with the SSH host key fingerprint shown in ModuLinkr. If they differ, cancel and contact the Server administrator.

3. Select **Test Connection**. If the test succeeds, save the connection. If it fails, check that you used the correct username in each section and that your private key matches the registered public key.
4. In ModuLinkr, copy the query under **Latest measurements**. Open an SQL editor for this connection, paste the query and run it. Check the timestamps and values. If the query returns no rows, check that the Server has received measurements. Once you’ve saved the password, select **I’ve saved the password**.

The grant provides read-only access to four views, `measurements`, `catalog`, `events` and `alarms`. SSH encrypts the connection. PostgreSQL uses SCRAM inside the tunnel. Keep port 5432 closed to the Internet. To remove access, open the DBeaver grant, select **Revoke access** and confirm. This closes its SQL sessions.

### MCP for external assistants

**Check the temperature from an assistant**

In [**Settings**](/?screen=settings&section=home), under **Integrations**, open [**MCP**](/?screen=settings&section=external-mcp). If prepared but not yet active, select **Enable MCP**. The **Enabled** status tells you the service is running. To retrieve a reading, connect the assistant and grant it access to that reading.

If you lack permission, ask an administrator to authorize the connection for your account.

<!-- screen:manual-external-mcp | MCP service status and authorised clients | Enabled · Authentication · OAuth 2.1 · Add application -->

1. Copy **MCP server URL** and paste it into your assistant’s MCP server settings. The assistant must support remote MCP servers and OAuth sign-in for this procedure.
2. Start the connection in the assistant. When ModuLinkr opens, sign in with the account you intend to use. Check the application name and redirect URI. Cancel the request if you don’t recognise the destination.
3. Under **Readings**, find **Sensor Ambiental** and select **Temperature** only. Leave historical queries and writes unchecked. Review the account and permissions before selecting **Authorize**.
4. Return to the assistant and ask “What’s the latest temperature reading from Sensor Ambiental, and when was it taken?” Compare the value, unit and timestamp with the node’s last reading in ModuLinkr.

Under **Authorized connections**, open the application. Check the account, authorised points and last activity, if available. To revoke just this grant, select **Revoke access** and confirm.

**Troubleshoot the connection or query**

- **The assistant asks for a client ID.** In MCP, select **Add application** and enter the assistant’s name. Paste the exact address supplied by the assistant into **Redirect URL**. Check the account under **User account**. Select the reading and choose **Authorize**. Copy the client ID and any OAuth settings the assistant requests. Reconnect and sign in with that account. Registering the application alone does not grant access to data.
- **The application isn’t listed.** Clear the filter. If the list is empty, ask whoever manages MCP access to register the application. If the list fails to load, check the Server connection and try again.
- **The authorisation page doesn’t open.** Check the full service URL and confirm that the assistant supports OAuth. If the request has expired, start a new one in the assistant.
- **The query returns no temperature.** Check that the signed-in account has access to **Temperature** and that the node has a recent reading. If the device or catalogue has changed, review the grant for that point.

**Connect an automation**

Select **Connect automation**, enter the program name, select the points it needs and choose **Authorize**. Use a separate set of service credentials for this program. Copy the client ID and store the secret in the automation’s credential store before leaving the page. The secret is shown only once. Never share a personal account.

**Administration and permissions**

If the app is already listed under **Use registered application**, select it, name the connection and choose the account and points. If you can grant access on someone else’s behalf, check the selected account before you authorize access.

Select **Readings** and **Writes** separately. **Select all** applies to each list. With a filter active, **Select results** selects or clears the matching points in that list and preserves selections outside the filter. A read-only application offers no write points. If the application needs history, select at least one read and enable **Allow history and statistics queries**. Removing the last read clears and disables the checkbox.

The Server administrator sets up the service, its PostgreSQL connection and HTTPS access to `/mcp` and `/.well-known/oauth-protected-resource/mcp`. Check that the discovery document identifies the correct resource and issuer.

Configure OAuth in the client. For a user account, sign in using a registered redirect URI and PKCE. An agent uses its service account with `client_credentials`. The client obtains and presents the token. Request the basic `modulinkr.mcp.read` scope. Writes also require an application with writes enabled, a request for `modulinkr.mcp.write` and permission for each write point.

To check without operating a device, use `list_points` and `get_latest_reading` if read access is granted. For write-only access, use `list_write_points`. Disabling MCP retains grants and blocks pending requests. A command already collected by the Gateway may finish.

For each authorized reading, use `get_network_status` to check the node’s status and `get_lora_signal` to check its last direct LoRa reception. Totals include only nodes with authorized readings. Check the age of the signal. Missing RSSI or SNR values are reported as unknown.

- [Manage users and permissions](#chapter-13)

## 13. Manage users and permissions

As an administrator, open [**Users and access**](/?screen=settings&section=users) in [**Settings**](/?screen=settings&section=home) and select **Create user**. Enter the required details, profile and **Permissions** exceptions. Choose **Email link** if available or **Temporary password**. Review the details and select **Create user**.

The account details open when creation is complete, even if the username appears in lower case. If you chose **Temporary password**, look for “User created successfully.” Share the password securely. The user must change it at first sign-in.

If you chose **Email link**, check the delivery status. If the screen shows “User created. The activation link was sent,” ask the user to open the link, verify their email address and set a password.

If you see “User created. The activation link could not be sent,” the account already exists. Check the email address and SMTP settings. In the account details, open **Security** and select **Resend activation link**. This sends another email without creating a second account.

If the request is still pending, select **Check status** to see the result without submitting the request again. If you see “The user could not be created,” review the reason and correct the details before trying again.

### Compare profiles and adjust permissions

Select **Compare profiles**. On a phone, select **Profiles** and scroll the table horizontally. Expand an integration to see its permissions.

New **Viewer** accounts can view readings, historical data, alarms, diagnostics and the status of each integration. They can also export data. **Operator** accounts can additionally send write commands, restart nodes and acknowledge alerts.

Existing accounts retain their previous permissions through individual overrides where necessary. Open **Permissions** in the account details to compare effective access with the profile. For each permission you can delegate, choose **Use profile**, **Allow** or **Deny**. You cannot grant yourself additional permissions.

A padlock marks administrator-only actions. These include restoring backups, configuring SMTP, managing accounts, profiles and security policies, resetting the system and authorising external writes.

### Restore or change access

To recover access, request a link from the sign-in page or ask an administrator to reset the password.

To edit an account, select it, change its details or permissions and select **Save changes**.

To deactivate it, save or discard pending changes and select **Disable account**. The account will lose access and its sessions will close. Review the notice before confirming. To restore access, use **Enable account**. Preserve an administrative recovery path. If management is unavailable or read-only, check permissions and identity-service availability. An old list does not prove current state.

### Delete an account

> **Important**
>
> Deletion is irreversible and affects every Gateway on this Server. Sessions are closed and personal data and Lirki conversations are deleted. Measurements and the activity log are retained.

You need administrator permission to delete an account. Select it, save or discard any pending changes and select **Delete user**. Review the consequences, type the exact username and confirm with **Delete user**. You cannot delete your own account, the original administrator or the last active administrator. If a Gateway is offline, its personal data remains pending deletion until it reconnects. Use **Refresh status** to check.

<!-- screen:manual-users | Installation users and access list -->

- [Configure security and certificates](#chapter-14)

## 14. Configure security and certificates

In [**Certificates**](/?screen=settings&section=certificates), identify the Gateway, Server or device certificate and check its issuer, validity and covered addresses. A shared certificate can affect the API, external MQTT and sign-in. Before changing it, check the key and client trust.

<!-- screen:manual-certificates | Certificates and validity dates | Gateway dashboard · Expiration · Dec 20, 2027, 10:30 AM · Valid -->

### Renew a certificate

For an existing certificate use **Renew now**. If the viewer has no certificate yet and the option is offered, use **Prepare certificate**. For a certificate authority use **Prepare change**. When enabled, use **Validate certificate** and then **Install certificate**. Check the affected connections. Do not accept an unexpected fingerprint without verifying its origin. A supernode may have a different procedure.

- [Configure the Gateway](#chapter-4)

## 15. Personalise ModuLinkr

With configuration permission, open [**Settings**](/?screen=settings&section=home), [**Appearance**](/?screen=settings&section=appearance) and **Language**. Selecting a language saves it for the Gateway and its display and reloads the viewer. You can also change the colour mode in [**Appearance**](/?screen=settings&section=appearance). In [**My account**](/?screen=settings&section=account), review personal details and security.

<!-- screen:manual-appearance | Theme and colour preview | Color mode · Language · English · Palette · Font -->

### Check the time zone

In [**Time zone**](/?screen=settings&section=timezone), check the zone and use **Save time zone** if you change it. It affects newly scheduled node updates. In [**About ModuLinkr**](/?screen=settings&section=about), view the version, licence and third-party notices.

- [View historical data](#chapter-10)

## 16. Update the system and devices

> **Important**
>
> The 1.0.0 viewer cannot install 1.1.0 directly. Do not use the first-time installer to update an existing Gateway.

**Update from version 1.1.0**

Version 1.2.0 changes the updater on the host. Before continuing in the web interface, have the administrator of each host follow the procedure under “Renovar el actualizador del anfitrión” in `shared/protocol/software-updates.md`.

> Before extracting `update-tools.tar.gz` for version 1.2.0, verify the signature on `SHA256SUMS` using a trusted public key obtained through an independent channel. Check the package checksum against the signed file. Stop if either check fails.

1. Refresh the Server updater first. Use the `refresh native server` operation for a native installation or `refresh compose server` for Docker Compose.
2. Install the Server package from the web interface. Check that the Server is receiving readings before you continue.
3. Only then refresh the Gateway updater using `refresh native gateway` or `refresh compose gateway`, depending on how the Gateway was installed. The Raspberry Pi image uses native mode.
4. Install the Gateway package from the web interface. Check the installed version and verify that the Gateway and Server can communicate.

New installations already include the required updater.

Check the account details to see whether you retain permission to install Gateway updates immediately. Scheduling an update or updating the Server requires the corresponding update permission.

In [**Settings**](/?screen=settings&section=home), open **Operation** and select [**Updates**](/?screen=settings&section=updates). Check running and scheduled operations first. Compare the installed and available versions for the Server, Gateway, LoRa radio and nodes.

Select **Check for updates** or turn on **Check for updates daily**. Check the component, version, requirements and release notes. Back up your system and plan for downtime. **Download** prepares the package and verifies its integrity. To update the Gateway or Server, select **Install** and confirm the installation separately. The Gateway may restart the viewer and communications. The Server may temporarily stop its services.

Before downloading the update and again before stopping services, the Gateway checks free space on each volume. It allows for temporary files, recovery and storage for readings. With Docker Compose, it also allows for the new image. If space is low, free the indicated amount on the specified volume without deleting pending readings, then try again.

The Gateway verifies the signature, download size, extracted size and SHA-256 digest. If verification fails, stop and check the package source and version.

> **Couldn’t verify the node firmware.** The file may be damaged or signed with a different key. Installation was blocked for security reasons.

<!-- screen:manual-updates | Component update status | Gateway · Installed · 1.2.0 · Available · 1.2.0 -->

In the **Nodes** row, select **View nodes** to open **Update nodes**. On mobile, tap the arrow in that row. If you can install firmware but lack network read access, use the **Via USB** tab.

### Update nodes over USB

> **Important**
>
> If the base has an external power supply, disconnect it before connecting the USB cable.

USB powers the Atom and its base. Sensors may have their own power supply. Under [**Via USB**](/?screen=settings&section=updates&tab=usb), connect the Atom to your computer with a USB data cable. Select **Select node via USB** and allow access to the port. To switch devices, select **Change node**. If your browser does not support Web Serial, use Chrome or Edge on a computer. You can also update over the network if your permissions allow it.

> **Important**
>
> Keep the USB cable connected and this tab open until the update finishes.

Check the node identity and versions. If the base is incompatible, as with the ASR6501, stop and check its model number. For a compatible RAK radio, select **Update RAK radio** only if an update is needed and the action is available. Once the radio is accepted and a different node version is available, select **Start update** and check the result.

### Update over the network

> **Important**
>
> Before scheduling a network update, review its effects. The reservation affects the entire LoRa network, including nodes outside this update. Sampling will pause during the reservation. There will be a gap in the history. Pending samples will be kept.

Under [**Over the network**](/?screen=settings&section=updates&tab=mesh), select the nodes. The Gateway chooses a delivery path via direct LoRa, a LoRa repeater or NB-IoT. If the image is missing, check the package status on the overview page.

If you leave the radio unreserved, nodes keep taking readings and the usual duty cycle limit applies. Select **Reserve the radio for firmware updates during the scheduled window** to pause readings during the update. Reserving the radio alone leaves the limit in place.

You can select **Allow transmission above the usual duty cycle limit** only on an isolated test bench explicitly enabled for this purpose. Reserve the radio first. Faster transmission starts within the scheduled window once every device that can transmit has confirmed the reservation. It stops if any confirmation is lost.

Clearing the reservation also clears and disables faster transmission. Automatic installation is a separate setting. Pausing, cancelling or completing the update releases the radio and resumes readings. The same happens when the scheduled window ends.

Select **Set schedule**, choose a time window and select **Review update**. Check the reservation before selecting **Schedule**. To decide later, select **Save draft**.

Open **View progress**. Only nodes that have confirmed startup count as updated. **Waiting for connection** means there is no communication path yet. If you see **Unconfirmed**, select **Check version** to retrieve the latest version reported to the Gateway before retrying.

### Gateway USB radio

The Gateway LoRa radio is separate from the node’s RAK radio. Updating it interrupts the LoRa network. Leave it connected to the Gateway over USB. In the **LoRa radio** row, select [**View details**](/?screen=settings&section=updates&tab=radio). Check the versions and select **Update radio**. If the radio does not respond, use **Recover via software** to reinstall the firmware. To check the USB port and connection, open [**Gateway LoRa radio**](/?screen=settings&section=radio) under **ModuLinkr network**. If the outcome is unclear, verify the device identity and version before retrying.

<!-- screen:manual-radio | Firmware version on the Gateway’s LoRa radio | Radio firmware · Installed · 1.0.0 -->

### Check update history

Select **All updates** to return to the overview. Under **History**, select **View all** and open [**Update history · Over the network**](/?screen=settings&section=updates&tab=history). Select **Archived** to review archived campaigns.

The catalogue retains the latest result for each component and the current schedule. Recent USB attempts come from the Gateway log. The radio service keeps up to eight operations in memory. Restarting the service can clear that history.

- [Inspect diagnostics and operations](#chapter-18)

## 17. Create and restore backups

Choose the device to back up. To recover a Server, first check whether you can sign in. To restore the Gateway, open the setup wizard.

[Restore from a backup](../setup/en.md#chapter-2)

### Create and schedule backups

In [**Settings**](/?screen=settings&section=home), open [**Backups and recovery**](/?screen=settings&section=backups) and the [**Backups**](/?screen=settings&section=backups) tab. Choose the Gateway or Server. If Server SSH authorisation is requested, check access. To include node changes awaiting synchronisation, select **Encrypt backup** for the Gateway backup before creating it. If encrypting the backup, enter and confirm the password and store it separately. Select **Create backup**.

When creating a manual Server backup, the screen shows **Backup recovery fingerprint**. Copy its 64 hexadecimal characters at that moment and store them separately with the Server identification and date. The saved backup list does not show the fingerprint. It is the SHA-256 fingerprint of the Server public signing key, not the file hash or an SSH or TLS fingerprint.

Before scheduling Server backups, create a manual one and retain the fingerprint in this way. It applies to automatic backups when the same signing key is used. If the key changes, verify the change with the responsible person through an independent channel, create a new manual backup to record the new fingerprint, and retain the old fingerprint to identify older backups.

If you can create backups, you can download those you created in the current session. Administrators can view all saved backups. Only administrators can restore them.

In **Saved backups**, check the equipment and date, then select **Download**.

For automatic backups, configure [**Network storage**](/?screen=settings&section=backups&tab=schedule) for each component and save the details. In [**Schedule**](/?screen=settings&section=backups&tab=schedule), choose the component and select **Enable automatic backups**. Set the frequency, time, time zone and number of backups to retain. To include pending node changes in automatic Gateway backups, select **Encrypt backups** in the schedule, enter and confirm the password if requested and store it separately. Select **Save changes**. Check **Last backup created** and **Last backup delivered**, and verify that the backups are accessible.

<!-- screen:manual-schedule | Backup schedule | Inactive · Network storage · No destination · Schedule -->

<!-- screen:manual-backup | Backups and recovery page in settings -->

### Check a node backup

> **Important**
>
> USB powers both the Atom and its base. Disconnect the external power supply from the base before connecting USB. Leave it disconnected while USB is in use.

Connect the Atom by USB to the computer running the browser. In [**Settings**](/?screen=settings&section=home), [**Nodes**](/?screen=settings&section=nodes) and [**Edit node**](/?screen=settings&section=nodes&tab=edit), choose **Via USB** and select **Read settings**. A network read omits credentials. If there are differences or the backup is missing, check the node identity and which version you want to keep. When offered, **Save node configuration** sends the node’s current configuration to the Server and may remain pending synchronisation. **Apply Server backup** overwrites the node configuration over USB with the complete Server backup. Keep USB connected until you have checked the result and synchronisation.

### Restore the Server from a session

In [**Backups and recovery**](/?screen=settings&section=backups), open [**Restore Server**](/?screen=settings&section=backups&tab=restore). This replaces Server data, not Gateway data. Restoring disables MCP and removes its grants. Review the integrations and grant access again only where needed after recovery.

<!-- screen:manual-restore-server | Restoring the Server while signed in | Backup source · File · Network storage · Check backup -->

### Recover the Server from the sign-in screen

Before you need recovery, sign in with an administrator account and open **Backups and recovery**, then **Restore Server**. Select **Generate code** and store it outside the Gateway: it is shown only once. If a code already exists, **Replace code** requires confirmation, invalidates the previous code and ends any open recovery session. If generation cannot be confirmed, check the status before trying again.

If the identity provider does not respond and the sign-in screen offers [**Recover Server**](/recover-server), open that option. If the option does not appear or you do not have the recovery code, consult the person responsible for the installation to recover access. This procedure cannot be unlocked with the initial code, personal second-factor codes or the backup fingerprint. If you have the code, enter it in **Gateway recovery code**, click **Continue**.

<!-- screen:manual-recovery | Gateway recovery code field for restoring the Server -->

### Verify the backup and restore the Server

> **Important**
>
> Before restoring or reconnecting equipment, identify the LoRa radio and each node base. Check that their radios and antennas support the band in the backup. If they cannot be identified or the band does not match, stop recovery.

> **Important**
>
> Restoring replaces Server data, disables MCP and removes MCP access grants. Check the target and keep a copy of any data you need before confirming.

1. Choose **File** or **Network storage** as the source. For **File**, click **Select file** and choose the backup. For network storage, choose a backup from the list if the destination is saved. Otherwise enter its details, select **Find backups** and choose the backup.
2. Select **Check backup**. If encrypted, enter the password and select **Check backup** again. In the summary check the component and date, and that the displayed version matches the Server version. If needed, use an installer of that same version.
3. Check that the saved fingerprint matches the signing key used for that backup. If you have no trustworthy reference, do not confirm the restore. Enter its 64 hexadecimal characters in **Backup recovery fingerprint**.
4. Choose the original installation type in **Server installation type**. Enter the destination in **Host name or IP address for SSH** and verify SSH access as described in setup [Check SSH access](../setup/en.md#chapter-7).
5. In **Server host name or IP address**, use the address the Server had when the backup was created.
6. Select **Review restore**. Check the destination and scope and only then confirm **Restore Server**.
7. If equipment recovery appears, follow its instructions and wait for the final result. Connections may remain suspended until that phase is complete.

After restoring the Server, check services, equipment and integrations. External MQTT and PostgreSQL grants are excluded from the exported Server backup and must be recreated. For MQTT, check the broker certificate and CA. For PostgreSQL, compare the SSH fingerprint of the tunnel host. To restore the Gateway, follow setup [Restore from a backup](../setup/en.md#chapter-2).

- [Inspect diagnostics and operations](#chapter-18)

## 18. Inspect diagnostics and operations

Running advanced diagnostics requires permission to view diagnostics and to run advanced checks.

If [**Network summary**](/?screen=overview) reports an issue, select **View details** on the [**Gateway**](/?screen=settings&section=system&equipment=gateway) or [**Server**](/?screen=settings&section=system&equipment=server) card. In **System status**, locate the affected service. For a node, see [View readings and send commands](#chapter-9). The count separates failures and unknown states, excludes disabled optional services and counts disabled core services.

In [**Settings**](/?screen=settings&section=home), open [**Logs**](/?screen=settings&section=logs). In [**Network events**](/?screen=settings&section=logs), look for the time in the timeline and compare the equipment, operation and result. If the date is outside the visible entries, select **Show earlier entries**.

Open [**Gateway diagnostics**](/?screen=settings&section=logs&tab=diagnostic). On smaller screens the tab is labelled **Diagnostics**. It loads the current log entries when you open it. The **Auto-scroll** checkbox below the list is unchecked by default, so the list stays still while you read.

Enter a service name or part of a message in **Search diagnostics**. Each change to the search refreshes the matches. Compare the timestamp, source and message.

Select **Auto-scroll** to follow the log. New entries appear at the top of the list. Clear the checkbox to keep the current lines and your place in the list. The Gateway continues to log activity.

If you have permission to export data, select **Download visible logs** to save the entries currently listed.

To view live Gateway events, open [Diagnostics](/?screen=settings&section=diagnostic), select the Gateway and start monitoring. Filter by component or severity and stop monitoring when you finish.

<!-- screen:manual-diagnostic | Filters for live Gateway events | Gateway · USB node · Modbus · Monitoring stopped · Start monitoring -->

### Troubleshoot a node over USB

> **Important**
>
> USB powers both the Atom and its base. Disconnect the external power supply from the base before connecting USB. Leave it disconnected while USB is in use.

To monitor a node in real time, connect the Atom by USB to the computer running the browser. In [**Settings**](/?screen=settings&section=home), open [**Diagnostics**](/?screen=settings&section=diagnostic), choose [**USB node**](/?screen=settings&section=diagnostic&tab=usb), select **Add node via USB** and authorise the port. If another application holds the port, close it. When finished, use **Stop monitoring**.

In [**Settings**](/?screen=settings&section=home), open [**Quarantine**](/?screen=settings&section=quarantine) and inspect retained samples, their capture dates and reasons. A retained sample is distinct from one incorporated into history. Check its state before treating it as stored.

- [Troubleshoot problems](#chapter-19)

## 19. Troubleshoot problems

Find the symptom and note the time and device involved. If the problem persists, check the device diagnostics and the status of the last operation.

### Can’t reach the Gateway

Check power, network, HTTPS address and certificate. Reopen the verified address.

### History is missing

Check the Server connection and [**Historical data API**](/?screen=settings&section=database). Query the interval again.

### A node is missing

Check power, radio, identity and last communication. Refresh the overview.

### Modbus reading fails

Check device power, the A/B pair, signal common, terminations, address and serial settings. Compare function and register with the device manual before querying again.

### The browser cannot detect the Atom over USB

Use Chrome or Edge on a computer, check the data cable and free the port before selecting it again.

### Write is unconfirmed

Inspect the device and check its physical state before retrying the command.

### No email alert

Check SMTP, the verified recipient and delivery status. Send a test message if appropriate.

- [Inspect diagnostics and operations](#chapter-18)

## 20. Reference and glossary

- **Server.** A computer or deployment that stores history, manages identity and hosts the core services and enabled integrations.
- **Gateway.** Equipment connecting the LoRa network to the viewer and Server.
- **Node.** Field equipment that reads Modbus devices and communicates their data.
- **Supernode.** A node with NB-IoT that can also forward received data.
- **Modbus device.** Field equipment responding to reads or writes on the bus.
- **RS-485 bus.** Shared device link. The A/B pair carries data and the common conductor provides the signal reference.
- **Termination.** Matching at the bus ends to reduce signal reflections.
- **Modbus address.** The device’s Modbus address and the node ID are independent. They can have the same number.
- **Register.** Addressable data defined by the manufacturer.
- **Catalogue.** Current definition of devices, readings and writes.
- **Reading.** A data query.
- **Write.** A write command that can change a device.
- **Capture.** The time the node sampled the device. The Server also records when it received the sample.
- **Quality.** The sample state indicating whether the reading is valid, has an error or could not be determined.
- **Last valid value.** Most recent valid reading, which can predate the latest attempt.
- **History.** Samples retained by the Server.
- **Certificate.** Identifies a service or device.
- **Certificate authority.** Signs certificates. The client checks the signature and whether it trusts the authority.
- **Fingerprint.** A value calculated from a key, certificate or file. Compare it with a reference obtained through an independent channel. To restore the Server, use the SHA-256 fingerprint of its public signing key. The file hash cannot be used for this step.

The console accepts Modbus addresses 1 to 247 and RAW frames up to 256 bytes including CRC. External MQTT and MCP allow up to 256 points per list and access. Limits for a particular operation appear during configuration. Units and scales depend on the device and catalogue.

- [Add Modbus devices](#chapter-8)

## 21. Lirki · Look up data or request a change

Open **Lirki** to search the manual or check data you have permission to view.

Lirki checks the same permissions as the viewer for every query and action.

> **Important**
>
> ModuLinkr sends your request and relevant context to the configured provider. This context may include screen and field names, catalogue names and excerpts from the manual. API use may incur charges.

### Set up the AI provider

If you have permission to configure AI, open [**AI assistant**](/?screen=settings&section=ai), choose **Provider**, enter the **AI model** and **API key**. If you choose **Other (OpenAI-compatible)**, also enter the **Provider URL**. Select **Test and save**.

Without that permission, the screen is read-only. Use the designated fields for keys and passwords. Never type them in the chat.

### Look up data or request a change

Ask how to make a change for step-by-step instructions. To have Lirki make the change, provide any missing details and check the target and the expected effect before confirming in the chat. Review each suggestion and decide whether to accept it. Change the IP address or Wi‑Fi network in [**Settings**](/?screen=settings&section=home). Either change may interrupt your connection to the Gateway.

<!-- screen:manual-lirki | Lirki with suggested questions and provider notice -->

In Vega Clara, ask for the latest temperature in Sector A. Compare the value and time with the node details. If the sample is missing, check when the last valid reading arrived.

- [View readings and send commands](#chapter-9)
- [Add Modbus devices](#chapter-8)
- [Configure alarms and notifications](#chapter-11)
