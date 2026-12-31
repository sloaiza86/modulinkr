# Setting up ModuLinkr

## 1. Start a new installation

Once the Gateway is installed, start setup to install a Server or link an existing one.

### Before you start

| Device | Requirement |
| --- | --- |
| Gateway | Gateway powered on with the setup wizard open in your browser. |
| Raspberry Pi | HDMI monitor to read the code and check the TLS fingerprint on the console. |
| New Server | Access to the target host’s console to check its SSH identity. |

[Install ModuLinkr on Raspberry Pi](../installation/en.md#chapter-3)

### Choose the language and continue

1. Choose the language and select **Start a new installation**.
2. Read the information in **ModuLinkr license** and select **Continue**.

<!-- screen:setup-entry | Language choice and options to start or restore an installation -->

- [Check the Gateway connection](#chapter-3)
- [Obtain the setup code and configure LoRa](#chapter-4)
- [Choose how to install the Server](#chapter-5)

### If you already have a backup

[Restore from a backup](#chapter-2)

## 2. Restore from a backup

> **Important**
>
> A restore replaces Gateway data if you select only that device, or Gateway and Server data if you select both. Check origin, date, version and destination before confirming. If a backup is encrypted, have its password ready. Restoring the Server also requires the recovery fingerprint saved separately. This fingerprint differs from the Gateway TLS certificate fingerprint and the Server SSH host-key fingerprint. If you use SFTP for storage, its SSH fingerprint identifies the storage destination and must be checked separately.

Before restoring or reconnecting equipment, identify the Heltec and each node base. Check that their radios and antennas support the band in the backup. If they cannot be identified or the band does not match, stop recovery.

The Server recovery fingerprint identifies its public signing key. It consists of 64 hexadecimal characters (SHA-256). For any backup, including an automatic one, use the fingerprint that was current when the backup was created. If you have no trustworthy reference, do not confirm the restore.

### Start the restore wizard

Choose the language and select **Restore from a backup**. Read the information in **ModuLinkr license** and select **Continue**.

### Check and restore backups

1. Once you’ve completed sections [Check the Gateway connection](#chapter-3) and [Obtain the setup code and configure LoRa](#chapter-4), select **Gateway only** or **Gateway and Server**.
2. Prepare the Gateway backup and, if restoring both devices, the Server backup as well. For each backup, select **File** or **Network storage**.
   - For network storage, if the destination is saved, choose a backup from the list. Otherwise enter its connection details, select **Find backups** and choose the backup.
   - Select **Check backup**. If asked for the password, enter it and select **Check backup** again.
   - Check the displayed date and use the backup information kept separately to identify the equipment and version.
3. Once the backups have been checked, select **Continue**. In **Server installation type**, choose the original installation type and enter the SSH destination in **Host name or IP address for SSH**. Set up access as in [Check SSH access](#chapter-7), whether restoring only the Gateway or both components.
4. In **Server host name or IP address**, enter the Server address.
   - To restore it, use the address it had when the backup was created and enter in **Server backup fingerprint** the 64 characters saved separately for that backup.
   - When replacing the Gateway, retain its previous HTTPS address if the wizard requires it.
   - To restore the Server, check that its version matches the backup. Use an installer of that same version.
5. Select **Restore**, review the scope and effect, and confirm with **Restore** in the dialog only if they are correct. When restoring both, the Server is restored first and then the Gateway. Restoring only the Gateway relinks it to the existing Server without replacing its data.

If equipment recovery appears, select **Verify device registry**. If it cannot be verified, the wizard offers **Re-enroll devices**. This issues new credentials and preserves device records and history. Review the effect before confirming. Connections remain suspended until that phase is complete. If the connection is lost, check status before repeating. Review integrations after restoration as described in [Create and restore backups](../manual/en.md#chapter-17) of the user manual.

<!-- screen:setup-recovery | Selection of backup scope and source in the recovery wizard -->

## 3. Check the Gateway connection

The setup wizard displays the platform, address and network status. If you use Docker Compose, check the host network and USB access.

On Raspberry Pi, if the display on the Heltec radio board shows the recovery access point details, connect your computer to that Wi-Fi network using the key shown and open the address on the display. In **Restore Wi-Fi connection**, enter the destination network details in **Wi-Fi network name** and **Network password**, then select **Connect to the network**. The access point connection may drop. Reconnect the computer to the destination network, open the address shown by the Gateway and check its status.

<!-- screen:setup-gateway | Gateway address and network status in the wizard -->

[Obtain the setup code and configure LoRa](#chapter-4)

## 4. Obtain the setup code and configure LoRa

The setup code has eight digits, lasts 15 minutes and is invalidated when used or after six failed attempts. It is neither the two-step verification code nor the password.

### Raspberry Pi

Connect a monitor to the Raspberry Pi via HDMI. Read the address, setup code and TLS fingerprint on the console. If the Heltec radio board already runs ModuLinkr firmware, its display may show the IP address and code. Check the fingerprint on the console or through another trusted, independent channel.

<!-- figure:07 | IP address and eight-digit setup code on the radio OLED -->

### Docker Compose

If you use Docker Compose, find the code and `TLS SHA-256` in the host command output.

### Linux

For native Linux, find the code and `TLS SHA-256` in the terminal where you ran the installer.

### Verify the Gateway’s identity

> **Important**
>
> Before entering credentials, compare the SHA-256 fingerprint of the Gateway certificate or its trusted authority, as applicable, with a trusted reference for the same Gateway, obtained from the Pi HDMI console, the container command output or another independent, trusted channel.

The `TLS SHA-256` value may correspond to a certificate authority. In that case, also check that the Gateway certificate has a valid chain to that authority and covers the access address.

If you cannot verify the above, lack a trusted reference or the fingerprint does not match, stop and do not enter the code or other credentials.

Enter the code in **Setup code** and select **Unlock Gateway**.

### Get a new code if yours has expired

When no setup session is active, the following procedures can retrieve the current code or generate another if it has expired or been invalidated.

On a native Linux PC, open a private terminal in the installation package directory and run `sudo bash ./install.sh --setup-code` without redirecting the output.

For a Gateway installed from the package, run the following command on the host with all four Compose files. The fourth file keeps the Gateway connected to the update service.

```bash
cd /opt/modulinkr-compose/deploy/gateway &&
sudo docker compose -f compose.yml -f compose.usb.yml \
  -f compose.installation.yml \
  -f compose.updates.yml exec -T gateway /usr/local/bin/modulinkr-gateway code
```

On Raspberry Pi you need administrative access to the Pi. Use a terminal with `sudo`, through an existing remote session or an HDMI display and a local keyboard on a suitable port. On Zero 2 W, use the OTG hub shared with the radio. Run this command. The service output appears on the HDMI console, not in the remote session. The OLED may show the code again if the radio is connected. Without administrative access, this procedure cannot renew it. If an installation is in progress, check its status before intervening.

```bash
sudo systemctl restart modulinkr-setup-console.service
```

### Prepare the Heltec radio board

On the “Prepare the Heltec” screen, the Gateway checks the radio over USB. If it’s ready, the Gateway leaves its firmware unchanged. If it doesn’t respond, check the USB data cable and port, then select “Check again”. A missing response does not tell you which board is connected.

<!-- screen:setup-heltec | Heltec status and assigned USB port | The radio did not respond · /dev/ttyUSB0 · Check again -->

If the firmware needs to be installed or updated, check the model printed on the board and trace the USB cable to its port. Confirm the Heltec WiFi LoRa 32 V3 model and port only if you can identify both. Select “Install firmware” or “Update firmware” as appropriate. The Gateway uses the bundled image. Keep the power and USB cable connected until the Gateway confirms the radio is ready after it restarts.

<!-- screen:setup-heltec-confirm | Model and port confirmation before firmware installation | Confirm that the board connected to /dev/ttyUSB0 is a Heltec WiFi LoRa 32 V3. The Gateway will replace its firmware with version 1.0.0 and restart the board. -->

Once the Gateway confirms the Heltec is ready, select “Continue to LoRa network”. Before selecting, enrolling or recovering equipment, read the printed model on the Heltec V3 and the node’s LoRa base. Check the label or manufacturer’s data to confirm that each radio and antenna supports the selected band.

<!-- screen:setup-heltec-ready | Heltec ready for LoRa network setup | Installed version 1.0.0 · Continue to LoRa network -->

### Set up the LoRa network

> **Important**
>
> EU868 requires a Heltec HF and CN470 a Heltec LF. For AS923, check the regional variant and base model. If the model is illegible or the band does not match, stop until the equipment and antenna are identified. The USB check cannot identify the antenna or frequency band. Profile confirmation only means the radio accepted the settings. A lost connection alone does not establish a hardware mismatch.

<!-- screen:setup-radio | Gateway LoRa radio region and variant settings -->

### Start a new installation

The **LoRa network** screen appears next. For a new installation, select **Region** and **Installed Heltec V3 variant** to match the radio, antenna and place of use. Check frequency, bandwidth, spreading factor and power against the equipment and local regulations. Select **I have checked that the antenna supports this band.** and select **Continue to Server**. The wizard applies the profile and waits for the radio to confirm it. If this fails, check the USB connection, band and settings before retrying.

[Choose how to install the Server](#chapter-5)

### Restore from a backup

For a restore, select the destination radio variant, select **I have checked that the antenna is compatible with the installed radio.** and select **Continue**. The network settings come from the backup and must be compatible with the radio band.

[Restore from a backup](#chapter-2)

## 5. Choose how to install the Server

For an already installed Server, choose **Link an existing Server** and follow [Link an existing Server](#chapter-6). For a new one, choose **Install a new Server** and select **Install on a virtual machine** or **Install in containers**.

A native installation runs services on the virtual machine. Docker runs services in containers and Docker Compose collects their settings and starts them. The destination needs compatible Linux, network access, Python 3, an SSH account with `sudo` access and storage for the data. The installers target Ubuntu or Debian with `apt` and `systemd`. Containers also require Docker and Docker Compose to be available. When Gateway and Server both use Docker, they can share the host in separate projects. For a new installation, see the SSH access instructions in [Check SSH access](#chapter-7).

### Install the Server natively

Choose this option to run services directly on a Linux virtual machine. For example, the fictional Vega Clara installation can use a virtual machine separate from the Gateway. Prepare a compatible machine, network, storage and an SSH account with sudo access. A native Server installation does not use Docker images.

1. Select **Install a new Server** and **Install on a virtual machine**.
2. Enter the destination, authorise the key and verify the host identity and SSH access as described in [Check SSH access](#chapter-7).
3. Configure certificates and the account as described in sections [Configure certificates](#chapter-8) and [Create the administrator account](#chapter-9). Select **Create account and install**.

Check the Server status in the final summary. If SSH is rejected, check the username, authorised key and fingerprint before retrying.

<!-- screen:setup-server | Selection of Server installation on a virtual machine -->

### Install the Server in containers

Choose this option to run services with Docker Compose. You need a compatible Linux host with Docker, Compose, SSH access with sudo, networking and storage. In the Vega Clara example, the host may be separate. If both use Docker, the Gateway and Server can share a host in separate projects.

To share the Gateway host, use Compose 2.24.4 or later with `!override` support. To use the Server image on a separate host, follow the instructions in [Docker Compose](../installation/en.md#chapter-4) on that host before opening the wizard. Stop after loading the images. Verify the package for that host’s architecture. Do not start a second Gateway.

The wizard checks `/opt/modulinkr-compose/server-image` and the loaded image. If the file is absent, the wizard needs network access to build the Server image from the signed package. If the file exists but the version, architecture or image ID does not match, installation stops without using or rebuilding the image. Check the package and the loaded image. Do not delete the file to force a build.

1. Select **Install a new Server** and **Install in containers**.
2. Enter the destination and verify host identity and SSH access as described in [Check SSH access](#chapter-7). Also check Docker and Compose on the host.
3. Configure certificates and the account as described in sections [Configure certificates](#chapter-8) and [Create the administrator account](#chapter-9). Select **Create account and install**.

Check the Server result in the summary. If the connection is lost, check installation status before starting another attempt. The wizard also installs a dedicated update service on the host for the containerised Server (`modulinkr-compose-updates-server.service`).

<!-- screen:setup-container | Server installation settings for containers -->

[Troubleshoot setup](#chapter-12)

## 6. Link an existing Server

An administrator must have prepared the protected profile on the Gateway for this installation and URL. No file is uploaded in the wizard. Enter the URL in **Server HTTPS address** and select **Check connection**. The check validates the local profile, not the administrator credentials. Continue with the Gateway certificate in [Configure certificates](#chapter-8). The Server certificate is retained.

For Vega Clara, after checking the connection, **Enrollment profile verified** should appear. If the profile is missing or does not match, check the address and ask the person responsible for the installation to prepare the correct profile on the Gateway.

<!-- screen:setup-link | Linking an existing Server -->

## 7. Check SSH access

1. For a new installation use **Host name or IP address**. For a restore, choose **Server installation type** and use **Host name or IP address for SSH** for the destination machine. Authorise the **SSH public key** shown by the wizard in the destination SSH account. Obtain the host SSH key SHA-256 fingerprint separately from its console or provider panel.
2. Select **Verify host identity**. If a dialog appears, compare the displayed fingerprint with the one obtained independently. If **Verify fingerprint** appears, select it. Enter the independently obtained fingerprint in **Expected SSH fingerprint** when the field appears and select **Continue** only if they match. The dialog may be skipped for an already trusted host. If the fingerprint changed or does not match, stop until the identity has been verified.
3. Enter **SSH username** and select **Check SSH access**. If **sudo password** is requested, enter the password of the Linux account used to install the Server. Do not confuse it with the backup or network storage password. For a new Server installation, continue with certificates in [Configure certificates](#chapter-8). For a restore, return to [Restore from a backup](#chapter-2).

After installation or restoration is complete and no retries are needed, remove only the temporary installation public key from the destination SSH account. Keep the other authorised keys.

<!-- screen:setup-ssh | Host SSH key fingerprint in the verification dialog -->

## 8. Configure certificates

For Gateway HTTPS the wizard offers **Generate a local certificate** or **Import a certificate**. Check the access address, which can be an IPv4 address or a valid DNS name. If importing, supply the PEM certificate chain, its private key and the CA certificate when applicable. For a new installation also configure the Server certificate. Only the Server offers **Use Let’s Encrypt**, which needs a public domain and prepared DNS validation. When linking an existing Server, its certificate is retained and only the Gateway certificate is configured.

Check that each certificate covers the address used and matches its key. Select **Continue to account**. If the Gateway CA certificate is offered for download, obtain it at the end as described in [Complete activation](#chapter-11).

<!-- screen:setup-certificates | Gateway and Server certificates | Gateway HTTPS · Server TLS · Generate a local certificate -->

[Create the administrator account](#chapter-9)

## 9. Create the administrator account

The account you need depends on how the Server was set up.

### Start a new installation

For a new installation, enter a name of 1 to 64 characters in **Username**. Start with a lowercase letter (`a-z`). Thereafter only `a-z`, `0-9`, period, hyphen and underscore are allowed. Enter and confirm a password between 12 and 256 characters without control characters. Select **Create account and install** and follow progress until the summary shows service results.

<!-- screen:setup-account | Administrator account setup | Username · Password · Confirm password -->

### Link an existing Server

For an existing Server, use its administrator account and select **Link Server**. Wait for the link result. If it fails or is uncertain, check status before trying again.

[Set up two-step verification](#chapter-10)

## 10. Set up two-step verification

Have your authenticator app ready and choose a safe place for recovery codes.

### Start a new installation

For a new installation, when the services are ready, select **Set up two-step verification**. Add the account to an authenticator app with the QR code or manual key. Enter the current code in **Verification code** and select **Verify code**. If a recovery screen appears, save the one-use codes, select **I’ve saved my recovery codes** and select **Continue**.

### Link an existing Server

When linking an existing Server, select **Verify access**. Enter the account and password if requested and complete the second factor or recovery shown. If a code is rejected, check the account and device time. Store the Gateway recovery code separately from your personal codes. Select **I’ve saved the code**, then **Finish setup**.

<!-- screen:setup-two-factor | Field for entering the two-step verification code -->

[Complete activation](#chapter-11)

## 11. Complete activation

When **ModuLinkr is ready** appears, review the result. If **Download CA certificate** appears, select it and install the CA certificate in the trust store of the computer or device used to open the Gateway. Check that the presented HTTPS certificate matches the Gateway address.

Select **Go to Gateway**. The welcome screen appears first and can be closed with **Skip**. Then sign in with the account and second factor. If a service remains pending or fails, check its status before treating the network as operational.

<!-- screen:setup-ready | Activation summary and link to the Gateway -->

[Get your first reading](../manual/en.md#chapter-1)

## 12. Troubleshoot setup

> **Important**
>
> Check the status before retrying an interrupted installation.

### Connection lost

If the browser loses its connection, installation may still be running. Reconnect to the Gateway and select **Check status** or **Check again** before starting another attempt. If the Server is available, use **Resume installation** when it appears. Select **View details** to inspect the failed stage and, when available, **Download diagnostics**.

### Installation failed

Depending on the error, check the USB data cable for the radio, that the signed installation package is complete, and that the SSH key and `sudo` access are authorised.

### Session expired

If the setup session is reported expired, obtain a code as described in [Obtain the setup code and configure LoRa](#chapter-4) and unlock again. Check the status before repeating an operation. If a new SSH key is shown, authorise it and check access as described in [Check SSH access](#chapter-7).
