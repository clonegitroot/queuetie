# Architecture decision records

| Record | Status | Decision |
| --- | --- | --- |
| [001 Runtime and manager authority](001-runtime-and-authority.md) | Recommended for consolidation | Keep Python and SQLite, with a single authoritative manager. |
| [002 Execution and publication](002-execution-and-publication.md) | Proposed for reliability milestones | Persist attempts and fence output at publication. |
| [003 Compatibility, storage, and integration](003-compatibility-storage-integration.md) | Proposed for staged delivery | Keep legacy entry points while evolving versioned interfaces. |
| [004 Automatic worker HTTPS](004-automatic-worker-https.md) | Implemented, LAN verification open | Verify a queue-generated TLS identity using the pairing link or a host-supplied trust code. |
| [005 Studio container and manager updates](005-studio-container-updates.md) | QNAP preview | Authenticate the studio dashboard and update the manager runtime without exposing the Docker socket. |
| [006 Linux desktop queue-copy dialogs](006-linux-queue-backup-dialogs.md) | Implemented and tested on Ubuntu | Use an optional desktop dialog program with the shared stopped-queue copy service. |
| [007 Delivery protection](007-delivery-protection.md) | 0.4 development | Create-only publication, explicit acceptance and Blender output check. |

Revisit proposed decisions using the corresponding milestone evidence. Record any superseding decision and its compatibility impact.
