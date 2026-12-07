# 003 Compatibility, storage, and integration

**Status** Renderer and worker contract changes are implemented in M5a. The M5b After Effects CLI pilot passed native verification on macOS and Windows. Managed storage remains staged.

Document current HTTP routes and adapter v2 behavior as baselines. Add version negotiation or a parallel versioned surface when a change requires it. Preserve old submitter and worker behavior during a defined transition, with integration tests for supported combinations. Adopt a generic adapter contract through Blender and Color Bars before choosing a subprocess protocol for independently developed integrations. Trusted adapter code still needs explicit operator approval with process separation.

The current worker indicates protocol 2 in the existing authenticated capabilities header and accepts the legacy assignment shape from older managers. The manager adds a protocol field only in replies to workers that negotiated it. A v2 renderer keeps its project validator and frame-marker behavior. Both first-party renderers implement v3 declarations and hooks. This change uses schema 3 without a migration. Drain running work before changing versions, keep matching renderer code on each installation, and retain the stopped queue and external output backup for rollback. See the [adapter and protocol contract](../../render_modules/README.md).

Keep cross-platform path mapping in storage and renderer preparation. Preserve saved physical mappings for existing jobs. Introduce logical references and manifests when managed and shared storage can both exercise the abstraction. Keep transfers, caching, and credentials out of scheduling decisions except for explicit capabilities and availability signals.

The After Effects pilot opts in on a separate schema 3 queue and requires protocol 2 and an exact version match for every job. The Windows allowlist includes 25.5 after native renders matched the continuous reference. The earlier 26.5 eligibility stays available and the support matrix records which builds passed natively. Adobe's executable rejects a command-line override of the output format. The submitter wraps the saved binary project and render queue item number in a bounded snapshot. The adapter uses the saved PNG output module, renders individual frame numbers into attempt-local storage, and verifies PNGs before writing progress. This preserves batching, leases and publication through existing manager interfaces. One Adobe process per frame makes stepped ranges and retries predictable during the pilot. Shared footage, effects that depend on prior frames, and additional formats require separate evidence. [Pilot workflow](../AFTER_EFFECTS.md)

Loopback remains the personal default. Authenticated network access needs distinct roles, scoped credentials, and transport protection. Maintain and document legacy compatibility for trusted private installations through a staged rollout before changing defaults.


## M6 Blender preview

The opt-in asset submission uses `POST /asset-jobs` with a version 1 stored ZIP manifest. Workers advertise the optional `verified_assets` capability within worker protocol 2. Blob downloads require an active assignment, the matching worker, and an exact manifest digest. Workers keep verified and partial transfers in process-private scratch and resume with HTTP byte ranges. Existing jobs and workers keep their existing routes.

Store managed content by SHA-256 inside the queue root. Job directories pin verified bytes through hardlinks. Requeues retain the pins and mappings. The 8 GiB store evicts only unpinned content when necessary, and the worker cache is capped at 1 GiB. Keep the queue on a filesystem that supports hardlinks. The manager removes incomplete snapshot staging when it restarts. A stopped backup includes the entire queue root and separate external outputs. Use a copy tool that preserves hardlinks so restored snapshots retain the store’s pin and quota accounting.

Verified shared jobs use a saved, explicitly mapped root on each rendering host. Resolve the file under that root and verify its bytes while copying to private render scratch. Separate render inputs from output destination configuration. Keep existing shared-path jobs available for workflows that cannot yet use a manifest, including unsupported dependency types. Downgrade by restoring the pre-preview backup with its matching manager.

## M8 persistent team access

Persist accepted team dashboard credentials as hashes and reuse the team's
listener port across manager restarts. One-use invitations remain in memory
with their ten-minute lifetime. Membership lasts until the host revokes it.
Browser cookies have a one-year lifetime that renews when the member opens
the dashboard. Workstation clients retain their existing saved credential
format. An optional `QUEUETIE_TEAM_HOST` gives new invitations a stable LAN
hostname without changing which interface the listener binds.

Schema 4 stores membership and the listener port alongside the queue.
Older managers reject the upgraded schema. Restore a stopped backup to
roll back, and review team access before bringing a restored backup online.
Earlier in-memory sessions require a fresh invitation after upgrading.
The existing trusted-LAN transport and separate worker pairing policy remain
in place. Use the HTTPS gateway for centrally managed identity.
