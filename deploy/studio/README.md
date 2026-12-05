# Studio recovery deployment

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
4. Run a small render, delete the manager pod normally, and reconnect the
   tunnel after the replacement starts. Confirm that completed frames are
   preserved and the remaining work is reassigned. Repeat with a managed node
   drain before relying on recovery.

This deployment recovers a single writer. Recovery depends on the control
plane and storage backend being available and on the old volume attachment
being safely fenced. A network partition may delay replacement. Queue-volume
loss requires restoration from a backup. Never force-delete a pod whose old
manager may still be writing. Team identity and TLS termination need their
own deployment design before exposing this service outside a trusted network.
