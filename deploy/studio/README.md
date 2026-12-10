# Studio manager deployment

## Studio setup without a cluster

Open the queuetie desktop app on a computer that can stay on during renders.
In the dashboard, choose **Settings → Setup wizard → Studio with a server**.
Pair the render computers, then create team invitations in the wizard.

A QNAP can hold Blender projects, linked assets and completed renders over a
shared folder while the studio computer runs the queue. Mount the share on the
studio computer and the artists’ workstations. In the wizard, use **Shared asset
folders** to match the paths on each platform. In Blender, choose an output path
on that share. Keep queuetie’s queue database on the manager’s local disk.

## Linux homelab and WSL 2

Choose the host in the studio wizard for the relevant steps. On Debian or
Ubuntu, use the packaged desktop launcher. On a headless server, start the
portable Linux manager and open the loopback dashboard through an SSH tunnel
from your computer. The wizard provides the tunnel command. Keep the queue on
the server’s local disk and mount shared project folders separately.

On WSL 2, install Linux Blender and run the portable Linux launcher from your
Linux home directory. Open the dashboard through localhost from Windows. LAN
worker and team connections need reachable addresses and firewall rules.
[Microsoft’s WSL networking guide](https://learn.microsoft.com/windows/wsl/networking)
covers mirrored networking on supported Windows 11 hosts. Choose the native
Windows app if you want to avoid WSL networking setup.

## QNAP Container Station

Use the [QNAP studio image and Container Station walkthrough](../qnap/README.md)
for x86-64 QNAP devices such as the TS-1685. It uses a persistent queue
volume and a password-protected HTTPS dashboard.

## Cluster recovery deployment

Use an existing Kubernetes cluster with a CSI-backed storage class supporting
ReadWriteOncePod and volume reattachment across nodes. Keep exactly one manager
replica. The controller replaces a stopped manager and attaches the existing
queue volume. queuetie also locks the queue folder on startup.

1. Extract the official Linux Blender build matching your workers. Put its
   contents in `blender-linux/` at the repository root in an isolated build
   checkout. Run `docker build -f deploy/studio/Dockerfile -t queuetie-studio:local .`.
2. Make that image available to the cluster and update the manifest image.
   Apply the manifest in a private namespace. The worker Service is cluster
   internal by default. For LAN workers, provide a private TCP route to port
   8766 and set `QUEUETIE_WORKER_HOST` to its stable address. The existing LAN
   transport carries job data over authenticated HTTP.
3. Open an administrator tunnel with
   `kubectl port-forward pod/queuetie-manager-0 8765:8765`. Open the dashboard
   on 127.0.0.1. The manifest places outputs under `/queue/outputs/<job-id>/` and
   keeps the filename prefix from the client. The job card shows the server path.
   A fresh cluster queue defaults to manager only. Change participation through
   **Workers → Studio server**, or seed it with `QUEUETIE_STUDIO_RENDERING=1`
   before the first start. Existing queues retain their participation.
4. Run a small render, delete the manager pod normally, and reconnect the
   tunnel after the replacement starts. Confirm that completed frames are
   preserved and the remaining work is reassigned. Repeat with a managed node
   drain before relying on recovery.

This deployment recovers a single writer. Recovery depends on the control
plane and storage backend being available and on the old volume attachment
being safely fenced. A network partition may delay replacement. Queue-volume
loss requires restoration from a backup. Never force-delete a pod whose old
manager may still be writing. For studio identity, terminate HTTPS at your authenticated gateway. Set
`QUEUETIE_GATEWAY_KEY` to a shared secret of at least 24 characters known to
the gateway and manager only. Strip incoming `X-Queuetie-*` identity headers,
then set `X-Queuetie-Gateway`, `X-Queuetie-User`, and `X-Queuetie-Role` for
each authenticated request. Preserve `X-Queuetie-Action`. The role must be
`viewer`, `producer`, `artist`, or `admin`. Proxy to the manager through a protected
local connection with upstream Host `127.0.0.1:8765`. Browser login and bearer
token validation belong to the gateway. Artists can set the HTTPS URL in the
Blender extension preferences and provide a gateway-issued bearer token via
`QUEUETIE_SUBMIT_TOKEN`.

| Role | Queue access |
| --- | --- |
| Viewer | Read the queue, activity, and render previews. |
| Producer | Read the queue and change job priority. |
| Artist | Submit and manage jobs on the shared queue, including priority. |
| Admin | Manage jobs, workers, and farm settings. |

Use the producer role when someone needs to prioritize a delivery while artists
continue to manage their renders. A priority change affects the manager's next
job selection and appears in job activity. Older managers accept the original
three roles. Before rolling back, change any gateway mappings or team invitations
that use the producer role.

Set `QUEUETIE_STRICT_PAIRING=1` for individual, revocable worker credentials.
Each pairing link expires after ten minutes if it has never been used.
Set `QUEUETIE_TLS_CERT`, `QUEUETIE_TLS_KEY`, and `QUEUETIE_WORKER_HOST` to
enable HTTPS for workers with a certificate they trust. Keep the queue volume
private. The local test setup retains compatible trusted-LAN defaults.

On the local queue host, **Settings → Network & pairing** can manage discovery,
individual pairing, the worker and team hostnames, and paths to the worker HTTPS
certificate and key. Saves apply after restarting the manager. Launch flags override
their corresponding controls. The dashboard reads and writes this configuration
only on the local host. Reverse-proxy credentials, network binds and ports, and
deployment paths remain part of the service launch configuration.

The queue backup includes `network-settings.json`. Back up certificates and keys
stored outside the queue separately. When changing the address or switching from
shared links to individual credentials, issue replacement links where needed.

Set `QUEUETIE_DISCOVERY=1` on an HTTPS manager with strict pairing to
answer discovery requests on UDP port 8767 on the private IPv4 LAN. In the
standalone worker launcher, type `?` at the pairing prompt to list reported
manager endpoints. Treat the results as hints and confirm the intended manager
with its administrator. Selecting the manager creates a three-minute request
over HTTPS. The administrator matches the label under **Workers → Nearby workers**
and sets an eight-digit passcode to enter at the worker prompt. The request
ends after successful pairing or five wrong codes. The worker continues to
validate the manager's HTTPS certificate and hostname.
Direct links also work on networks where broadcast discovery is unavailable.
