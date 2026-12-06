# Progress

## M6 follow-up — Blender Geometry Nodes essentials links

Shared-path renders now recover stale links to Blender's bundled Geometry Nodes essentials library when the same Blender major and minor version provides that file locally. Available configured paths take precedence. Existing jobs can use the fallback without resubmission or queue migration. The fix is included in the 0.2.10 user-testing build.

On macOS arm64 with Blender 5.2.3, a disposable scene with an unavailable Windows-style installation path reloaded its linked node group. The manager then delivered both PNGs in a single local Metal batch and preserved the submitted scene bytes. All 11 asset-path and verified-assets tests passed. Native Windows and Linux execution of the fallback remain unverified.

## 0.2.9 user-testing preview

Published the [GitHub prerelease](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.9) from commit `33fa4336b0a69e0000ca3b99f3233a2e89464061`. It includes macOS, Windows, Linux, Windows worker, and Blender extension packages. All eight downloaded packages matched the release's SHA-256 manifest. The stable update channel still points to 0.2.8.

All 70 local tests and all five [GitHub Actions jobs](https://github.com/clonegitroot/queuetie/actions/runs/47710654363) passed. The packaged macOS runtime and extension delivered three Blender 5.2.3 test PNGs. Windows CI installed, started and stopped the manager with Blender, and uninstalled it. Linux CI verified Debian package contents and ran the synthetic farm suite. Native Linux rendering and M7 onboarding and upgrade acceptance remain open. Use a disposable queue or a copy of a stopped queue for testing.

## M7 first render, upgrade drain, and stopped-queue copies

**Status** Open. The update dialog now offers a manager-wide drain for administrators. It lets the active job finish, holds queued jobs, and reports when the manager can be stopped for a backup. It can be canceled and clears on restart. The manager stores no new queue fields, and direct updates and existing job controls retain their entry points.

The loopback farm test verified that the active job completed, the next job waited, and resuming preserved the completed frame bytes. The studio role test also verified that an artist cannot drain the manager and that worker revocation still works. Python and dashboard JavaScript syntax checks passed. Use the stopped-queue backup and restore procedure when replacing packages. The manager CLI now copies a stopped queue into a fresh destination, preserves managed asset hardlinks, and verifies SQLite before publishing the copy. A macOS loopback test confirmed refusal while the source manager is running, refusal to replace an existing destination, independent copies with preserved hardlinks, and successful startup against the restored queue. External output files still need their own backup.

The empty Blender queue now guides artists and administrators through installing the extension, submitting test frames, opening a preview, and promoting the job. The optional worker instructions link to the existing Workers panel. This dashboard change needs no database migration or worker update.

- **Verified on macOS arm64 with Blender 5.2.3** — The browser showed the guide on a fresh queue and focused **Pair worker** from its Workers shortcut. The Blender extension's Test Frames operator submitted a generated cube. The guide gave way to the completed test job, a frame preview opened, and promotion through the dashboard delivered three PNGs to the disposable output folder.
- **Regression checks** — All 70 tests passed on Python 3.14.6 on macOS arm64, including update drain, stopped-queue copy, role scopes, worker revocation, and legacy test-to-full promotion. Python compilation and dashboard JavaScript syntax checks passed.
- **Remaining acceptance** — Observe an unfamiliar creative installing and completing a distributed render. Verify discovery, secure pairing and manual fallback, workstation availability controls, and native installer upgrades on macOS, Windows, and Linux. Follow the [first-render procedure](TESTING.md#verify-the-first-blender-render). M8 release acceptance depends on the M7 workflows and owner authorization for public release.

## 2026-12-06 — M6 managed and verified shared assets

**Status** The [M6](ROADMAP.md#m6--ship-managed-and-verified-shared-storage) Blender implementation is available as a local preview. The milestone remains open for real NAS and native Linux acceptance.

The Blender extension offers Shared paths, Managed snapshot, and Verified shared. The two snapshot modes record SHA-256 and length for the project and supported dependencies. Managed jobs keep file contents in the queue, while verified shared jobs prepare local copies from configured roots at render time. The manager and worker verify downloaded assets, reuse equivalent bytes, and reject attempts to fetch a blob outside the worker's current assignment.

### Verified

- **Automated coverage** — The 68-test suite passed on macOS arm64 with Python 3.12.14. Snapshot tests exercise corrupt bundles and transfers, interrupted downloads, deterministic mapping and symlink rejection, worker capability and lease checks, requeue pinning and startup cleanup.
- **Native macOS** — Blender 5.2.3 rendered a linked texture locally and through a paired worker without the source file in managed mode. Verified shared mode matched reference pixels with a read-only source. Removing the shared source stopped a disposable job, and restoring the original bytes allowed it to resume. A job aimed at a read-only output directory retained its verified frame and published it after permissions were restored, with the original attempt preserved.
- **Native Windows without a NAS** — The Mac manager dropped one blob response halfway. The Windows worker using the preview runtime requested the remaining range, rendered two frames with Blender 5.2.3 after the source texture was removed, and the checked frame matched the decoded reference pixels. The temporary Mac manager, relay, and Windows worker exited.
- **Preview packages** — An isolated 0.2.9 preview build produced a macOS DMG and universal ZIP, portable Windows packages, Linux tarball and Debian package, and the Blender extension. Verified the Mac app signature, DMG, archive contents and SHA-256 manifest. Blender 5.2.3 registered all three asset modes from the packaged extension. The Windows worker runtime passed the mixed-platform render above. Linux artifacts were inspected without a native Linux run.

### Migration and remaining work

- Queue schema 3 and the legacy submission path are retained. Update the Blender extension, manager and workers together for snapshot jobs. Back up the entire stopped queue and external output locations. Restore the pre-preview copy to roll back. [Storage decision](decisions/003-compatibility-storage-integration.md#m6-blender-preview)
- The Mac manager and paired Mac Blender worker subsequently passed verified shared rendering against the designated SMB test folder. Removing and restoring the test texture on the mounted share reproduced failure and successful retry. The fixture folder was disposable. Mixed-OS verification on the same NAS and disconnecting and reconnecting the mount remain open. Native Linux installation and rendering remain for community verification.
- The snapshot modes handle supported concrete Blender assets. Test linked libraries and multi-file sequences using the existing shared workflow. After Effects external dependency manifests are outside the current pilot. Gather transfer and render throughput measurements before choosing an adaptive dispatch policy.
- [M7 onboarding and upgrades](ROADMAP.md#m7--secure-onboarding-upgrades-and-workstation-controls) and [M8 studio release](ROADMAP.md#m8--consolidate-studio-workflows-and-prepare-an-open-source-release) remain on the roadmap. Public source and release publication require owner authorization.

## 2026-12-06 — M5b After Effects pilot

**Status** Complete for the opt-in [M5b CLI pilot](ROADMAP.md#m5b--pilot-after-effects). Native PNG delivery, pixel equivalence, and cancellation passed on macOS and Windows.

The pilot snapshots a saved binary After Effects project and its selected render queue item. It requires a matching After Effects version and protocol 2 for remote workers and publishes validated PNG frames through the existing queue. The submitter asks the operator to confirm that the selected item has one PNG Sequence output module and the composition has no external or frame-history dependencies.

### Verified

- **Automated coverage** — All 63 tests passed on Python 3.12.14. Using a controlled executable, the CLI submitter, macOS manager and paired worker delivered frames 1 and 3 from a stepped batch and served the dashboard PNG. Tests cover pilot snapshot validation, old queue ownership, platform and version eligibility, renderer failure, invalid PNGs and cancellation of the renderer child.
- **Native macOS** — After Effects 26.5 build 89 delivered 160×96 PNG frames 0, 2 and 4 locally and frames 1, 3 and 5 through a paired protocol 2 worker. Each delivered frame matched the decoded pixels of a continuous Adobe render. Dashboard previews matched the delivered PNGs byte for byte. An abort after aerender started stopped the test renderer and published no frame. A separate H.264 probe was rejected without publication.
- **Native Windows** — After Effects 25.5 build 4 and Python 3.13 delivered 160×96 PNG frames 0, 2 and 4 locally and frames 1, 3 and 5 through a paired protocol 2 worker. The final packaged run matched all six frames to the decoded pixels of a continuous Windows render and served the delivered PNG as a dashboard preview. An aborted render had started aerender and published no frame. The first run exposed a Windows durability sync error, fixed by opening the local scratch frame with a writable handle. The version probe accepts aerender's observed exit status 15 only with a valid version banner.
- **Packaging and static checks** — Python source parsed and isolated portable archives included the updated submitter and pilot adapter. The Windows worker ZIP passed its integrity check.

### Migration and remaining work

- Use a separate queue directory and keep the existing schema 3 backup and external files for rollback. Stopping the pilot and returning to the Blender queue requires no data conversion. The pilot is unpublished. [Setup and pilot requirements](AFTER_EFFECTS.md)
- Both native workers paired over loopback with their matching manager version. Validation ran in interactive desktop sessions. Windows 26.5 remains eligible and awaits a native run. Unattended operation, additional licensing modes and projects with external dependencies remain outside the verified pilot. [Acceptance procedure](TESTING.md#after-effects-pilot-checks)

## 2026-12-06 — M5a renderer and worker contracts

**Status** Implemented locally. Native macOS and Windows Blender verification passed. Native Linux verification is deferred to community testing and remains an open [M5a acceptance check](ROADMAP.md#m5a--stabilize-renderer-and-worker-contracts).

Blender and Color Bars implement adapter API v3 with platform declarations, project preflight and typed frame progress. The loader retains v2 adapters. Worker protocol 2 uses the existing authenticated capabilities header and checks platform, version, format, batching and shared-asset support. Older clients keep their existing assignment format. Blender submission sends the renderer version and warns about unavailable linked assets. Blender validates the structure of single-part scanline OpenEXR artifacts before delivery.

### Verified

- **Automated coverage** — All 56 tests passed on Python 3.12.14. The six asset-path and five contract tests also passed on Python 3.14.6. Coverage includes Windows separator rewriting, malformed and incompatible worker claims, version and asset eligibility, progress and preflight, single-part scanline OpenEXR corruption, and the M4 publication and restart suite.
- **Compatibility** — An M4 worker with an M5a manager and an M5a worker with an M4 manager each delivered a byte-verified three-frame Color Bars batch over macOS loopback. Tests also cover legacy metadata-free Blender PNG claims.
- **Native Blender and submitter** — Blender 5.2.3 on macOS arm64 used Metal to deliver two 160×96 OpenEXR frames from a linked-texture scene. Blender decoded both files and the dashboard served a PNG preview. The packaged Blender add-on submitted OpenEXR output, renderer version and linked-asset metadata through its operator to a disposable manager.
- **Mixed-platform Blender** — A macOS arm64 manager paired with a native Windows worker running Blender 5.2.3. The worker negotiated protocol 2, remapped a macOS-authored absolute texture path to the Windows fixture folder and rendered frames 1 and 3 with OptiX. Blender decoded both 160×96 OpenEXR files and the dashboard served a PNG preview. The same fixture then passed on macOS with Metal. The Windows run exposed separator rewriting when opening the scene. The fix normalizes paths authored on macOS or Linux before shared-root matching on Windows. The rebuilt worker archive passed its ZIP integrity check.
- **Build and static checks** — Python compilation, dashboard JavaScript and shell syntax, and plist lint passed. The isolated Windows worker and Linux runtime included OpenEXR verification. ZIP and Debian contents, the universal macOS app and signature, and the disk-image checksum passed.

### Migration and remaining work

- The queue stays on schema 3. Windows workers need the updated runtime for the path fix. Drain jobs before changing versions and retain the stopped queue and external output backup for rollback. See the [adapter and protocol contract](../render_modules/README.md).
- Community testing on a native Linux GPU host should verify protocol 2, shared-path remapping for a linked texture, a stepped OpenEXR batch that Blender can decode, and the dashboard PNG preview. Record the distribution, architecture, Blender version and Cycles backend with the result. See the [renderer and worker contract checks](TESTING.md#renderer-and-worker-contract-checks). The changes are unpublished.

## 2026-12-06 — M4 batch and disconnected-worker recovery

**Status** Complete for the single and batch recovery scenarios in [M4](ROADMAP.md#m4--extend-recovery-to-batches-and-disconnected-workers). The mixed-platform Blender acceptance check passed on macOS and Windows.

Local and LAN batches now publish through the same receipt and journal as single frames. The manager preserves each verified receipt before delivery. After restart or a delivery interruption, it publishes available receipts before dispatching only missing frames. Existing task boundaries, frame steps and timings are preserved. An interrupted worker upload can retry within its current lease. The manager bounds automatic retries and stops on a reported renderer error. Pinned targets, drain, deferred reassignment and abort retain their queue semantics.

### Verified

- **Automated coverage** — All 49 tests passed on Python 3.12.14, and all six targeted batch and single-frame fault tests passed on Python 3.14.6. Coverage includes restart after a durable batch receipt, expiry on a pinned worker, a deterministic renderer failure, lost upload acknowledgment, a blocked output path, drain, reassign and abort. The tests check exact outputs, timestamps, attempts and lease rejection. Migration tests also cover the previous schema 2 and the persistent retry budget.
- **Real Blender batch** — Blender 5.2.3 CPU on macOS arm64 with a separate worker process over loopback. Used one three-frame batch with a frame step of two. Killed the first helper after frame 1, replaced the output folder temporarily with a blocking file, and started a replacement helper. The replacement received only missing frames. Delivery resumed when the folder returned. The original frame retained its bytes and timestamp, all three 512×288 PNGs verified, and the task identity was preserved.
- **Mixed-platform Blender batch** — A macOS arm64 manager and a native Windows workstation both used Blender 5.2.3. Stopped the Windows helper after it delivered frame 1, temporarily blocked the Mac's disposable output directory, and started a second Windows worker process. The replacement rendered only the missing frames. The manager retained a verified frame while delivery was blocked and completed when the folder returned. Exactly three 920×520 PNGs were delivered for frames 1, 3 and 5. Frame 1 retained its exact bytes and timestamp, and all three attempts retained the same task ID. The test stopped the temporary Windows worker and manager.
- **Build and static checks** — Python compilation, dashboard JavaScript and shell syntax, and plist lint passed. The isolated Windows portable archive, Linux archive and Debian package contents, universal macOS app and signature, and macOS disk-image checksum passed.
- **Worker compatibility** — An M3 worker with an M4 manager and an M4 worker with an M3 manager each completed a three-frame Color Bars batch over macOS loopback and delivered the expected bytes.

### Migration and remaining work

- Schema 3 preserves schema 2 grants, task and attempt links, external references and measurement history. Drain running work, keep journals and stages for reconciliation, and back up the stopped queue and external output locations. Restore the matching pre-upgrade backup for rollback. Existing workers can still render and upload, while reconnect retries require a current worker. [Migration and matrix](TESTING.md#schema-3-migration)
- Losing an actual NAS mount, Linux runtime execution and filesystem power-loss behavior remain outside this verification. These changes have not been released or applied to a production queue.

## 2026-12-06 — M3 single-frame publication and recovery

**Status** Complete for the single-frame PNG workflow in [M3](ROADMAP.md#m3--fence-publication-in-one-complete-workflow).

The manager persists each single-frame grant with its attempt ID, owner, lease deadline and receipt state. A worker retains the existing HTTP protocol. The manager stages each attempt separately and requires the current grant and an active job before replacing a frame. Accepted uploads transfer ownership to the manager, which can finish publication after the worker's lease deadline. The journal and SQLite record allow a restart to finish an interrupted commit or reissue missing work under a fresh grant. PNG validation checks dimensions, chunk checksums and the compressed pixel data.

### Verified

- **Automated tests** — All 42 tests passed on macOS arm64 with Python 3.12.14. The three publication fault tests also passed on Python 3.14.6. Disposable farm checks cover corrupt uploads, expiry during upload, old and duplicate submissions, and manager death during upload, stage copy, before and after file replacement, before SQLite commit and after commit. The post-replacement case uses a remote Color Bars worker. Restart checks compare exact delivered bytes, timestamps, file counts and final attempt state. The migration checks cover both unversioned queue layouts and schema 1.
- **Real Blender helper** — Blender 5.2.3 CPU over the worker CLI on macOS loopback. Killed the manager while frame 2 was leased and reconnected a helper. Frame 1 kept the same bytes and timestamp. The restarted queue delivered exactly three 512×288 PNGs, reached Complete, and recorded three published attempts and one interrupted attempt.
- **Build and static checks** — Python compilation, dashboard JavaScript and shell syntax, and plist lint passed. The isolated Windows and Linux runtime archives, Debian archive contents, universal macOS app and signature, and macOS disk-image checksum passed.

### Migration and remaining work

- Schema 2 adds the grant table without converting existing render files or references. Drain work before upgrading, retain any publication journals and stages for reconciliation, and use the stopped pre-upgrade backup to roll back. See [current migration guidance](TESTING.md#schema-3-migration).
- M4 covers batch publication and bounded offline result delivery. Native Windows and Linux runs of M3, real shared-storage interruption, full OpenEXR corruption checks and filesystem power-loss behavior were outside this verification. This source milestone has not been published or installed on a production queue.

## 2026-12-06 — M2 queue state and versioned persistence

**Status** Complete for the source layouts and operating scenarios in [M2](ROADMAP.md#m2--centralize-state-and-version-persistence).

Moved job transitions, queue ordering, SQLite migrations, and task and attempt storage into manager-owned modules. Commands check their allowed source states while writing. SQLite upgrades unversioned queues to schema 1 within a transaction. The manager records task identity when execution begins and links attempts for any remaining subset to the original task. Existing dashboard and worker payloads retain their original format. Current schema and rollback guidance are in [Testing](TESTING.md#schema-3-migration).

### Verified

- **Automated tests** — 38 passed on macOS arm64 with Python 3.14.6. Eight targeted storage and integration checks also passed on Python 3.12.14. Tests covered a process killed before migration commit, version and renderer rejection, concurrent state changes, queue order and review states, duplicate startup, and a restarted partial batch that kept its task ID and its previously published frame.
- **Migrated Blender workflow** — Opened a disposable copy of a queue produced by the archived 0.2.6 manager. The dashboard HTTP entry point loaded. Through its API, ran test submission, promotion, pause, reassign, a controlled output-path failure, retry, review and deletion using Blender 5.2.3. Verified four delivered 64×64 PNGs, retained the earlier queue's output bytes and timestamp, and confirmed deleting the new job preserved its delivered files.
- **Build and static checks** — The isolated package build included the new modules in macOS, Windows portable, Linux portable and Debian runtimes. Archive integrity, DMG verification, universal Swift compilation and the macOS app signature passed. The packaged macOS manager started and initialized schema 1. Python compilation, JavaScript and shell syntax checks, and plist lint passed. There is no configured Python or JavaScript semantic lint or type gate.
- **Migration timing** — One local run migrated 10,000 synthetic legacy attempts in 15 ms including commit, linked all 10,000 records, and passed SQLite's foreign-key check. This measures the schema migration on a local disk.

### Unresolved

- M3 owns durable lease generations and stale-publication fencing. The broker still grants leases in memory and published frame markers remain the current source for restart recovery. Large-queue and slow-storage performance budgets remain unmeasured.
- Native Windows and Linux installation and the studio container were outside local verification. The existing Python 3.12 LAN timeout still needs a separate host or CI check.
- Rollback requires the stopped pre-upgrade backup and the older manager. The rehearsal did not access a production queue.

## 2026-12-06 — M1 queue compatibility and restore

**Status** Complete for the 0.2.0 and 0.2.6 manager layouts defined in [M1](ROADMAP.md#m1--characterize-the-current-queue-and-upgrades).

Added frozen historical schemas and three integration tests covering repeated startup, paused and interrupted jobs, settings, external frame references, backup restore, saved-key worker reconnection, PNG worker compatibility, promotion of a test render, and retry after a deterministic renderer failure. The tests verify existing frame bytes and timestamps. The [compatibility matrix and restore procedure](TESTING.md#queue-compatibility-baseline) describe the source layouts, external files and rollback. This milestone changes tests and docs. It introduces no new data migration.

### Verified

- **Automated tests** — 33 of 33 passed on macOS arm64 with Python 3.14.6. The three new tests also passed with Python 3.12.14. On that interpreter the full run passed 31 tests and timed out in two existing LAN team-invite tests. A small HTTP listener reproduced the timeout for the 3.12 process on the Mac's private interface. Both interpreters worked over loopback, and the 3.14 listener worked on the private interface.
- **Restore rehearsal** — The archived 0.2.0 macOS app manager and 0.2.6 portable manager each rendered a generated cube with Blender 5.2.3. In both cases 0.2.8 opened a stopped-queue backup copied to a new location, read the original delivered PNG with its bytes and timestamp preserved, and accepted new work from a reconnected worker using the saved pairing key. The backup remained untouched.
- **Build and static checks** — The isolated package build, archive checks, Debian member and launcher inspection, disk image verification, and universal macOS app signature passed. Python compilation, JavaScript and shell syntax checks, and plist lint passed. Swift compiled for both architectures. Python and JavaScript have no configured semantic lint or type gate.

### Unresolved

- The Python 3.12 LAN timeout still needs verification on a different host or CI. The underlying host-specific cause is unconfirmed. Existing team tests retain their assertions and network paths.
- Other historical versions, strict-pairing migration, TLS, cross-platform external path moves and native installer upgrades need separate evidence. Production data was outside the rehearsal.
- Durable schema versions and explicit state transitions are the next milestone. Publication fencing and crash-window coverage remain open in M3.

## 2026-12-06 — M0 audit and consolidation

**Status** Audit deliverables complete for the available source snapshot. Implementation milestones remain open.

Delivered the contributor guide, product vision, requirements, existing and target architecture, component audit, ordered roadmap, testing guide and decision records. Existing runtime, tests, configuration and saved queue formats are unchanged. This documentation delivery requires no migration. The roadmap identifies the legacy-queue evidence and backup requirements before implementation starts.

### Verified

- **Automated tests** — 30 passed in 83.744 seconds with Python 3.14 on macOS arm64. The first sandboxed run could not bind loopback. The authorized rerun used disposable queues and completed. Includes manager restart, worker disconnect, Color Bars delivery, queue controls, renderer selection, mappings and role/pairing checks.
- **Build and static checks** — Python compilation, JavaScript and shell syntax checks, and macOS plist lint passed. The isolated release build produced the Blender extension, macOS universal app ZIP and DMG, Linux archive and Debian package, and Windows portable ZIPs. ZIP and Linux archive checks, Debian member/entry inspection, DMG checksum verification, and the extracted macOS app's ad hoc signature and architecture checks passed. Swift compiled for arm64 and x86_64.
- **Real Blender smoke and initial baseline** — One macOS 27.3 arm64 run with Python 3.14 and Blender 5.2.3 LTS. The dashboard responded in 0.33 seconds after process launch. Manager-only RSS was 41,248 KiB after two idle seconds. The queued 64×64 CPU factory cube delivered three PNGs in 2.96 seconds, including 100 ms polling, using the default one-frame task size. The queue reported Complete and macOS image tools read 64×64 dimensions from all three outputs. These are single-run local measurements.

### Unresolved

- Windows native build/install, Linux install execution, container/Kubernetes recovery, real mixed-platform NAS and Blender extension UI, After Effects, and true power-loss recovery were outside this verification run. The local package build had no Windows native desktop binary or NSIS compiler.
- Python/JS semantic lint and type checking are not configured. Python 3.12 parity and platform CI freshness were not verified in this source snapshot.
- Supported queue upgrade sources, schema rollback policy, lease/publication race behavior, role and output path limits, workload scale, and public licensing remain open. No production queue was opened or migrated.

M1 followed the audit.
