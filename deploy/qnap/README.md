# queuetie on QNAP QTS

This preview is a Linux x86-64 Docker image for models such as the Intel-based
TS-1685. It runs the manager and bundles Blender 5.2.3 for CPU execution when
the manager is used to render. Use matching Blender versions on the render
computers. The setup runs entirely in QTS and your browser.

## Install from Container Station

1. In **QTS App Center**, open **Container Station**. Under **Images → Import**,
   select `queuetie-studio-qnap-amd64-legacy.tar.gz` from your computer or NAS. Import
   the image as supplied, then go to **Applications → Create**.
2. Name the application `queuetie` and paste the contents of
   [compose.yaml](compose.yaml). Replace `QUEUETIE_STUDIO_HOST` with the NAS's
   fixed LAN IP or local DNS name. Set a unique administrator password.
   In **File Station**, create a private `queuetie-trust` folder for the
   certificate export. If the share is somewhere else, replace
   `/share/Container/queuetie-trust` with its path on the NAS. Only
   administrators need write access to this folder. Create a
   `queuetie-renders` folder for delivered frames or edit its path in the
   Compose file as well.
3. Click **Validate**, then **Create**. In File Station, download
   `queuetie-studio-ca.crt` from the trust folder and import it as a trusted
   root certificate on the computer that will administer the queue. This is
   the certificate from your own NAS. On macOS, use Keychain Access and set
   trust for SSL. On Windows, import into **Trusted Root Certification Authorities**
   for your user or use your organization's certificate deployment.
4. Open `https://<NAS address>:8780` using the same address you entered in
   step 2. Sign in as `admin` with the password you set. Use **Settings →
   Setup wizard → Studio with a server** to name the queue, set up storage,
   and pair your render computers.

The manager's administrator API listens on loopback. The password-protected
HTTPS dashboard uses port 8780; secure worker pairing and rendering use TCP
8766. The optional trusted-LAN team invitation feature uses its existing,
separate listener and reports its address in the invite. Keep these ports on
the private LAN, with no WAN forwarding. Keep the NAS address stable so the
certificate and worker links still match. If the NAS already uses one of
these ports, resolve the conflict before creating the application.

The named Docker volume holds the queue, update state and studio TLS identity.
Delivered frames are available in the separate `queuetie-renders` folder. Keep it when recreating the application. Stop the
manager before making a full volume backup and back up any outputs you later
map outside it. Use [the Container Station guide](https://www.qnap.com/en-us/how-to/tutorial/article/how-to-use-container-station-3)
for the import and application screens.

## Updates

Open **Settings → App updates → Check for updates** to review release notes.
**Install** appears when a newer stable release contains a compatible
`queuetie-studio-update.zip` asset with a GitHub SHA-256 digest. The manager
verifies the package, finishes the active render, holds queued jobs, then
restarts. The supervisor checks the startup and restores the previous
manager and stopped-queue database if the candidate fails to start.

The online update replaces the queuetie manager, dashboard and downloadable
Blender extension bundle. Workstation apps and already-installed Blender and
After Effects integrations have their own installation paths. Updates to
Blender, Caddy, the container OS or the queue schema require a new image.

## Build the image locally

Build from an isolated source tree. The Dockerfile fetches and verifies the
pinned Linux Blender distribution.

Build the image, then export it from Docker Engine 24 for Container Station.
If the build uses a newer engine, load its archive into the Docker 24 engine
first. An export from Docker 29 can include OCI metadata even with its classic
image store selected.

```sh
docker build --platform linux/amd64 -t queuetie-studio:0.2.18 -f deploy/qnap/Dockerfile .
# Run the export against the Docker Engine 24 daemon.
docker save queuetie-studio:0.2.18 | gzip > queuetie-studio-qnap-amd64-legacy.tar.gz
```

Check that the archive has root-level `manifest.json` and `repositories`,
with image layers stored in `*/layer.tar`. The QTS download uses this format
without an OCI index. Extracting the outer gzip from a newer archive leaves
its image layout intact. See [QNAP’s import format note](https://www.qnap.com/en-ph/how-to/faq/article/docker-oci-image-import-container-station-invalid-file-format).
