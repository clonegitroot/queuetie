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
| [008 Queue cleanup](008-queue-cleanup.md) | Implemented, platform checks open | Use the same manager checks for automatic and manual cleanup. Keep legacy retention settings. |
| [009 Persistent render history](009-render-history.md) | Implemented, platform checks open | Save compact per-job summaries that survive queue deletion. |
| [010 Job archiving and delivery protection](010-job-archiving.md) | Implemented, platform checks open | Original delivery policy; Finished-job gates superseded by record 015. |
| [011 Managed backups and guided restore](011-managed-backups.md) | Implemented, platform checks open | Verify a manual backup and restore it into a separate queue folder. |
| [012 Idle backup scheduling and rotation](012-scheduled-backups.md) | Implemented, platform checks open | Defer due backups until idle and rotate only verified scheduled copies. |

| [013 Resilient queue connections](013-resilient-connections.md) | Implemented candidate, physical network checks open | Reuse queue identity and existing TLS trust to rediscover paired hosts after address changes. |

Revisit proposed decisions using the corresponding milestone evidence. Record any superseding decision and its compatibility impact.

[014 Preview render jobs and queue presets](014-preview-render-jobs.md) defines
preview quality, isolated output, shared preset storage and worker compatibility.

[015 Manual completion and finished-job cleanup](015-finished-job-cleanup.md) allows cleanup of all Finished jobs independently of delivery verification.

[016 Runtime update layouts](016-runtime-update-layout.md) aligns online archives
with native installs and retains strict support for former embedded archives.

[017 Desktop manager startup](017-desktop-manager-startup.md) serializes native launches and separates service liveness from dispatch readiness.

[018 Submission preflight and cleanup](018-submission-preflight-and-cleanup.md) removes inventory from settings and fences cleanup without holding the writer during scans.

[019 Cycles device selection](019-cycles-device-selection.md) covers worker upgrades, reporting and temporary overrides.
