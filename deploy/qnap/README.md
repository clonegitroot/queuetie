# queuetie Studio on QNAP QTS

Use an Intel or AMD x86-64 NAS with Container Station 3. The deployment was
rehearsed on a TS-1685 with QTS 5.2.11.3683 and Container Station 3.1.4.2954
using the corrected 0.2.18 archive. Repeat the smoke test below on each
release candidate before publishing it as supported. The image includes
Linux x86-64 Blender for destination inspection and optional rendering.
Use a matching Blender version on the workstations.

## Install from Container Station

1. Download the matching classic Docker archive
   `queuetie-studio-qnap-amd64-legacy.tar.gz`, `compose.yaml`, and
   `SHA256SUMS-QNAP.txt` from the release. Compare the SHA-256 digests of
   your downloads against the manifest.
2. In **QTS App Center → Container Station → Images → Import**, select the
   compressed archive. Leave **Import and create container** unchecked.
   Check that the imported tag matches the image line in Compose.
3. Choose **Applications → Create**. Name the application and paste the
   Compose file. Set `QUEUETIE_STUDIO_HOST` to a stable private IPv4 address
   or DNS name. Set a unique administrator password of 16 to 72 bytes. Only
   QTS administrators should be able to view the application's environment.
4. Keep the two named volumes for `/queue` and `/trust`. Add one bind mount
   per existing QNAP project share. For example, mount
   `/share/YOUR_PROJECT_SHARE:/projects`. Add other shares at distinct
   container paths. Grant access only to the project shares this manager
   will use. A dedicated output share is optional. Paths with no submitted
   destination use the queue's default output storage.
5. Click **Validate**, then **Create**. In the container's logs, look for
   **Studio public CA SHA-256 fingerprint**. Open
   `http://<NAS address>:8781/queuetie-studio-ca.crt` from the private LAN
   to download the public certificate.
6. Compare the certificate's SHA-256 fingerprint to the value shown in
   your authenticated QTS session before trusting it. For example, open the
   certificate details or run
   `openssl x509 -in queuetie-studio-ca.crt -noout -fingerprint -sha256 -dates`.
   Ignore case and colon separators when comparing. The HTTP download is
   public and unauthenticated. A mismatch or expired certificate must be
   resolved before installing it. A trusted root can authorize other TLS
   certificates on that workstation, so verify it independently before
   granting SSL trust.
   - **macOS** — Import it in Keychain Access and enable trust for SSL.
   - **Windows** — Review the certificate details, then import it into your
     user's **Trusted Root Certification Authorities** or use centrally
     managed trust. Use SHA-256 for the comparison, since some certificate
     views show the SHA-1 thumbprint.
   - **Linux** — Verify it and use the distribution's certificate store
     or the browser's certificate settings. Workstations using a separate
     Python CA store for direct submissions must also trust it there.
7. Open `https://<NAS address>:8780` using the exact address in Compose.
   Sign in as **admin**. Open **Settings → Setup wizard → Studio with a
   server**. Keep **Dedicated queue manager**, or choose **Queue manager +
   render worker**. You can change this in **Workers → Studio server**.
   Disabling lets a local frame or batch already admitted finish. Remaining
   frames run on eligible remote workers or wait. Remote workers and
   publication continue while the server is manager only.
8. In **Settings → Rendering & files → Shared asset folders**, add a mapping
   for each share. For example, set macOS to `/Volumes/Studio`, Windows to
   `\\fileserver\Studio`, and Linux to the manager's container path
   `/projects`. The QNAP host path `/share/...` belongs in Compose. For
   Linux workers, mount the share at the Linux root recorded in queuetie.
   Use **Check this folder** on the manager path. Read access covers assets.
   Write access is required where frames will be delivered. When roots
   overlap, the most specific mapping applies to the submitted path.
9. Invite each workstation from the administrator dashboard. Install the
   matching desktop version on it and paste the invitation into **Workers →
   This computer → Add a render queue → Work in a team queue**. It switches
   the workstation's dashboard and submissions to the studio and lends
   rendering capacity. **Lend this computer only** uses a worker pairing
   link and keeps the workstation's dashboard and submissions local.
   **This computer** selects the standalone queue. Confirm the remote
   worker appears in **Workers** and is available.
10. Install the Blender extension from the setup wizard. When using the
    desktop team connection, leave the extension's manager URL at its local
    default. Submit a small **Full Render** with Auto assignment to a mapped
    project folder. Use a saved 640 × 360 scene, frames 1–3, PNG, and a
    scene-relative or absolute output path with a filename prefix if needed.
    Confirm all three readable PNGs are delivered, all renders are attributed
    to the remote worker, and the next job waits when the worker is offline.
    **Test Frames** keeps its output in the queue for review.

## Network and storage

