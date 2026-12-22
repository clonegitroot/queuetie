# 005 Studio container and manager updates

**Status** Implemented as a QNAP preview. Physical deployment and stable
release verification remain open.

The QNAP image uses the same manager, queue schema, broker, and Blender
adapter as the other distributions. Caddy is a dependency of this image
only. It terminates administrator HTTPS and authenticates a password before
proxying to the loopback dashboard. Host networking keeps the existing worker
and team entry points usable. The configuration provides a named queue volume
and separate NAS storage for delivery. It requires neither privileged OS
capabilities nor access to the Docker socket.

The authenticated dashboard can install a manager-only ZIP from the fixed
repository's stable releases. Trust rests on the release repository and
GitHub TLS/authenticated asset metadata. A SHA-256 digest checks transport and
artifact integrity. The updater restricts extracted files to the manager
runtime, and accepts only the current supervisor and queue schema. The running
manager drains dispatch and shuts down. The local supervisor copies SQLite,
starts the new runtime with dispatch held, checks its version, then resumes.
If startup fails, it restores SQLite and starts the prior runtime. Published
frames and the TLS identity remain outside the runtime directory.

The alternative of handing the dashboard a Docker socket would turn a
management action into access to the NAS's Docker host. Container Station
continues to replace the image for changes to dependencies or the supervisor.
Use a full stopped-volume backup when replacing the image or migrating to a
different NAS operating system. Desktop installers and integration updates
retain their existing delivery mechanisms.

## Container Station installation contract

Release builds use Docker Engine 24 classic save archives for Linux AMD64.
The matching image keeps queue and trust exports in distinct named volumes.
Trust export errors leave HTTPS and the manager available. A public-only
download serves the CA on the LAN, and QTS logs provide its independently
verified SHA-256 fingerprint. The queue volume remains the authority for
the TLS identity and local rendering preference. Manager-only is the
default for a fresh headless queue. A previously paused studio migrates
to manager-only, and other existing studios retain local participation.

New mapped deliveries use administrator-configured shared roots. Legacy
jobs retain their saved output paths. The old centralized output root
remains available as a deployment option. Fresh team invites from the new
container use the existing worker TLS identity and pinning mechanism.
Workstations rejoin with a fresh invite when migrating a saved HTTP team
connection. Keep the previous image and a complete stopped-queue backup
for rollback, and preserve the original output mounts.

## Desktop manager updates

Native and portable desktop launchers supervise the Python manager in a
child process. The existing stable release asset and schema checks are
shared with Container Station. The desktop supervisor installs the runtime
under the selected queue, verifies the candidate reports the intended
version, and rolls back from its SQLite backup if startup fails. An
installation lock prevents two supervisors from acting on the same queue.

### Desktop launcher delivery amendment

The December reliability review found that an online 0.6.1 manager can run
under a 0.3.2 supervisor that checks the version alone. During a held desktop
upgrade the manager now waits for scheduler readiness before reporting success
to that supervisor. The runtime package keeps the existing layout and schema.

The local administrator can separately request the matching stable launcher.
Use the existing GitHub release metadata, asset identity, byte count and SHA-256
checks. The client cannot choose a URL, executable or destination. macOS checks
bundle identity, version and code signature before an atomic directory exchange.
Keep the previous app beside the installation for recovery. The ad hoc signature
checks bundle integrity. Publisher trust depends on the release channel.
On Windows the per-user installer waits for exit and its digest is checked again
before setup. Native rollback on Windows uses the previous installer.

Keep the manager and launcher updates independent so a failed launcher download
can be retried without a queue migration. Blender owns add-on installation.
Read local version metadata and offer the manager's matching ZIP. No extension
files are written into an active Blender profile by the manager.
