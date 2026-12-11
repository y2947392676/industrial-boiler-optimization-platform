# Temporary web access

This note records the temporary sharing setup verified on October 16, 2026. See the [administrator handbook](handbook/administrator-handbook.md) and the current settings for the installed platform.

## Open a temporary link

1. Keep the host computer online.
2. Double-click the desktop shortcut for opening a temporary link.
3. Wait for the local platform and tunnel. Windows may ask to start the MySQL service when it is stopped.
4. The browser opens the temporary address and a dialog attempts to copy it to the clipboard. Visitors open the address in their browser.

The shortcut also saves the address in `tmp/share/当前临时网址.txt`. Running it again while the tunnel is open displays the current address.

## Close access

Use the desktop shortcut for closing the temporary link to stop the public tunnel and leave the local platform running. The platform shutdown shortcut also closes the tunnel and stops the project services. Closing a browser tab leaves the tunnel open. Documents that visitors already downloaded remain on their devices.

Temporary sharing is started on demand. Open a new session through the desktop shortcut when needed. A previous address cannot start a stopped host or reopen a tunnel.

## Access in the original verification

The October check used an anonymous read-only gateway. Visitors could navigate, switch languages, replay available records, and view licensed public data, forecasts, and completed experiments. Sign-in, registration, administrator setup, settings changes, data writes, model training, and computing jobs were blocked in that configuration. Staff carried out administrative operations on the server at `http://127.0.0.1:8000/`. Public and local sessions were separate.

## Tunnel configuration in October 2026

The account was registered with TunnelHunt's free plan. At the time of verification it allowed up to four hours per session and 1 GB of traffic per month. A session could stop because of time, quota, or connectivity. The system had no automatic renewal or paid upgrade. The project used a registered public key and its corresponding local private key. The private key stays in `.local/`.

The former guest mode allowed 15 minutes and 100 MB per session. The shortcut used that mode only when no account was configured. Account registration was stored in `.local/share_account.json`, and the launcher verified the public-key fingerprint before proceeding.

A successful tunnel was visible in the provider dashboard, and the 3D view was checked in a browser using a Russian network. The four-hour limit came from the provider's terms. A full four-hour endurance run was outside that check. Traffic was a monthly allowance.

The main app bound to loopback and the gateway used `127.0.0.1:8010`. No router forwarding, Windows inbound rules, or permanent tunnel service was configured. Use the exact address shown by the shortcut or address file. Browser translation can distort hostnames. A new session can receive a different hostname.

The provider and original limits are described on [TunnelHunt](https://tunnelhunt.ru/). The local archive contains the registration and connectivity records.

## Troubleshooting

- If the 3D view fails, read the error and retry. An engine-script error may require a page refresh. A model download error can be retried within the 3D view, or the 2D process diagram can be used temporarily.
- The original gateway could serve pages while the background trainer reported an unhealthy heartbeat. The status panel remained the source for background-service health.
- Reopen the tunnel after a shutdown or expiry and copy the new address.
- Tunnel logs and status are under `tmp/share/`, including `tunnel.log` and `session.json`. Platform logs are under `tmp/run/`.
- The shortcut stops the tunnel process recorded by this project.