Keep the services on the private LAN. Host networking is the tested Compose
configuration. TCP 8780 is the authenticated administrator dashboard, 8781
serves only the public CA download, and 8766 is secure worker transport.
Team invitations use an additional port allocated on first use and retained
in the queue. Read the port from the invite and restrict access to the
trusted LAN. For new images, the desktop verifies the team listener's
certificate against the fingerprint in the invite when the studio uses
its generated certificate. Staff should receive invitations privately
from a trusted administrator. The local administrator API stays on
127.0.0.1:8765.

The queue volume holds jobs, worker identities, the rendering preference,
and the studio's TLS identity. The trust volume contains a separate copy of
the **public** CA, which can be regenerated. Stop the application before
backing up the complete queue volume and keep backups private. Back up
project shares and delivered outputs independently. Keep the existing
queue volume when recreating the app. Preserve the Compose project name
or explicitly reference the existing volume.

A previously paused studio keeps its manager-only behavior. Existing
studios that were rendering retain their participation setting. A new
headless studio defaults to manager only. `QUEUETIE_STUDIO_RENDERING=0`
or `1` seeds the preference when the queue has no saved studio preference.
Later changes use the dashboard. Previously submitted jobs keep their
saved output locations. Leave any legacy output mount in place as long as
jobs or historical files depend on it. New jobs with a Blender output path use the mapped destination. A
runtime update also uses this policy for older QNAP images that supplied
`/queue/outputs` without setting an output policy. For explicit
centralized delivery, set `QUEUETIE_STUDIO_PROJECT_OUTPUTS=0` and keep its
bind mount. If queuetie cannot map a configured Blender destination, it
reports the mapping error. Existing jobs keep their saved destinations.

When replacing an image that issued plain HTTP team invitations, create
fresh HTTPS team invitations and rejoin from the workstation. Worker
pairing, queue history and published files are independent of this
connection change.

For advanced bind mounts, create narrowly scoped directories with ownership
and permissions that let the actual container user traverse, read and write
them with all Linux capabilities dropped. Keep `/queue` and `/trust`
separate from project shares. Queue storage failure stops startup with the
failing path. Trust export failure is reported in the logs and retried while
the queue manager remains online.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| **Invalid file format** or no import event log | Verify the checksum, use the classic archive from the matching release, and import under **Images**. Container Station can reject the archive before logging a container event. |
| Application repeatedly restarts | Read the container logs. Check for an invalid host or password, a port conflict, or a read-only or inaccessible queue volume. |
| Permission denied under `/trust` | Use the named trust volume. For a custom bind mount, fix permissions for the confined container user. |
| Certificate warning | Verify the fingerprint through QTS, inspect certificate dates and trust, and open the exact host in Compose. Retrieve the new CA after an intentional queue identity rotation. |
| Dashboard unreachable | Check that the container is running, the NAS address is correct and TCP 8780 is reachable. |
| Worker unavailable | Check that HTTPS worker connections are enabled, TCP 8766 is reachable, and the workstation has permission to render and a compatible Blender version. Reissue an expired or revoked invite. |
| No compatible Cycles GPU | Check which machine attempted the render and its worker log. Use a compatible GPU worker or explicitly select CPU if that is how the scene should render. |
| NAS starts rendering | Turn off **Workers → Studio server → Allow this studio server to render**. Reassign pinned jobs to Auto or a remote worker. |
| PNGs missing | Confirm Full Render, review the job's delivery error, and check the manager path and write access. Verify that the mount shown in Compose matches the Linux root in Settings. |

## Visiting or rendering from another network

Use the [worker controls and VPN delivery guide](../../docs/USER_GUIDE.md#deferred-delivery-over-a-vpn)
with matching candidate versions on the studio and workstation. Wake-on-LAN
broadcasts are sent from the NAS's local network. For deferred delivery, choose
a local workstation folder and submit a Managed snapshot. Leave the worker
running during the reconnect window so it can upload the staged frames.

## Updates and release verification

**Settings → App updates → Check for updates** offers compatible manager
runtime updates. Changes to the supervisor, Caddy, dependencies, Blender,
or queue schema require a replacement image. Stop and back up the queue
before replacing the image. See the [release guide](../../docs/RELEASING.md).

Build from an isolated checkout with a disposable Docker Engine 24 daemon.

```sh
packaging/build-qnap-image.sh /absolute/path/to/output
```

The build pins and verifies the Blender download, runs Blender in the
Linux AMD64 container, validates the classic Docker layout and image
metadata, re-imports the exact image ID, and writes the checksums. The
**Build QNAP image candidate** GitHub workflow generates the same artifacts.
Import that exact candidate through Container Station before publishing it.
Use the [QNAP Container Station guide](https://www.qnap.com/en-us/how-to/tutorial/article/how-to-use-container-station-3)
and [queuetie releases](https://github.com/clonegitroot/queuetie/releases).
