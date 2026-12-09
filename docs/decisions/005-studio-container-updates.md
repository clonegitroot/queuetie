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
