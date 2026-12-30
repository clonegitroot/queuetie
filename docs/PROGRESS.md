# Progress

## 2026-12-30 · Cycles CPU and GPU enforcement (open)

Windows preference selection could retain CPU alongside checked GPUs. This is a confirmed route to mixed sampling. The reported intermittent CPU-only Windows run has not been reproduced. The shared Blender adapter now requests CPU for explicitly saved CPU scenes and GPU for GPU Compute and untouched scenes, excludes CPU from Windows GPU sampling and checks the live device list. The inspector distinguishes configured selection from observed Cycles path tracing. Contradictory sampling reports block frame publication. Missing diagnostics leave the device marked selected.

The manager tracks worker failures by job and device class, sends one warning for an unresolved issue and keeps eligible lanes available. With no suitable executor the job waits. A job operator can retry or temporarily authorize the other class. Rechecks use a 30-second delay. Overrides run a frame per lane before reconsidering the original class. Completed frames retain their existing publication and recovery protections.

**Migration.** [Decision 019](decisions/019-cycles-device-selection.md) documents the additive SQLite changes and worker capability. Upgrade Blender workers before the manager. Existing pairings remain usable. A worker without the capability must update before it can claim Blender assignments. Release candidate 0.6.8.

**Evidence.** On macOS, Blender 5.2.3 LTS on Apple M5 Max passed 12 native render cases using CPU and Metal, single frames and two-frame batches, explicit CPU, GPU and untouched settings, and temporary switches in both directions. The test read Cycles path-tracing diagnostics. A real paired CPU worker also published mapped output. Synthetic Windows preferences, device reports, migration, notification deduplication, Smart scheduling costs, preview restart, stale uploads, mismatch rejection, disconnection, recovery, reassignment, delivery and manager restart were exercised with disposable data. The disconnect fixture initially lacked the required capability. It passed after advertising it. A separate test checks that legacy workers wait for an update. Dashboard tests passed, including Chromium checks of the override action and queue switching at 1440 and 390 pixels.

**Remaining acceptance.** Run the [native Windows matrix](TESTING.md#cycles-device-acceptance), including a mixed preference profile, actual driver loss and recovery on the affected PC, and multi-worker recovery during a batch. Verify other GPU backends and native Linux separately. Confirm device evidence on the affected scene and measure diagnostic logging overhead during a long render before release.

## 2026-12-29 · Finished jobs: manual completion and cleanup · acceptance open

Implemented the approved [manual completion plan](https://chatgpt.com/space/page_05edb85dd8a48191ac25541cadd205c0). Ready to review jobs now offer Mark finished alongside Accept render. Manual completion skips verification, records activity and cleanup age, revokes unpublished grants, and cancels an ongoing delivery review. Verified acceptance remains truthful and unchanged.

Every Finished job can use manual archive and its configured automatic schedule, including existing manual finishes, queue-only frames, direct Blender passes and missing, changed, offline or checksum-less deliveries. Preview, commit and automatic selection use the same policy. Input identities, active work, publication recovery, upload reservations, shared references and archive recovery remain protected. Cleanup keeps external outputs, queue frames, previews, logs and history. Dashboard confirmation, settings, archive preview and badge explanations match this behavior.

**Migration.** The additive schema-4 cleanup_finished_at field separates retention age from accepted_at. Existing known finish dates are preserved; unknown legacy dates receive the first migration timestamp once. Disabled/unset schedules stay disabled. Existing configured intervals and policy activation dates still apply. See [decision 015](decisions/015-finished-job-cleanup.md) for rollback and compatibility. No live queue or installation was changed.

**Evidence.** macOS arm64, Python 3.12.14, synthetic renderers and disposable queues. All 19 focused storage/manual finish/archive checks passed, including idempotent legacy migration, unverified output, queue frames, input changes, shared asset pins and archive restart recovery. The added background-review/manual-finish/restart check passed. The 24-test routine reliability suite passed with one configured-SMB test skipped. After adding explicit output-reference and publication-recovery assertions, the changed archive case passed again. All 13 dashboard unit tests passed. Chromium passed at 1440 px and touch-emulated 390 px, including manual completion during review, the confirmation and bulk archiving of Finished queue-only jobs. Python compilation and dashboard JavaScript syntax checks passed.

**Remaining acceptance.** Native Windows/Linux, real SMB/NAS storage and native desktop-shell checks were not exercised. The source workspace has no Git metadata. The publication candidate was reconciled in /private/tmp/queuetie-finished-release against the verified v0.6.4 tag f259b83, retaining the released five custom button slots, frame gallery behavior and polling optimizations. Candidate version is 0.6.5/build 65. The release dashboard passes its 13 Node checks and Chromium desktop/mobile fixtures. Exact-commit hosted validation, packaging and updater rehearsal are pending publication checks. Keep this follow-up open until the remaining platform and release-baseline checks pass.


## 2026-12-26 · M7 follow-up: resilient queue connections · acceptance open

Implemented the approved [connection plan](https://chatgpt.com/space/page_963b89f58bd48191bfe2d21b1caa856c)
using the existing queue UUID, worker IDs, TLS pins and credential stores.
`lan.py` shares one resolver across workstation rendering, standalone launchers
and CLI workers. Recovery discovery locates candidates without granting pairing;
pinned HTTPS verifies the host before sending credentials. A versioned descriptor
provides identity and the secure team port. The workstation independently checks
its team session, then atomically updates both saved routes with the same local
connection ID. Fresh team invites can match an existing saved queue by verified ID.

Host interface refresh reuses the broker and live grants, restores eligible
paired listeners after startup, retries an initially unavailable network and
keeps explicit bind/hostname settings. Nearby pairing stays separately opt-in.
Legacy HTTP team clients remain supported; migrated paired desktop clients use
the additional HTTPS team listener. Workers shows reconnect status, Retry
connection, and a disclosure with the saved address and recovery reason.

**Evidence.** macOS 27.3 arm64, Python 3.12.14, disposable queues and synthetic
renderer data. All 15 new recovery checks passed, including an already-stale
HTTP team record with a saved HTTPS worker pin, unchanged membership and worker
identity, a completed frame preserved byte-for-byte with its timestamp after
restart, running-client recovery after a host port change, revocation, wrong-pin
rejection before credential binding, clone ambiguity, dual-interface identity,
failed persistence, throttling, explicit binds, offline-start retry and stable-ID
deduplication. The required reliability/update suite ran 33 tests successfully
with one SMB-dependent skip. The complete 75-test farm suite also passed with
one optional real-Blender skip (the combined farm/initial recovery run executed
87 tests in 398 seconds). Later focused compatibility and status checks passed.
All 13 Node dashboard checks and Python compilation passed. Chromium passed
queue isolation and reconnect/retry details at 1440 and 390 CSS pixels in light
and dark color schemes with reduced motion. Screenshots were inspected; a
details transition overlap was corrected and an overlap assertion was added.

**Migration and rollback.** Additive `team_recovery_settings` retains the secure
team port without changing the job schema or assignment protocol. Workstation
records add version/queue-ID fields and retain legacy aliases. Standalone
`pairing.txt` and `worker-id` stay authoritative; `connection.json` holds UUID/pin
metadata. Preserve the existing certificate files. Unpinned HTTP records require
one-time verified pairing for relocation. Custom HTTPS keeps normal hostname
validation. Restore stopped pre-upgrade workstation settings with a compatible
host backup when rolling back a migrated secure team route. See
[decision 013](decisions/013-resilient-connections.md) and
[Testing](TESTING.md#resilient-queue-connections).

**Remaining acceptance.** Actual macOS ↔ Windows and Linux network moves without
restart, native firewall/permission prompts, Wi-Fi/Ethernet and multi-interface
switching, physical network loss during upload, the 30-second physical-LAN target,
portable launcher persistence on native platforms, and real mixed-version
installer upgrade orders remain open. Loopback recovery and mocked interface
tests do not establish those outcomes. IPv6-only discovery, browser-only remote
bookmark/cookie migration and router traversal are outside this milestone.
No version bump, package publication, live queue changes or installed-app update.

## 2026-12-22 · Reliability and desktop updates · open

The [reliability audit](audits/2026-12-22/README.md) led to changes in the manager, worker, dashboard, launcher and Blender extension. Frame grants, local receipts and publication now retry busy writer acquisition before touching output. Publication rechecks ownership, shutdown and job state. Interrupted claims reconnect. Workstation shutdown interrupts tracked sockets and the Windows tray retries stop requests.

Dashboard acceptance now starts a cancellable background verification. Repeated clicks share an active check. The manager rechecks the full delivery and the job before accepting. Existing synchronous callers retain their response contract. Visible thumbnails share in-flight conversions, with at most two conversions running. Full PNG requests stream from the recorded destination or the queue-only original.

Local desktop admins can compare installed launcher and Blender profile versions with the manager, update the Mac or standard Windows launcher and get the matching Blender ZIP. The add-on can check the manager from Output Properties. See the [desktop update decision](decisions/005-studio-container-updates.md#desktop-launcher-delivery-amendment).

**Evidence.** macOS 27.3 arm64, Python 3.12, disposable queues. The isolated suite passed 47 checks with the SMB-only trial skipped. Separate tests passed interrupted claims, cancellation of a blocked network request, HTTPS trust, deferred upload recovery, publication interruption, changed delivery rejection, concurrent preview requests and a 6.3-second writer hold. All 13 Node dashboard checks passed. Chromium exercised review cancellation across refresh and version mismatch actions at 1440 and 390 pixels. Blender 5.2.3 passed the factory-default fixture including an add-on mismatch.

For 1,300 APFS clones of one 80,010,173-byte synthetic PNG, the local background action returned in 1.4 ms. A second job completed by 0.81 s. All frames passed by 41.3 s including polling. The clones shared storage. This measures a warm workload and excludes browser latency.

**Migration.** No database migration or worker protocol change. An isolated 0.6.1 runtime upgraded under a copy of the 0.3.2 supervisor using a simulated newer version. Failed startup rolled back. Successful startup and restart retained the queue name and original frame bytes and timestamp. The launcher endpoint upgraded a disposable 0.3.2 app using a local copy of the released Mac ZIP and simulated GitHub transport. The previous bundle was retained. Existing users reload the dashboard after the runtime update to access the new controls. No release or live installation change.

**Open checks.** Exercise the Windows installer and native tray exit across idle, rendering, upload and offline states. Verify the published update channel, mixed-version machines, distinct production-sized frames, and interrupted network storage. The original outage's precise trigger remains unknown.


## Queue storage roadmap milestone 6 — Idle scheduled backups and rotation

**Settings → Queue storage → Backups** offers an opt-in schedule with a seven-day interval and three retained scheduled copies by default. It shows the next due time, last success, overdue status and any backup or rotation problem. The manager waits for rendering, uploads and delivery recovery to settle and records one successful copy for a missed interval. Rotation follows successful verification and preserves manual backups and copies whose identity, contents or lock cannot be verified.

**Evidence.** The macOS disposable farm test held a real worker grant over an overdue schedule, completed the frame, and verified one backup after it became idle. The rehearsal covered recovery after publication and before rotation, a simulated missing destination, the fourth-copy cutoff, and protection for manual, locked and altered copies. A stopped queue copy paused its inherited schedule while the original stayed enabled. The dashboard fixture verified saving a schedule and showing the overdue reason at desktop and mobile widths. Manual backup, restore and interrupted-copy regressions passed.

**Migration and remaining checks.** Schema 4 adds the schedule and scheduled-copy metadata. Existing queues begin with scheduling off. Managed backups disable scheduling and clear their catalog on restore. A stopped queue copy also pauses scheduling when opened from its new folder. Rotation remains tied to the queue folder that created each backup. Windows, Linux and live NAS remain open as requested. Verify rotation on each native filesystem, including handling of a locked backup on Windows and reconnected shares. See [Idle backup scheduling and rotation](decisions/012-scheduled-backups.md).

## Queue storage roadmap milestone 5 — Managed backups and guided restore

The queue host dashboard now creates manual backups from an idle queue in **Settings → Queue storage → Backups**. The catalog shows the size and availability of registered copies. Verify a copy and restore it into a new folder. If the original queue and catalog are gone, check the managed backup by folder path or restore it with the stopped-copy command. The new folder is ready for an explicit queue switch.

**Evidence.** macOS tests backed up a disposable queue with queue-only frames, a queue-owned delivery path, shared asset links, and archived Analytics history. The restored manager rendered a fresh job, and the original external delivery kept its bytes. Tests also recovered a moved backup, rejected a changed file, simulated full disk and manager loss during publication, and verified the existing stopped-copy command. Chromium exercised creation and guided restore at desktop and mobile widths.

**Migration and remaining checks.** Schema 4 adds a backup catalog. Backups preserve queue access settings and need private storage. Managed backup verification requires a compatible renderer and manager. External outputs need separate backups. Windows, Linux, and live NAS verification remain open. Automatic idle scheduling and rotation are the next milestone. See [Managed backups and guided restore](decisions/011-managed-backups.md).

## Queue storage roadmap milestone 4 — Job archiving and delivery protection

Queue administrators can archive one job through **Job actions** or review a selection in **Settings → Queue storage**. Jobs with rendered frames inside the queue show **Queue only** in the list and Board and can be found through the matching filter. Manual and automatic archiving skip those jobs in full. Changed, missing and unverifiable deliveries are also skipped. A verified archive releases saved project inputs and unpinned snapshot assets while retaining the job, delivery references and Analytics.

**Evidence.** macOS tests covered the automatic cutoff, suspended legacy deletion, a mixed bulk selection, a simulated unavailable destination, changed delivery checksums, shared asset pins and manager termination before and after archive commit. The skipped queue-only job remained rerenderable. A disposable Blender run preserved all eight external PNG and queue-only OpenEXR frame hashes. Only the externally delivered job was archived. Chromium verified the badges, filter and bulk preview on desktop and mobile.

**Migration and remaining checks.** New queues default to archiving eligible accepted jobs after 30 days. Existing queues require review of their archive interval. Schema 4 adds archive timestamps and settings. See [Job archiving and delivery protection](decisions/010-job-archiving.md) for rollback details. Windows and Linux remain open as requested, along with verification on a live NAS during disconnection and large-queue archive timing.

## Queue storage roadmap milestone 3 — Analytics and persistent render history

Settings → Analytics shows period and lifetime totals, monthly trends, worker contributions and searchable job history for the selected queue. Worker time is summed across machines. The history shows elapsed time separately and counts reused frames separately from new renders. Reports identify older frames without a known origin and records with missing dates or timing.

**Evidence.** macOS tests verified two concurrent workers contribute two worker-hours during one elapsed hour. The unit fixtures cover a UTC month boundary, repeat saves, partial historical data and case-insensitive search. In a disposable manager, startup rebuilt history for a surviving job, a requeue reused two frames without inflating the rendered count, and deleting the original preserved its name and statistics across restart. The two retained frame checksums matched. Dashboard tests covered desktop and mobile, and manager tests verified administrator access and queue forwarding.

**Migration and remaining checks.** Schema 4 adds a separate summary table and date index. The manager backfills available completed jobs and cannot recover jobs removed before Analytics existed. The table stores no project payload, output path or media. Native Windows and Linux remain open as agreed. Archiving remains a later milestone and must preserve these summaries. See [Persistent render history](decisions/009-render-history.md) for compatibility details.

## Queue storage roadmap milestone 2 — Automatic and manual cleanup

Settings → Queue storage now has separate schedules for render scratch and unused assets, plus a manual preview with category and age controls. The preview shows estimated reclaimable space and why files were kept. The manager rechecks the approved file list before removal and reports the result. A manual run leaves both schedules intact.

Automatic and manual cleanup share the same eligibility rules. They retain active work, incomplete transfers, receipts, publication journals, output references, linked assets and unknown files. This stage handles recognized direct files under inactive work folders and old unpinned cache files. Nested scratch, logs and other previews remain outside the cleanup policy.

**Evidence.** On macOS with Python 3.12, storage and asset unit tests, targeted farm tests, dashboard worker tests and Chromium checks at desktop and mobile widths passed. An output reference added after preview invalidated the approval. Cleanup skipped an interrupted upload and its stale grant was rejected after restart. A manager stopped after the first unlink resumed with a fresh preview and preserved the published frame. A disposable Cycles render queue reclaimed the predicted 233,472 bytes and all eight PNG and OpenEXR checksums matched after cleanup.

**Migration and remaining checks.** Existing scratch retention is preserved and scheduled asset cleanup starts off for existing queues. Both schedules default to seven days on fresh queues. The schema remains at version 4 and records the new asset interval in an additive column. See [Queue cleanup](decisions/008-queue-cleanup.md) for rollback notes. Native Windows and Linux remain open as agreed. Cleanup on a network volume and at large queue scale still needs verification, so this milestone remains open.

## Queue storage roadmap milestone 1 — Storage visibility (open)

Settings → Queue storage now lets queue administrators scan the selected queue. A background manager task reports free space, allocated file bytes where available, a category breakdown, scan time and a conservative estimate under the existing scratch policy. It counts hard-linked assets once and excludes links and other volumes. Partial inventories suppress reclaim estimates. The scan does not change policy, delete files or traverse external output folders.

**Evidence.** Python 3.12 unit tests and macOS disposable farm checks passed for the scan, dispatch during a held scan, manager restart, existing retention and workstation queue routing. Chromium checks cover desktop and touch widths. A synthetic macOS fixture with 50 jobs, 10,000 frame and scratch files and one shared 8 MiB asset accounted for 255,787,008 allocated bytes, matching an independent device and inode inventory. Temporary files made up 163,840,000 bytes, which were eligible in the fixture. The inventory pass took 0.21 seconds. This fixture establishes neither production usage nor actual space freed.

**Blender workload.** On macOS, two jobs rendered a generated Cycles scene to four external PNGs and four queue-owned OpenEXRs. The scan estimated 233,472 bytes reclaimable from disposable scratch. Running the existing manual cleanup reduced both counted queue usage and observed drive usage by that amount. All eight delivered frame hashes matched before the scan and after cleanup. The manager scan took 0.004 seconds for this fixture.

**Network volume.** A disposable folder on a mounted SMB share contained 117,760 allocated bytes, including 17,408 bytes of scratch. The scan matched the independent allocation totals and preserved all fixture contents. This share refused hard links, so network hard-link accounting still needs a compatible share. The fixture did not run a manager or remove scratch on the share.

**Migration and remaining checks.** No database migration or changes to saved settings are required. The estimate covers the current scratch policy. Managed backup sizes will be shown when backup registration exists. File metadata uses a direct non-following stat so Windows can supply volume and hard-link identity. Native Windows and Linux verification remain open. No Windows VM was running and no local Linux test runtime was available. The milestone remains open. Cleanup policy changes, archiving, Analytics and managed backups belong to later milestones.

## queuetie 0.5.0 stable

Published [0.5.0](https://github.com/clonegitroot/queuetie/releases/tag/v0.5.0) from `c3cb1cfb14c468c2847c556b53b50e3776095e1f`. All five [GitHub validation jobs](https://github.com/clonegitroot/queuetie/actions/runs/50647271166) passed. Downloaded and verified all nine packaged assets against the published checksums. The 0.4.18 updater detected 0.5.0, and a disposable upgrade and rollback rehearsal used the same studio runtime contents as the release.

The release includes verified delivery, optional macOS source SMB publication, queue isolation, shorter requeue transactions, and the Smart scheduler fix for a newly free manager. The exact candidate passed local Blender mapped-output, mounted SMB recovery, and desktop and emulated mobile dashboard checks. The public README and both Vibes locales now point to 0.5.0.

## Smart and Super Smart can use a newly free manager

An eligible job on Auto can now consider the manager as a helper even if another job occupied the manager during dispatch. The existing handoff compares predicted savings against reload cost, respects higher priority work, and replans after a frame publishes. When the current allocation has no manager timing, the offer uses the same conservative estimate as other unmeasured helpers. Worker assignments and the queue schema need no migration.

All 21 targeted scheduler tests passed on macOS. The loopback regression held the manager on the first job while a remote worker completed sampling and began the second job's main render. Once the first job ended, the manager joined the second at a publication boundary. The fixture checked all 60 frame files byte for byte and verified rejection of an upload from the old attempt. Real Blender timing and mixed platform coverage remain part of the wider Super Smart acceptance milestone.

## Requeue writer contention and interruption recovery (passed on macOS)

Requeue now prepares project and snapshot files and verifies retained frame checksums in a temporary queue directory before taking the SQLite writer. The transaction rechecks the original job and source metadata, promotes the prepared folder and records the replacement. Startup removes abandoned preparation folders and promoted folders without committed jobs. Committed jobs keep their files. Retained EXR references point to the final queue folder.

No schema or request format changed. Existing queued jobs and published output need no migration. If the original is removed, newly aborted or canceled, or its source metadata changes during preparation, refresh the queue before retrying. The existing keep and explicit overwrite options still apply.

Six targeted tests passed on macOS. A disposable worker renewed beyond its original 20-second lease and published verified bytes while another job was held in requeue checksum verification. Abrupt exits during preparation and after folder promotion left the original bytes and modification time intact. Startup discarded the incomplete replacement, rejected stale uploads, and a retry produced one replacement. Additional checks covered retained EXR references, output collisions, explicit overwrite recovery, and requeue of managed snapshots.

The lease test simulates slow storage by holding verification on a local queue. No live storage throughput, Windows or Linux behavior, or retry after a lost response to an already committed requeue was measured.

## Dashboard queue isolation (passed on desktop and emulated mobile)

The dashboard drops responses from earlier queue selections and clears queue-specific notifications, jobs, worker controls and forecasts when the active queue changes. The workstation router checks the queue identifier from updated dashboards before routing a request. This prevents a stale read or mutation from landing on the newly selected queue. Existing clients can continue sending requests without the header. No queue migration is required.

On macOS, the Chromium browser regression passed at 1440 px with the desktop select and at 390 px with touch emulation and the mobile queue menu. Both runs held old job and notification replies until after switching between queues with the same notification ID. Neither old reply repainted the dashboard. Open and dismiss targeted the new queue. The real workstation switch test also passed with stale read and write rejection. Four inbox tests and 13 dashboard unit tests passed.

The mobile check used browser emulation. Physical phones and Safari were outside this milestone's verification.

## SMB delivery integrity acceptance (passed on macOS)

The opt-in macOS source workflow uses the existing Keychain SMB login and a signed SMB session to rename a staged frame with replacement disabled. Local paths continue through their existing publication methods. No queue schema migration is required. The optional client and mapping are documented in Testing. Existing pending SMB jobs need that mapping during recovery. The optional client was installed in a temporary test directory. Packaged installers have no new dependency.

All six delivery review tests passed on macOS. The mounted-share test published and accepted a PNG, preserved bytes placed at the destination by another writer, and killed the manager after the SMB rename but before the database commit. On restart, the manager checked that the remote stage was gone and that the final file matched the journaled checksum. The recovered job was accepted with the same bytes and modification time. Earlier checks covered valid EXR replacement and the 1.87 GB warm-cache SMB sequence. These satisfy the mounted-share acceptance scope. A physical disconnect, other SMB servers and packaged rollout remain separate verification work.

## SMB server-side rename investigation (open)

The proposed transport must issue SMB FileRenameInformation with replacement disabled. The mounted filesystem rejects exclusive rename. The installed macOS SMB client exposes a private mount-session API, but the inspected exports did not provide a supported rename entry point. No Kerberos ticket or separately configured SMB client was available to authenticate a direct SMB request.

Use an authenticated test client scoped to the disposable output folder. First prove that the server refuses a destination collision and preserves both files. Then wire the operation into frame publication and test manager interruptions immediately before and after the server commits the rename. Recovery must reconcile the original journal against the mounted destination before marking the frame published. Keep this milestone open until direct publication, collision protection and interruption recovery pass on the mount.

## 2026-12-20 — SMB publication and sequence verification (open)

macOS now tries an exclusive rename after a destination rejects hard links. Collision coverage on APFS verifies that this preserves existing output bytes. The tested SMB mount rejected both operations for a new filename. The manager now reports the unsupported destination directly and leaves the final filename absent. No schema or configuration migration.

Seven targeted macOS tests passed, including the SMB publication refusal and acceptance paths, manager restart with a received frame, and rejection of stale replay. Restart tests used local output because the mounted share could not publish an initial frame. Successful direct publication and interruption recovery on SMB remain open. The next option to evaluate is a server-side SMB rename with replacement disabled, which needs an approved transport and credential design.

The checksum scan read 300 synthetic 1080p PNG files totaling 1.87 GB on the mount in 0.97 seconds immediately after writing them. The fixture used identical image content and did not evict client or server caches. This is a warm-cache acceptance measurement, not an estimate of network throughput. Moving the last frame aside blocked verification and restoring it passed.

## 2026-12-20 — Delivered frame checksums

New deliveries record SHA-256 checksums in the queue when publication finishes. The existing journal carries the checksum through interruption and recovery. Accept render reads the delivered files and reports the first mismatch. Verified requeues and stopped queue copies retain checksums. No database schema change.

Existing frames without a checksum remain intact. Accept render cannot verify them and asks for a new render to a versioned destination. Keep existing frames only retains frames that match a recorded checksum. No historical checksum is inferred from files present after an upgrade.

On macOS, 14 targeted tests passed. These covered PNG acceptance on mounted SMB after local publication, EXR staging and a valid EXR replacement, checked requeue, worker restart and stale replay, and verification of 10,000 tiny local PNG files in 0.53 seconds. On SMB, removing or replacing the output blocked acceptance and restoring the original let it pass. The sequence timing measures checksum verification only.

Direct publication on the tested SMB mount remains open. The share rejected hard links and exclusive rename. An ordinary rename would lose protection against concurrent overwrite. The SMB acceptance fixture copied a published frame to the share and redirected the disposable job's output reference. Full-size sequence timings, other share configurations, and Windows and Linux remain unverified.

## 2026-12-20 — Delivery acceptance integrity (open)

Accept render now validates each frame at the delivered path using the selected renderer's validator and checks that its file identity stays stable during validation. An unavailable or invalid frame leaves the job in review. There is no schema migration. Legacy references and queue-local frames use the same validation.

On macOS, both delivery review tests passed with a disposable loopback queue. The acceptance case covers a missing, empty and truncated PNG, then restores the original and verifies its bytes after acceptance.

Remaining checks include EXR, network storage and large sequence timings. A valid replacement can still pass because the queue does not persist the original publication identity for acceptance.

## 2026-12-19 — 0.4.17 stable publication

Published [queuetie 0.4.17](https://github.com/clonegitroot/queuetie/releases/tag/v0.4.17) from `a82b8d532d4357443098b85bdb0b7bab1bf1473f`. All five [GitHub validation jobs](https://github.com/clonegitroot/queuetie/actions/runs/50524173616) passed. Downloaded all nine release assets and verified their SHA-256 checksums. The released manager runtime matched the package used in the disposable 0.4.16 upgrade and rollback rehearsal. The 0.4.16 updater sees 0.4.17. Updated the GitHub download links and verified the English and German Vibes project pages and grid membership after a private webspace backup.

## 2026-12-19 — Integrated queue dashboard acceptance (open)

The same disposable 305-job queue exercised the partial queue forecast, Board, Copy path, queue defaults, per-job batch controls and the job inspector. At 1280 px, expanding and collapsing a job left Board tracks unchanged. At 320 px the stage picker snapped Rendering to a full-width 288 px track. The forecast breakdown fit the phone viewport, Copy path reported success, and the per-job Fixed value saved on desktop persisted on phone. The inspector updated from estimated timing to actual timing when polling saw Ready to review and kept Frame breakdown open. At 390 px in the light theme, saving the Smart default and reopening the completed inspector passed without horizontal overflow. iPhone 17e Simulator Safari on iOS 27.2 rendered the live Queue and forecast. The interaction checks used the in-app desktop browser at responsive widths.

The integrated phone check exposed a 36 px height on the inspector batch buttons. The style now provides 44 × 44 px mode targets and a 44 px Save target in the inspector. The macOS and Linux Validate lanes now explicitly run the forecast regressions.

**Automated checks.** All 172 Python tests passed on macOS with installed Blender, including the mapped-share case. All 13 dashboard tests passed. Python compilation, inline JavaScript syntax, release shell syntax and macOS plist validation passed.

**Before release.** Verify physical-phone touch, swipe and clipboard behavior. Check the Windows and Linux dashboards and clipboard, native browser zoom and system reduced motion, and forecast calibration on mixed physical workers. Reconcile this source snapshot with the last shipped ref and choose the next release version. Run Validate on the reviewed release commit, verify the installers and archive checksums, and rehearse the updater with the prepared runtime before publishing. Verify the release assets, live updater and both Vibes locales after publication.

## 2026-12-19 — Job details and timing

Render settings appear above Frame breakdown. The breakdown starts closed for each job and keeps its open state while the inspector refreshes. Rendering shows the start, estimated remaining time and estimated end when available. Jobs with a completed render show the actual end and duration. Stale estimates are hidden after pause, failure or completion.

**Checks.** All 13 dashboard tests and the inline JavaScript syntax check passed. On macOS, the disposable dashboard showed the correct Rendering, Ready to review and Done timing fields at 1280 and 320 CSS pixels without inspector horizontal overflow. An open breakdown stayed open as live polling changed Rendering to Ready to review. Opening another job started with its breakdown closed. Native phone hardware was outside this browser viewport check. The manager data and API need no migration.

## 2026-12-19 — Render controls and Settings (open)

Queue defaults and per-job render settings now share an icon selector for Unlimited, Fixed, Smart and Super Smart. The selected mode has a visible label. Arrow keys move through the selector and only Fixed shows a frame count. Older managers without the Super Smart setting offer the three supported modes. Pending selections survive dashboard refreshes, and default drafts follow the selected queue.

New browser shortcut layouts include Copy path. Existing layouts keep their selected actions and order. The card and Output inspector resolve the same platform path and label the original-path fallback. The inspector Pause and Resume controls use the same accessible icons as the cards. Settings uses the shared spacing scale and previews the selected shortcut icons.

**Checks.** Twelve dashboard tests passed, including legacy mode handling, draft isolation, platform resolution on macOS, Windows, Linux and iPhone, original-path fallback and clipboard denial. Inline JavaScript syntax and Python compilation passed. On the disposable macOS dashboard at 1280, 320 and 390 CSS pixels, verified 44 px mode and Copy path targets, no page overflow, keyboard mode selection, persisted queue defaults and shortcut order, a saved per-job Fixed value, and Copy path feedback from the List, Board and Output panel. Verified Pause and Resume from the phone-width Board. Captures used synthetic data in the light and dark themes.

**Migration and remaining acceptance.** The current settings API and browser preference format carry the new actions without a queue migration. Physical-phone touch and native Windows and Linux clipboard checks remain open.

## 2026-12-19 — Board stage stability (open)

Board stages now appear in this order: Attention, Queued, Rendering, Ready to review and Done. Empty stages close automatically and reopen when work arrives. Manual choices are stored per queue and override automatic behavior. Headings retain their total counts during search. Desktop stages use stable track sizes and scroll gutters. Mobile stages use one full-width track each and the Queue controls sheet can jump to any stage, including a closed one.

**Checks.** On macOS with a 305-job disposable queue, expanding and collapsing a long-name job moved all desktop column edges by 0 CSS px at 1280 px. At 320 px, expanding a Done job left all five 288 px tracks and the 1184 px horizontal offset unchanged. At 390 px, the browser's horizontal gesture moved from Queued to Rendering and snapped the sole visible stage at the left edge of the 358 px scrollport. The picker jumped directly to collapsed and expanded stages. Live polling opened Rendering at one job and closed it again at zero. A manually closed Attention stage stayed closed when its count grew from one to two. Verified keyboard disclosure and focus, reload persistence, a no-match search, pointer drag reorder and keyboard reorder. Eleven dashboard tests, inline JavaScript syntax and Python compilation passed.

**Migration and remaining acceptance.** Collapse preferences are local to the browser. The queue database needs no migration. Physical-phone touch, native Windows and Linux dashboards, and live mixed-platform coverage remain open. Job details remain a later milestone.

**Motion and shortcut polish.** Desktop Board tracks ease between measured widths. Stage content reveals or fades out on desktop and mobile, and a rapid reversal starts from the current visual state. Mobile tracks keep their full width and snap position. The configured Pause / Resume shortcut sits beside the job chevron in List and Board, including compact cards. Existing shortcut choices apply to the new placement without migration.

**Polish checks.** On macOS in the desktop app browser with 305 synthetic jobs, verified intermediate desktop track widths and keyboard focus during rapid reversal at 1280 px. At 390 px, the Queued track stayed at 358 px and its scroll offset stayed at 366 px through closing and reopening. At 320 px the track measured 288 px and the header action retained a 44 px square target. A disposable fixture with Reduce Motion enabled applied the desktop width immediately. Verified Pause and Resume from a compact job in both views and verified that clearing its shortcut removed the header control. Thirteen dashboard tests and inline JavaScript syntax passed. Physical touch and native Windows and Linux checks remain open.

## 2026-12-19 — Queue forecast and worker counts (open)

The Queue heading shows projected time to finish and opens a breakdown by hover, keyboard or tap. The breakdown shows combined render time and counts jobs omitted for missing timings, blocked jobs and paused jobs. Approximate values use ≈. An empty queue has no estimate, and a queue with active work but no usable durations shows **Awaiting estimates**. Forecasting uses the entire authorized queue regardless of Board and List filters.

The manager overlays projected job order on a snapshot of compatible workers, current owners, retry delays and output directory occupancy. Live jobs reuse the existing ETA and Super Smart tail. Inferred work uses recent same-job timings and can reuse history from an identical managed requeue snapshot on a matching executor. Missing timings and uncertain releases reduce forecast coverage. The forecast serializes use of busy lanes through the estimated job finish, so it can miss capacity released early by an individual lane. Unmeasured queued jobs and restart or transfer costs without evidence can also move the actual finish outside the estimate. The worker summary counts the render-enabled manager once and excludes a busy or unavailable manager from ready capacity.

**Migration.** The forecast route uses the existing authorized queue scope, including saved team connections. Its cached calculations are read-only and expire after two seconds. The existing jobs array and saved queue schema need no migration. Older managers keep serving the dashboard with the estimate hidden.

**Checks.** Nine Python forecast cases and ten dashboard tests passed on macOS with Python 3.12. The deterministic fixture verified 3h to finish and 6h combined on three workers, and 6h for both on one worker. Tests also checked unequal speeds, reload costs, managed history, lost capacity, retained frames and read-only database state. The targeted loopback runs passed for desktop and studio worker counts and for a live forecast that refined after a manager restart while preserving frame bytes and rejecting a stale grant. The full regression run completed with 168 tests and one optional Blender case skipped. That mapped-share case passed separately with the installed Blender. The nine forecast cases and two targeted loopback runs passed again against the final forecast code. In both themes with 305 synthetic jobs, keyboard and pointer opened the breakdown at 1280 and 320 CSS pixels. Escape dismissed it, the mobile target measured 44 px, and the page had zero horizontal overflow at both sizes. A fresh forecast request took 9.74 ms in that fixture. Twenty-five successive cached HTTP reads shared one snapshot and took 0.22 ms median and 0.33 ms maximum. With 305 unfinished jobs and one simulated local worker, three fresh HTTP reads took 27.78–47.91 ms and 25 cached reads took 0.27 ms median and 0.59 ms maximum.

**Follow-up checks.** The forecast opened by keyboard and closed with Escape in a 2× CSS zoom fixture without horizontal overflow. Its disclosure used a zero-second transition and opened in the simulated reduced-motion fixture. All nine forecast tests passed again.

**Remaining acceptance.** Physical touch, native browser zoom and system reduced-motion settings, native Windows and Linux, and forecast calibration over a physically mixed farm remain open.

## 0.4.15 queue refresh repair

Super Smart's additive fields were only created for unversioned queues. Existing schema 4 queues could start 0.4.15 but fail to list jobs with `KeyError: 'super_smart'`. The joined workstation reported HTTP 502 because the host closed the request. The manager now applies the additive migration on every supported queue startup. The schema version stays at 4 and existing job settings and outputs are preserved.

Verified on the affected Windows host with a backed-up runtime module and a full launcher stop/start. The host displayed 34 existing jobs and the joined macOS workstation returned all 34 through its job endpoint. One existing job still showed its earlier failure and was left available to retry. Published [0.4.16](https://github.com/clonegitroot/queuetie/releases/tag/v0.4.16) from `64bcf4f4e94c05bf506f079a188787936efffe61`. All five GitHub jobs passed and nine downloaded packages matched their checksums. The exact runtime upgraded a disposable 0.4.14 queue and preserved its saved job, frame bytes and timestamp. The stable updater detected 0.4.16, and both Vibes locales were updated after private backups.

## 0.4.15 stable publication

Published [v0.4.15](https://github.com/clonegitroot/queuetie/releases/tag/v0.4.15) from `c6140b15f4d445aa044cbf72f5c66e38ca22e764`. All five [GitHub validation jobs](https://github.com/clonegitroot/queuetie/actions/runs/50490967676) passed. All nine platform and runtime packages matched the downloaded SHA-256 manifest. The 0.4.14 supervisor rejected a broken candidate and installed the tested 0.4.15 runtime while retaining the rendered frame bytes and timestamp. The English and German Vibes project copy was published and verified after private database and theme backups. Physical acceptance remains open as described below.

## 2026-12-19 — Super Smart Phase 2 (open)

The manager compares even and odd positions in the requested sequence, including stepped jobs. It requires two observations per phase on at least two workers, agreement on the contrast between phases and a consistent pattern within each phase. It rechecks the classification as production frames arrive. A confirmed alternating workload uses the average cost of a cycle for each worker. Uniform and alternating work use contiguous Smart shares with an allowance for time between accepted frames beyond reported rendering. For variable sections the planner compares grouped and contiguous runs against Smart, including observed publication time, with up to 24 target groups per worker before gaps. Groups share a launch. The live ETA follows the largest calibrated remaining lane including estimated delivery. It falls back to regular Smart during incomplete coverage or worker loss.

**Tuning evidence.** Early seven-pair comparisons missed limits on alternating (+6.23%) and uniform (+9.66%) work. Clustered gains varied from 10.51% to 8.25%. Smaller groups give the planner more ways to balance a costly section. The 5% predicted-gain cutoff, interruption safeguards, sample count cap and queue default remain unchanged.

**Final loopback comparison.** Apple M5 Max, 18 cores, 36 GiB, macOS 27.3 arm64, Python 3.12.14. Seven pairs per trace with alternating run order, reversed 1× and 2× worker speeds between trials, 45 ms per launch, fresh disposable queues and normal OS caches. Synthetic delays, real local HTTP and publication, no concurrent render suite. Each mode produced identical generated PNG bytes for all 411 frames or 1,449 frames for the hidden spike. The [raw measurements](benchmarks/super-smart-phase2.jsonl) include sequence digests, classifications and per-run idle tails. Values are medians, Smart → Super Smart. Timing columns use seconds.

| Trace | Wall | Change | First pass | Launches | Replans | Idle A / B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Uniform | 3.740 → 3.761 | +0.55% | 0.283 → 0.290 | 4 → 4 | 0 → 0 | 1.01 / 1.65 → 1.35 / 1.50 |
| Clustered | 7.571 → 6.411 | -15.32% | 0.280 → 0.541 | 10 → 4 | 3 → 0 | 2.10 / 1.95 → 1.11 / 1.20 |
| Alternating | 5.824 → 5.864 | +0.69% | 0.281 → 0.292 | 4 → 4 | 0 → 0 | 1.59 / 1.41 → 1.61 / 1.35 |
| Hidden spike | 14.706 → 13.920 | -5.35% | 0.277 → 0.563 | 8 → 4 | 2 → 0 | 2.81 / 1.82 → 1.82 / 1.56 |

All four loopback targets passed. The clustered target is at least 10% faster. The other traces allow up to 5% slower. Results describe this synthetic workload and do not establish a production speedup.

**Checks.** All 162 Python regressions passed on macOS, including installed Blender mapped-share delivery, inheritance, stepped restart, stale publication fencing and byte preservation. The variable group tuning landed during the regression run. The final focused timing suite passed separately. Eight dashboard tests, Python compilation and inline JavaScript syntax passed. The in-app browser showed a 301-job disposable queue with no frame slider before opening the measured job. Confirmed zoom, stable legend colors, keyboard selection, forecast versus actual details and zero chart overflow at 320, 390 and 1280 CSS pixels after removing the slider's default horizontal margins.

**Migration and acceptance.** No additional migration beyond the additive fields described below. Disable the option to return to regular Smart. Keep the stopped pre-upgrade backup for older binaries. The queue default stays off. Physically unequal Blender workers with matched cache conditions, native Windows and Linux integration, and physical touch remain open. No publication or deployment.

## 2026-12-18 — Super Smart task sizing (open)

Super Smart is an opt-in under Smart for queue defaults and individual jobs. The manager keeps accepted samples as final output, learns relative speeds from nearby production timings, and uses the estimates for assignment, ETA and conservative handoffs. The expanded Tasks view shows a zoomable complexity and worker track with measured, predicted and unknown frames. Existing job priority, publication grants and worker eligibility remain authoritative.

**Baseline and migration.** The dispatch, storage and dashboard source in the local snapshot matched the verified [0.4.14 commit](https://github.com/clonegitroot/queuetie/commit/fa224612d089fd7db638d2020620db46a4a44870) before the Super Smart changes. The local release labels were still 0.4.7 and were reconciled with the verified source. Startup adds queue and job defaults, stored sampling fields and a table for assignment forecasts. The changes are additive and idempotent. Explicit off overrides a queue default of on. Omitted fields use the queue default at submission and preserve a saved toggle on settings edits. Disable Super Smart to return to regular Smart, and keep a stopped backup for restoration with older binaries.

**Scheduling choices.** The initial pass keeps the four baseline positions and uses available slots for neighboring comparisons and wider coverage. Additional comparisons ride on normal production assignments rather than opening a separate scene pass. Unknown sections use nearby evidence with declining confidence. Three agreeing pairs are required before trusting a relative speed and the scheduler retains the current Smart cooldown and gain thresholds. Forecasts are recorded with the grants they describe. An opt-in during rendering takes effect at a normal publication boundary without requiring a restart.

**Functional evidence.** On macOS arm64 with Python 3.12 and Blender 5.2.3, the focused timing and lane policy suites passed. The stepped recovery scenario verified the persisted sample budget, stale grant rejection, no duplicate render after restart, output bytes and timestamps, live toggling, and heatmap timings for a submission that omitted the renderer version. Both legacy queue fixtures migrated with Super Smart disabled and preserved their published frames. The Blender extension submitted inherited settings over shared paths and an explicit off override using a managed snapshot. The dashboard saved the queue default. At 390 px and 1280 px the 1,449-frame fixture supported range selection, zoom, keyboard frame navigation and forecast versus actual details. In a 301-job disposable queue, the list mounted no charts and opening the measured job created one chart with working keyboard selection. Seven dashboard unit tests and static syntax checks passed.

A generated 12-frame Cycles animation rendered in both modes with Blender 5.2.3 on one Mac using the manager and a single-threaded loopback worker. The PNG image data matched for every frame. Full PNG files differed between runs because of Blender metadata. The test validates rendering and delivery through both executors on one machine.

The macOS Python regression run passed 153 of 154 cases in four groups. The optional real-Blender mapped-share test was skipped in that run and passed separately with Blender configured. The final focused timing suite and revised legacy migration and stepped restart tests also passed.

**Timed loopback comparison.** Three runs per mode and trace on an Apple M5 Max (18 cores, 36 GB) with macOS 27.3 and Python 3.12.14. The manager accepted every frame through the regular worker publication path. The workers used 1× and 2× injected render speeds, 45 ms per launch, and actual local HTTP delivery. Checked every PNG byte against generated output. The sequence digest matched across all six runs for each trace.

| Trace | Median wall time, Smart → Super Smart | First pass | Launches | Boundary replans | Claim wait by worker A / B |
| --- | ---: | ---: | ---: | ---: | ---: |
| Uniform, 411 frames | 3.81 → 4.16 s (+9.4%) | 0.28 → 0.29 s | 4 → 4 | 0 → 0 | 0.71 / 0.70 → 0.93 / 0.97 s |
| Clustered, 411 frames | 7.33 → 7.00 s (−4.6%) | 0.28 → 0.28 s | 10 → 4 | 3 → 0 | 1.63 / 1.77 → 0.89 / 0.96 s |
| Alternating, 411 frames | 5.74 → 7.89 s (+37.5%) | 0.28 → 0.28 s | 4 → 6 | 0 → 1 | 0.98 / 0.99 → 0.96 / 1.21 s |
| Hidden spike, 1,449 frames | 15.11 → 15.19 s (+0.5%) | 0.27 → 0.57 s | 12 → 6 | 4 → 1 | 1.79 / 2.84 → 1.22 / 1.10 s |

**Release gates.** Keep this milestone open. The clustered improvement fell short of the 10% target and uniform work exceeded the 5% regression limit. Alternating timing needs stronger rejection of misleading pair evidence and assignment changes. The measurements include startup and delivery. Other verification ran during parts of the loopback tests, so repeat an isolated, interleaved comparison before broadening use. The production comparison on physically unequal workers, Windows and Linux integration, and physical touch testing remain open.

## 2026-12-18 — Large scene submissions (0.4.14, field verification open)

The manager adds queue-wide upload settings and a notification recipient column on startup. Shared scenes and snapshot archives default to unlimited with a 10 GB reserve. Administrators can adjust whole decimal GB values. Admission accounts for concurrent requests and a second copy for stored ZIP extraction. The 8 GiB store target applies to reclaimable content. Existing pinned inputs stay protected. Upgrade managers, workers and the Blender extension together for large snapshots. Use a stopped-queue backup for rollback because older managers cannot filter private submission notices.

On macOS arm64 with Python 3.12 a disposable manager accepted a generated 2,529,609,064-byte file through both routes. Confirmed stored size, independent limits, concurrent reservations, settings persistence, role enforcement and notification visibility. A physical Windows team transfer and production render remain open.

## 2026-12-18 — Conservative Smart scheduling (open)

The manager now requires three timed frames from each busy worker. The proposed integer split must shorten the predicted remaining time by more than 20% and more than the largest estimated startup cost after charging each machine for setup. Each of the last three observations must support that split. The existing 120-second cooldown only applies to speed changes.

Late arrivals need a predicted net gain above 10%. Without history, assume 1.5 times the slowest active frame duration and at least one such active frame of setup. Use the first accepted frame as a baseline for workers without timing reports. Retain 75% of the previous startup estimate as a floor across a planned split. These are initial tuning values. Keep handoffs, priority, worker loss recovery and manual resizing separate.

Smart render logs include first-frame timings, decisions and end-of-batch results. Startup is an estimate that includes transfer, publication and possible renderer warmup. No settings, queue schema, protocol or existing frame migration is required. The changes apply when the updated manager runs. Fixed and Unlimited scheduling retain their prior behavior.

On macOS arm64 with Python 3.12.14, all 147 Python tests passed in three groups of 49, including seven timing tests, 14 lane policy tests and four Smart farm tests. Compilation and all seven dashboard worker tests passed. Two farm scenarios now wait for each simulated frame to publish in a defined order so the intended worker reaches the next frame boundary. A disposable Blender CPU comparison delivered eight 64×64 PNGs in each mode (Smart and Unlimited). The optional Blender worker mapped-share test also passed. Synthetic coverage includes a single decision over 1,449 frames, a transient slowdown, uneven startup costs and sustained speed differences. It does not establish a production speedup.

Windows acceptance remains open. Existing logs showed a roughly 2.7-second median between saves early in the render and 25.6 seconds in the final uninterrupted batch. Missing asset warnings occurred in both sections. The log lacks GPU telemetry and historical decision triggers. Follow the [controlled Windows comparison](TESTING.md#smart-scheduling-and-windows-timing) before attributing the slowdown or claiming a reduction in total render time.

## 2026-12-15 — Windows online updater file replacement

Close the synced temporary JSON file before atomically replacing update status or marker files. Keep the existing formats and queue storage. Initial failures now record the underlying filesystem error in the manager log. Windows Setup remains linked in the update dialog, and the guide and release checklist explain the one-time manual upgrade from affected Windows versions.

On macOS, the metadata replacement test passed, including failure cleanup and preservation of the previous JSON. The disposable desktop supervisor test passed an upgrade and forced rollback with rendered frame preservation. Windows CI now invokes the metadata test. Its Windows result, the packaged Windows upgrade and rollback rehearsal, and publication remain open.

## 2026-12-15 — Failed job finish and card controls

Authorized users can mark failed jobs finished from Job details. Done keeps the original error, logs, and partial frames. The existing finish timestamp and manual-finish retention rules apply. No migration.

Collapsed cards open when clicked or tapped, and a 44 px chevron handles keyboard expansion and collapse. Card transitions respect Reduce Motion. Job action disclosures now have their own row in the dialog.

On macOS, seven dashboard tests, seven storage tests, and two disposable farm tests passed. The farm checks covered failed jobs with zero and partial frames, paused jobs, viewer permissions, and identical partial frame bytes and timestamp after restart. Inline JavaScript syntax passed. Browser checks at desktop and narrow widths, physical touch, and publication remain open.

## 2026-12-15 — Dashboard render progress and timing

Restored frame progress on active renders and expanded cards with frames. The dashboard uses more of the viewport, Board cards use smaller text, and entries and disclosures have longer fades with Reduce Motion respected.

Existing queues gain two nullable render timestamps on open. Timing starts at first recorded dispatch and ends when the manager moves the render to Ready to review. Elapsed duration includes pauses and retries after that start. Historical timestamps are left blank where unavailable. Acceptance and finish-date sorting still use the existing finish fields.

Verified on macOS with seven dashboard tests, seven storage tests, two disposable farm tests, and an inline JavaScript syntax check. Browser visual acceptance remains open.

### 0.4.8 stable publication

Published [v0.4.8](https://github.com/clonegitroot/queuetie/releases/tag/v0.4.8) from `c0ea2919f88afcfd6c56e31eb20ad14ecb984980`. All nine uploaded packages matched their downloaded SHA-256 checksums. The signed macOS archive contained the reviewed dashboard and manager code. [CI](https://github.com/clonegitroot/queuetie/actions/runs/49560980981) passed Linux farm and installer plus Windows launcher and installer. Hosted macOS was still queued. On local macOS, the farm run passed 57 of 58 tests with the opt-in real Blender test skipped. Seven asset path, seven storage and seven dashboard tests passed. Browser visual acceptance remains open.

The 0.4.7 desktop supervisor rolled back a broken candidate and then installed the exact 0.4.8 archive. A disposable queue retained its rendered frame bytes and timestamp. The 0.4.7 updater detected the live update and its digest-qualified runtime. The public README and both Vibes locales now describe the release. Both public listings still include queuetie, and Work visibility was preserved after a private webspace backup.

## 2026-12-13 — 0.4.0 development · A, delivery protection, open

Implemented create-only frame installation with journal recovery, acceptance-based retention and a manager-side Blender File Output check. See [decision 007](decisions/007-delivery-protection.md). Schema 4 adds nullable jobs.accepted_at on open. No legacy acceptance inferred. Drain and back up the stopped queue and external deliveries. Disable retention before rollback. No publication or deployment.

Isolated macOS arm64, Python 3.12, Blender 5.2.3. All 26 focused Python tests passed (collision, accepted retention, five crash phases, real mapped Blender worker, storage, asset paths, devices), three Node tests passed, dashboard syntax and plist passed. Audit side.py blocked both scenes with zero side files. lifecycle.py retained the aged partial row and PNG. L02 still reproduced.

Open gates include the complete regression run, nested and linked compositor cases, scene-load overhead, conflict resolution UX, mount identity, non-link-capable shares, Windows/Linux and real farm qualification. No automatic replacement. L01 and L02 require milestone B. Remaining scheduler and studio work follows the audit roadmap.


## 2026-12-13 — Live task sizing and overlapping queue jobs

The manager now replans unfinished frames after size changes and new eligible worker arrivals at frame boundaries. Unlimited shares work evenly and Fixed retains existing groups unless too few would leave machines idle. Smart retains measured weighting. The dashboard shows granted task groups and explains when changes apply.

While the final task of each running job is in flight, spare executors can start the next eligible job. Jobs sharing a resolved output directory stay sequential to reduce the risk of conflicting writes. Update drain, host restart and deletion account for all active jobs.

On macOS arm64 with Python 3.12, 101 Python tests passed across the grouped regression run and focused checks, including the separately enabled installed Blender mapped-output test. Compilation and three Node dashboard tests passed. Disposable Color Bars queues covered solo local Unlimited to Smart, a late remote joining Unlimited, large Fixed groups, Smart to single frames to Unlimited, two jobs draining together, same-folder exclusion, restart of both jobs, stale upload rejection and preservation of published bytes and timestamps.

No schema, protocol or settings migration is required. Existing Unlimited jobs can now use multiple machines. Pin a job to one machine to keep it there. Drain all active jobs before downgrading. This is a local source change. Native Windows and Linux execution, physical multi-machine Blender overlap and a graphical walkthrough remain open.

## 2026-12-11 — 0.3.5 stable release published

[GitHub v0.3.5](https://github.com/clonegitroot/queuetie/releases/tag/v0.3.5)
targets commit `043aa31171003346294310e3201c6ccdfd1b4407`.
All five [release CI jobs](https://github.com/clonegitroot/queuetie/actions/runs/48760587014)
passed, as did the real Blender mapped-output and VPN upload regressions.
All nine publicly downloaded packages matched their SHA-256 manifest.
The 0.3.4 supervisor rolled back a defective candidate and installed the
exact 0.3.5 archive in rehearsal. A separate disposable 0.3.4 queue
installed 0.3.5 through the live stable feed and retained its settings.
The existing 0.3.4 QNAP image can install the 0.3.5 runtime. The English
and German Vibes pages were updated after private backup and verified.

## 2026-12-11 — QNAP output routing and VPN upload controls

New Blender submissions on older QNAP images using the standard
`/queue/outputs` root default to mapped project output when the image
does not specify a policy. Explicit centralized delivery remains
available. Previously queued jobs and published files keep their paths.

The workstation's VPN setting has a separate enable switch and saved
folder. Upload pause and resume are independent of render pause. An
in-flight upload can finish. While paused, the worker can finish and
stage the current assignment and continues heartbeat renewal while
connected. It waits before requesting another assignment. If the lease
expires, staged files remain for manual recovery and a stale upload
cannot replace the manager's result. Existing configured folders remain
enabled by default. No queue migration is needed.
Verification on macOS used real Blender and a disposable manager with the
older QNAP environment. A normal render delivered three readable frames
to the mapped Blender destination. The TLS workstation regression
verified upload controls are limited to VPN mode, observed a
heartbeat while a staged frame remained local, resumed the same bytes,
and rejected stale publication after a manager restart.


## 2026-12-11 — 0.3.4 stable release published

[GitHub v0.3.4](https://github.com/clonegitroot/queuetie/releases/tag/v0.3.4)
targets commit `daf945b7c402ba5c0c8d933cb7d3d65a4ead1acf`.
All five [release CI jobs](https://github.com/clonegitroot/queuetie/actions/runs/48756609422)
passed. The signed macOS launcher started on a disposable queue and the
real Blender worker delivered frames to a mapped test share. The prior
stable supervisor rolled back a deliberately broken candidate and then
installed the exact 0.3.4 runtime. A second disposable 0.3.2 launcher
installed 0.3.4 from the public update feed and retained queue metadata.

The [QNAP build](https://github.com/clonegitroot/queuetie/actions/runs/48756717113)
exported and re-imported the classic AMD64 archive using Docker Engine 24.
The downloaded public packages, image and Compose file matched their
published SHA-256 manifests. The image digest is
`1785dbe413153f9e584f2cb966fd1efed26a7bddbce68cdb65942cdefcf37d33`.
Physical server deployment was deferred at the owner's request. Physical
Wake-on-LAN was outside the release verification. GitHub's main README
links to the new downloads. After the hosting SSH session was reopened,
the site database and theme were backed up privately. The English and
German Vibes pages were updated and verified, including the stable
desktop, QNAP image and Compose downloads.

## 2026-12-11 — Graphical backup and restore on Windows and Linux

- **Windows** — The native launcher uses the stopped-queue copy service
  through Blender's bundled Python. A verified restore selects a new queue
  folder for the next start. Exact-commit installer checks copied and
  restored a disposable queue, compared SQLite and frame bytes, and started
  the restored queue on Windows.
- **Linux** — The Debian package installs **queuetie Queue Backup** and the
  portable suite includes the same tool. Zenity handles the dialogs. The
  Ubuntu job opened and canceled the real dialog in Xvfb, rehearsed backup
  and restore with scripted dialog selections, verified bytes and hardlinks,
  rejected an existing destination, and started the restored queue. The
  launcher reads the restored path next time it starts.
- **Migration and rollback** — No queue migration. Explicit
  `QUEUETIE_DATA` still takes precedence. Both workflows require independent
  destinations and preserve the original and backup. A copy refuses to run
  while the manager or its desktop update supervisor owns the queue.

The [complete validation run](https://github.com/clonegitroot/queuetie/actions/runs/48683566569)
passed on the source that also includes the invite fix. The stable channel
still serves 0.3.2. Physical QTS and Wake-on-LAN acceptance and the full
audience walkthrough remain open. The QNAP responds to an SSH connection,
but the current environment has no trusted host key for that endpoint.

## 2026-12-11 — Team queue walkthrough and invite recovery

A disposable browser session showed the viewer's read-only queue. A second
workstation joined a studio as a producer, saved high priority, switched
to the local queue and returned to the studio with the priority intact.
The rehearsal exposed an invite consumption issue. The updated host
leaves browser-only invites available if a desktop workstation asks to
redeem them. The updated client explains where to open the invite. Older
hosts retain their existing invite behavior. The role and saved-switching
farm regressions passed, including browser redemption of the same invite.

## 2026-12-11 — 0.3.3 prerelease published

[GitHub v0.3.3](https://github.com/clonegitroot/queuetie/releases/tag/v0.3.3)
targets commit `9c6ac72de42dd87a2835a2701f7eadedc116048b`. All five
GitHub validation jobs passed. The signed macOS startup check and real
Blender worker delivery passed on the release source. All eight public
packages matched the uploaded SHA-256 manifest. The stable update feed
still serves v0.3.1. The English and German Heystudio project pages link
to the prerelease alongside the stable downloads. The full-overhaul
acceptance remains open.

## 2026-12-11 — Graphical queue backup and restore on macOS

The launcher exposes backup and restore under **Setup and diagnostics**
when the manager is stopped. Both actions call the stopped-queue copy
service. Restore verifies a new copy before selecting it. The original
queue and backup stay available. External delivery folders are backed up
separately. There is no queue schema migration.

On macOS arm64, an isolated universal bundle built and passed strict
signature verification. Its packaged runtime copied an original queue
and restored it from backup. The database bytes matched before startup.
The signed launcher started and stopped both disposable queues. A
separate launcher fixture with isolated preferences exercised the native
folder dialogs, verified that copy controls were disabled while the
manager was online, and started the restored queue from its new folder.

Windows and Linux graphical backup, release package validation on those
platforms, and full audience and hardware acceptance remain open.

## 2026-12-11 — Product and dashboard overhaul

**Status** First dashboard slice implemented and verified locally. The
audience walkthroughs and cross-platform rollout remain open.

- **Worker visibility** — Fixed a shadowed status variable that prevented
  a versioned worker from rendering. The dashboard logs and surfaces
  rendering errors, retries the same failed snapshot, and keeps refreshing
  jobs after a worker-list rendering error. Queue host and offline paired
  workers appear alongside online workers.
- **Scope and workflow** — Queue shows actionable jobs and ready remote
  capacity. Blocked jobs share the same attention classification in the
  filter and board. Priority is on the job row. Settings groups connected
  queue controls, browser preferences, and updates. Workers exposes wake
  on the offline row, keeps technical fields in details, and offers a
  copyable diagnostic report containing status and counts without credentials
  or host and worker identifiers.
- **Solo onboarding** — One-machine setup goes from choosing a setup type to
  installing the extension and sending a test render. Queue naming and
  shared folders remain available on applicable setup paths. The wizard
  opens the finished test in the queue, and promotion stays in a view
  that also shows the full render after completion.
- **Interface** — Reduced heading scale and reused the theme, button, status
  and focus styles. Editable worker fields and confirmations use native
  HTML dialogs with explicit action labels and error feedback.
- **Verification** — Three Node regressions passed, plus inline JavaScript
  syntax and Python compilation. The Python suite ran 96 cases with one
  opt-in Blender check skipped. That check passed separately with the local
  Blender app, including worker delivery to a mapped project share. The
  macOS in-app browser showed a disposable empty queue and a populated
  manager-only studio. It exercised the attention filter and board, verified a
  priority change persisted, saved a synthetic wake address that exposed
  **Wake up**, copied diagnostics, and canceled a restart confirmation.
  A synthetic Blender run exercised the shortened solo wizard, three test
  frames, review handoff, promotion and three completed full-render frames.
  Representative layouts were checked at 820 and 1024 CSS pixels. Stopping
  the disposable studio showed both the disconnected host and unavailable
  worker status.
- **Migration and rollback** — Dashboard-only runtime changes. Existing
  data schemas, worker identities, permissions and command routes are
  preserved. Restore the earlier dashboard file to roll back the UI.
- **Remaining work** — Rehearse the full [audience scenarios](PRODUCT-UX.md)
  with new users, continue terminal-free setup and restore, and test the
  existing desktop and deployment paths on Windows, Linux, and physical
  QNAP. Exercise physical sleep and wake, real After Effects, and live
  remote switching. The tabular audit distinguishes browser evidence from
  source review.

## 2026-12-11 — Desktop online updater and deferred-delivery picker

A native or portable 0.3 desktop launcher starts a supervised manager
runtime. It uses the same GitHub checksums and runtime-only update package
as Container Station. The update drains the active job and validates a
candidate startup before completing installation. The launcher can
restore the previous runtime and its SQLite backup after a startup
failure. The desktop path uses the selected queue's private update
directory and does not change the studio-rendering policy.

The VPN output-folder setting supports the existing local folder browser.

Older desktop installations need the new launcher before online
installation is available. Native launcher binaries, worker-only
packages and installed creative app integrations use their existing
installer paths. No queue schema migration is required.

## 2026-12-11 — Stable 0.2.19 online update

[Stable v0.2.19](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.19)
targets commit `173f22159fe2310c594879e72aeb2d7b723b30ee`.
GitHub serves it as latest with the verified manager update ZIP. All
release artifacts were downloaded from the draft and checked against the
SHA-256 manifest. The public updater on a stock 0.2.18 AMD64 studio
container in the disposable Linux VM offered and installed 0.2.19 and
preserved the queue name. A separate supervisor rehearsal restored 0.2.18
after a deliberately broken candidate and successfully installed the
exact 0.2.19 ZIP afterward. No SQLite migration is required.

The updater changes the runtime. Changes to Compose, Caddy, the container
supervisor and HTTPS team listener configuration require image replacement.
Physical QTS import and real Wake-on-LAN remain open for the matching image.

## 2026-12-10 — Home-visit worker controls and deferred delivery

**Status** Local preview packaged for hardware acceptance.

- **Worker controls** — Administrators can configure the worker's Ethernet
  MAC and send a LAN Wake-on-LAN packet. Individually paired HTTPS workers
  restart their worker session after the active task. macOS and Windows
  workers can opt into a sleep assertion during rendering. The manager
  restarts its listeners and scheduler after draining the active job.
- **Deferred delivery** — A workstation can stage managed-snapshot frames
  in an operator-selected local folder. The worker verifies packed inputs
  and receives a bounded 30-minute loss-of-contact lease. A live assignment
  retries upload. Local PNGs survive restart or stale assignment rejection
  for manual recovery. The manager retains its existing authority over
  verified frame publication. No queue schema migration is required.
- **Verification** — Pinned TLS regression covered restart after the active
  task, unpacked-job rejection, a broken upload reconnected with intact
  bytes, and replay rejection after manager restart. Wake was intercepted
  by a fixture. The exact AMD64 image was exported and re-imported with
  Docker 24. A Linux VM Compose rehearsal used Blender 5.2.3 and a packed
  scene, then compared three staged 640 × 360 PNGs against the delivered
  share copies. All three decoded. The matching macOS package passed a
  signed startup check. A native macOS power test observed the worker's
  idle-sleep assertion and its release after the render subprocess exited.
  The Python suite passed 94 tests with one opt-in real-Blender test
  skipped, and the stale staged-upload replay check passed separately.
  The Windows launcher and portable suite built, with native Windows
  runtime verification pending.
- **Release boundary** — The archive uses the preview tag
  `queuetie-studio:home-visit` and is a full image replacement. The
  refreshed preview has not been published or installed on the NAS.
  Physical Container Station import, actual Wake-on-LAN, and native
  Windows power and tray behavior still need the home hardware. Keep
  the stopped queue backup and the existing project mounts during an
  upgrade.

## 2026-12-10 — Desktop launcher lifecycle

The macOS launcher stays in the menu bar when its window closes. Its menu
can reopen the launcher, show the dashboard or quit. The Windows launcher
stays in the taskbar notification area and offers the same actions. The
macOS login item and Windows per-user startup entry are opt-in. The browser
opens on demand. The Windows installer removes a startup entry pointing
to the installed copy when uninstalling. Existing queue settings and
folders retain their format and location.

On macOS arm64, the locally signed universal preview passed its isolated
startup check. A separate native fixture verified that closing the window
kept the manager online and that explicitly quitting stopped it. The
**Start at login** toggle was visible and off in the fixture. The WinForms launcher compiled against Mono 6.12. Its Windows native startup
check now covers hiding to the tray, reopening and stopping.

The Windows VM was password-protected. Native Windows tray behavior and
an actual logout/login cycle on both platforms remain open. No login item
was enabled on the host. Wake-on-LAN, scoped restart and keep-awake actions,
and packed-project deferred delivery remain in the
[roadmap](ROADMAP.md#worker-and-desktop-follow-ups).

## 2026-12-10 — Worker and queue dashboard

The dashboard separates manager connectivity from remote workstation status
and queue refresh errors. It summarizes ready, rendering and offline workers.
Strictly paired workers remain visible after a manager restart while they
reconnect. Saved aliases and pools persist. Unnamed workers use a temporary
label until their next contact. The broker's scheduling snapshot still uses
live worker presence. No queue migration is required.

Collapsed jobs retain the frame count and progress bar. Job details groups
Overview and Render settings under one disclosure. Queue connection uses a
compact selector in the header.

Verified in the desktop browser with a disposable paused job and paired
workstation. The worker tests cover a paired worker appearing offline after
restart, returning online on reconnect, disappearing on revocation, and
rendering alongside other workers. The studio participation test covers
preserved frame bytes after restart. Physical LAN and NAS verification remain
open. The earlier QNAP image candidate predates these changes.

See [the roadmap](ROADMAP.md#worker-and-desktop-follow-ups) for the open remote
controls, desktop lifecycle and deferred delivery work.

## 2026-12-10 — QNAP studio installation

**Status** Open pending acceptance on physical QTS. The installation handoff
confirms the corrected classic archive from 0.2.18 imported on a TS-1685.
The new candidate is a different image and still needs that same GUI import
and mixed-machine installation test.

- **Deployment** — Named queue and public trust volumes, scoped project mounts,
  and a public CA download with a SHA-256 fingerprint verified from QTS logs.
  A trust export failure is recoverable while the administrator dashboard
  and manager stay available. The release workflow generates an AMD64 classic
  Docker archive and checksums from Docker 24. The local candidate was saved
  by Docker 24.0.9 and re-imported after removing its tag. The image ID
  matched, both copied artifact checksums passed, and the archive validator
  rejected the earlier OCI-layout export. The candidate archive SHA-256 is
  `69a968bc6e0a8fedd54a417855e3baba980e4996fa631ca973f8f44f0b7372f3`.
- **Participation and delivery** — A fresh headless studio defaults to manager
  only. Administrators can change it in the wizard and in Workers. Disabling
  allows an admitted local frame or batch to finish and blocks further local
  work. The queue retains received frames and supports remote delivery to
  the Blender-defined path under the saved project share mapping.
- **Linux container rehearsal** — Docker 29 with Compose and Linux AMD64
  Blender 5.2.3 ran in a disposable Linux VM on macOS arm64. Verified a
  public-only CA download, HTTPS authentication, retained trust and
  participation across recreation, certificate-pinned HTTPS invitation
  redemption, read/write access, and three decoded 640 × 360 PNGs published
  by a separate workstation runtime. With that worker stopped, the next
  job stayed queued without attempts. A separate 0.2.18 image replacement
  preserved the original CA and queue name and migrated the old paused
  setting. An unwritable trust mount logged a diagnosis while the manager,
  dashboard and CA download remained available.
- **macOS checks** — Verified both rendering participation controls in the
  browser. The macOS arm64 suite ran 94 tests with 93 passing and the
  optional real-Blender test skipped. That test passed in a separate run
  with Blender 5.2.3. The scheduler check preserves the bytes
  and modification time of the local frame as the rest of the job moves
  to a remote worker after restart. The matching universal macOS candidate
  ZIP passed signature verification and a startup check against its own
  disposable queue. That build uses ad-hoc signing.
- **Migration** — No SQLite schema change. Back up the entire stopped queue
  volume and keep any older output mounts for saved jobs. Old HTTP team
  connections need a fresh HTTPS invite after image replacement. The
  queue's independent worker credentials are retained.
- **Remaining** — Import the exact candidate through Container Station, then
  verify the physical NAS with a native workstation and an SMB project
  share before publishing a supported release. Scene-level GPU eligibility
  before dispatch remains open. Blender is retained for destination
  inspection and preview generation even when local rendering is disabled.

## 2026-12-09 — QTS legacy image archive

The TS-1685 rejected the original v0.2.18 export even after decompression and
checksum verification. Its archive included OCI metadata and blob paths.
The replacement was exported with Docker 24 as a classic Docker save archive.
Its image configuration, tag, Linux amd64 architecture, and all 12 layer
digests match the original. A clean Docker 24 import restored the same image
ID. The Compose file and queue data require no
migration. The replacement is intended for Container Station’s **Images →
Import** screen. The installation handoff confirms import on the TS-1685.

## 2026-12-09 — v0.2.18 published

[Stable v0.2.18](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.18)
targets commit `c946bb4346bc3940575905c3a8695b726c55f7e9`. All 92 tests
passed on macOS, the native macOS startup check passed, and Windows and
Linux installer CI passed. The AMD64 QNAP image was built and re-imported.
All 12 staged GitHub assets matched the expected checksums. The public
studio updater installed v0.2.18 from v0.2.17 and migrated an existing
workstation pairing in a disposable Linux container. The bilingual Vibes
entry was backed up, refreshed, and verified in both languages.

## 2026-12-09 — M7 saved queue connections

**Status** M7 remains open. Workstations can name and save multiple
connections and switch through **Queue connection** in the dashboard header.
**Work in a team queue** switches the dashboard and submissions as well as
providing render capacity. **Lend this computer only** keeps the dashboard and
submissions local. Returning to **This computer** keeps the saved connections.

The workstation persists its destination before draining the active remote
task and applies the switch after its worker loop exits. A new team connection
reserves the workstation during invite redemption so a queued local render
cannot start in the middle of the operation. Only the local workstation keeps
its redeemed sessions and worker links. The browser receives names, IDs, and
modes. There is no queue database or wire migration. A legacy active pairing
becomes the first saved connection and keeps its worker identity. Older builds
can still use the current pairing through the original workstation fields.

Verified on a disposable macOS workstation with two managers. A remote task
finished before switching, its published bytes and timestamp survived, the
team queue was reopened without redeeming a new invite, and the profiles and
active selection survived restart. A legacy pairing retained its worker identity.
The browser picker remained usable with an offline team host. All 92 tests
passed on macOS, and the isolated Windows ZIP and Linux archive contained the
updated runtime. Native worker switching on Windows and Linux has yet to be
verified.

## 2026-12-09 — v0.2.17 published

[Stable v0.2.17](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.17)
targets commit `a2782f79f7bc40aa842e779e07b160bcb4083b2b`. All 12 uploaded
assets matched the local checksums. The exact release passed 90 local tests,
Linux and Windows validation, and the macOS universal app startup check.
The exported x86-64 QNAP image was re-imported and started successfully.
A disposable v0.2.16 studio manager installed the public GitHub update and
retained its queue name and secure worker setup. Both public Vibes locales
and their download links were verified after a private webspace backup.
Physical QTS installation and pairing remain to be verified.

## 2026-12-09 — QNAP studio image and in-app manager updates

**Status** Preview built for Linux x86-64. The Container Station application
uses a password-protected HTTPS dashboard, individually paired HTTPS workers,
a persistent queue volume, and a separate NAS folder for output. See the
[QNAP guide](../deploy/qnap/README.md) and
[studio update decision](decisions/005-studio-container-updates.md).

- **Browser** — Verified formatted release notes and the install action with a
  fixture release. The dashboard renders the release body as text.
- **Container rehearsal** — An x86-64 image ran in an isolated Linux VM on
  macOS arm64. Verified unauthenticated dashboards return 401, the read-only CA
  can validate the dashboard connection, and the manager starts with secure
  worker pairing. Blender 5.2.3 rendered generated scenes on the CPU. A fixture
  update finished the active render, held a queued job, restarted, and resumed
  work. The previous frame kept its checksum and modification time. A
  deliberately broken candidate restarted the previous version and preserved
  the queue and published frame.
- **Automated checks** — All 90 tests passed on macOS with disposable queues,
  including release note metadata, digest validation, archive path checks and
  rejection of a different queue schema.
- **Migration and remaining work** — The preview starts with a fresh queue
  volume and requires no schema migration. Keep the volume when replacing or
  moving the image. Direct updates are for compatible studio manager releases.
  Desktop launchers, workers and installed creative-app integrations keep
  their existing update paths. Import and pairing on physical QTS hardware
  and a published stable update asset still need verification.

## 2026-12-09 — Product wording

Updated app copy, documentation, and installer metadata to use lowercase
**queuetie** and introduce it as a render manager for creatives. Blender and
After Effects setup remain documented by integration. Existing API headers
and script filenames retain their spelling for compatibility. No migration.
Python and both JavaScript syntax checks passed.

## 2026-12-09 — Copyable studio setup prompts

The Studio host step now provides a prompt for each host type. Prompts ask for
platform details and current package availability, prefer graphical controls,
keep credentials out of the chat, and end with worker and render verification.
The wizard uses fixed prompt text and sends no data to an AI service. There is
no queue or deployment migration.

Verified all four host-specific previews and the copy success feedback in the
disposable macOS browser session. The browser tool’s separate clipboard
readback was empty, so pasted clipboard contents were not independently
verified. JavaScript syntax validation passed.

## 2026-12-09 — Studio host walkthroughs

The studio onboarding now shows host-specific installation and dashboard steps
for Mac and Windows, Linux including headless homelabs, Windows with WSL 2, and
QNAP running QTS. It keeps advanced networking and the administrator-provided
Container Station image and configuration behind disclosures. Host selection
resumes with the wizard. There is no queue or deployment migration.

Verified all four choices, the WSL networking disclosure, resume after reload,
and continuation to queue naming in the browser with a disposable macOS
manager. JavaScript syntax validation passed. Native Linux, WSL LAN pairing,
and QNAP Container Station deployment still need hardware verification.

## 2026-12-09 — Studio setup without Kubernetes

The wizard and studio guide now lead with a dedicated desktop manager and optional NAS storage. The QNAP help distinguishes that workflow from installing the manager inside Container Station. There is no migration. Docker Compose creation in the Container Station 3 web interface was checked against QNAP’s documentation, and the dashboard script passes the JavaScript syntax check. A ready-to-import image, authenticated Container Station template, and hardware verification remain open.

## 2026-12-09 — M7 setup wizard and queued job ordering

**Status** M7 remains open. On the first visit to an empty local Blender queue, the dashboard offers single-computer, personal farm, and studio setup. The wizard downloads the extension, saves a queue name, opens the existing shared-folder editor and folder picker, prepares secure pairing, and reports connected computers and completed test renders. Full desktop installs can join through the Workers panel. The studio walkthrough connects to a dedicated manager, with deployment and gateway identity handled by the administrator. Existing users can reopen the wizard from Settings. The wizard remembers its position in the browser.

The Queued board column and the list now have drag handles and keyboard controls. A drop can move a queued job before or after a job of the same priority. The manager still validates both states and priorities inside the reorder transaction. Older callers can continue supplying a before target without a placement parameter.

- **Migration and rollback** — Startup adds an optional queue name with an empty default in `render_settings`. The queue schema version, existing settings, pairing identities, render paths and order are retained until the operator changes them. Current schema-4 managers that predate the wizard can ignore the added name. The extension is served from the bundled ZIP or built in memory from the current source for source and studio runs.
- **Verified** — All 87 Python tests passed on macOS arm64 with Python 3.14, including queue name persistence and validation, extension ZIP integrity, before/after ordering and cross-priority rejection. Python, dashboard JavaScript and packaging shell syntax checks and macOS plist lint passed. Built packages in an isolated source copy, checked the Windows ZIP and Linux archive contents, and verified the signed universal macOS bundle with its native startup check against a fresh queue.
- **Browser and Blender** — On a disposable manager, completed the single-computer path, previewed a completed three-frame Blender 5.2.3 test submitted with `submit.py`, opened the shared-folder picker from the personal farm path, and verified the studio invite handoff. Dragged a queued job above another, moved it back down with the keyboard, and verified the saved order after reloading the board. The wizard also resumed at the saved step after reload.
- **Remaining acceptance** — Observe a first-time creative installing the extension and completing a distributed render with physical Windows, macOS and Linux machines. Verify the studio setup behind its deployed gateway and the cross-platform secure pairing restart, installation and upgrade checks in M7.

## 2026-12-09 — Windows Cycles preferences

Windows Auto renders now use Blender's enabled Cycles devices when a GPU scene has usable saved preferences. The prior detected-backend selection is the fallback. The renderer logs the configured device names. Both the single-frame and batch commands keep automatic project script execution disabled. Explicit backend selection uses the existing policy.

The Blender device tests passed. Blender 5.2.3 on macOS arm64 exercised the same preference-loading path with an isolated Metal profile. One single frame and two batch frames produced valid PNGs and logged the configured GPU. The user's Windows timing baseline for frame 606 was 4.41 seconds in the UI and 25.26 seconds through the previous runtime. A post-patch Windows benchmark remains open. There is no queue migration.

## 2026-12-09 — Smart task sizing

The dashboard, Blender extension, and CLI accept Smart task sizing. The manager plans one task per eligible executor at dispatch, with all remaining frames assigned together when there is one executor. Recent frame times weight the split across multiple executors. The manager uses the same worker capability checks and publication fencing as fixed tasks. After restart or worker loss it plans the unfinished frames again.

All 85 tests passed on macOS arm64 with Python 3.14. The loopback tests verified a single ten-frame task, a weighted seven-to-three split across two executors, and a manager restart that preserved a published frame and rejected a stale upload before assigning only the remaining two frames. Windows portable manager and worker archives were built from an isolated copy and their contents verified. A native Windows run remains open.

No schema or worker protocol migration is needed. The manager stores Smart as a new value in the existing task size field. Before downgrading to a manager without Smart, change the queue default and any Smart jobs that can be resumed or requeued to Fixed or Unlimited, or restore a stopped pre-upgrade queue backup.

## 2026-12-09 — Optional missing Blender links

The Blender submit dialog offers **Ignore missing linked assets** for Shared paths jobs. The default still checks for unavailable inputs. The manager stores the selection with the submitted asset paths, so promotion and requeue retain it. Workers advertise support through the existing protocol 2 metadata. Older workers remain eligible for jobs that use the default. Managed and verified shared snapshots still require their declared files.

On macOS arm64 with Blender 5.2.3, the extension submitted a disposable scene with an available image, a missing texture and a missing linked Blender library. The strict job failed without publishing frames. With the override, the local manager delivered three half-resolution previews and a paired worker delivered three full-size PNGs in a batch over loopback. Native Windows and Linux Blender tests for this option remain open.

All 82 local tests passed with Python 3.12.14. Blender’s package validator caught a file permission description beyond its 64-character limit. The extension manifest now uses a shorter description.

There is no database migration. Update the Blender extension and manager together, and update any workers that should run these jobs. Existing jobs keep their previous behavior. Real NAS and native Linux acceptance for M6 remain open.

## 2026-12-08 — Queue storage and 0.2.14 testing release

Queue storage exposes independent limits for accepted jobs and temporary files.
Finished-job cleanup defaults to keeping files until an administrator enables
it. An accepted render ages out after the saved period. Its queue entry, scene
and internal frames are removed together, using the existing interrupted-delete
recovery path. Pending review, retryable work, unresolved frame receipts and
deliveries to separate output folders are preserved.

The Windows launcher can select a queue folder while stopped. macOS retains its
folder picker. The stopped-queue copy also rebases the paths to automatically
generated worker HTTPS files so the copy can reconnect with its existing trust
identity. The queue database schema is unchanged. For rollback, select the
original stopped queue and preserve independent output locations.

The macOS retention regression verified that restart removed the expired
accepted job, retained a review job, and preserved the delivered PNG's bytes
and timestamp. The release includes the render settings dialogs, secure pairing
and Blender asset location from the preceding work, plus an AI-assisted adapter
guide. Physical LAN discovery and graphical host-application checks remain open
as recorded below.

All 82 local tests and all five GitHub validation jobs passed. The browser
saved a 30-day policy in a disposable queue. A stopped queue copy preserved its
retention policy and independent HTTPS files. The universal macOS app passed
its startup and signature checks. The native Windows installer and Linux
installer passed CI. All eight downloaded release packages matched the
published checksums. The English and German Heystudio project and Vibes listing
were verified after a private website backup and cache flush.

[GitHub testing release](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.14)
· [Platform validation](https://github.com/clonegitroot/queuetie/actions/runs/48041186800)
· [Live project](https://davidsattler.de/project/queuetie/)

## 2026-12-08 — Secure worker setup and render settings

The local dashboard sets up worker HTTPS, individual pairing links, and optional use of nearby pairing in one action. Direct links carry the information updated launchers need to verify the host. Nearby pairing uses a separately shared host trust code before issuing a one-time passcode. Existing custom HTTPS and launch settings are supported. See [the decision record](decisions/004-automatic-worker-https.md) for the trust model and rollback procedure.

Blender and After Effects now show render settings before uploading a project. The queue's **Render settings** group allows priority and task-size edits while queued or rendering. Running tasks retain their grants. The manager applies the new size to remaining frames without rewriting published outputs. Blender flags missing local and mapped manager assets and selects their objects with **Find in Scene**. The After Effects script uses the existing dedicated PNG pilot queue and adapter. There is no queue schema migration. Restart after changing network settings and use fresh links with updated workers for automatic HTTPS.

On macOS arm64 with Python 3.12.14, all 81 regression tests passed. The browser saved automatic HTTPS and updated priority and task size on a queued job. Loopback tests rejected the wrong host identity before granting worker access, kept the original identity through restart, restricted asset checks to mapped roots and rejected a stale frame upload while retaining the original bytes and timestamp. Blender 5.2.3 submitted the selected settings and located the object using a missing image. After Effects 26.5 build 89 opened the native dialog and showed its scripting-permission message with access disabled. Uploading the same native AEP through the manager endpoint produced three PNGs using the installed Adobe renderer.

Python, JavaScript, shell, plist and Swift checks passed. The macOS disk image and portable archives passed integrity checks. The universal macOS app completed its isolated startup check and retained its signature after starting and stopping the manager. Its bundled Blender worker rendered three frames through automatically generated HTTPS in a loopback rehearsal. The package prevents worker and asset helper imports from writing bytecode into signed resources.

Physical LAN and native Windows and Linux execution remain open. After Effects dialog-to-manager submission still needs a rehearsal with Adobe's file and network scripting permission enabled. The Blender fixture checked object selection in background mode. Outliner reveal still needs a graphical check. The Windows portable package includes the After Effects script. A native Windows installer was not built on this host.

## 2026-12-08 — Dashboard network settings

The local dashboard exposes LAN discovery, individual worker links, worker HTTPS certificate and key paths, and hostnames for worker and team invitations. The Workers panel links directly to the settings when discovery is off. Changes save with the queue and take effect after restart. Launch settings still override individual controls. The app preserves the trusted HTTPS and individual pairing requirements for discovery. The configuration is a queue sidecar and needs no database migration.

A disposable browser session verified the Workers shortcut, rejected discovery without its prerequisites, and saved valid settings. Automated loopback checks verified discovery and passcode pairing after restart, retained an issued credential when discovery was disabled, and rejected access through the studio gateway. Physical LAN discovery and worker trust configuration across separate machines remain open.

All 78 regression tests passed on macOS arm64. Python compilation and dashboard JavaScript checks passed. The local macOS preview passed disk-image and signature verification and the isolated launcher startup check.

## 2026-12-08 — Dashboard and macOS launcher

The queue now summarizes rendering, waiting, and review counts. Completed test jobs surface **Queue full render** directly. Workers groups adding computers, nearby pairing, and controls for this computer. When discovery is unavailable, the panel explains link pairing and puts administrator setup in a disclosure. Settings groups rendering and files, team access, appearance, and updates. Advanced batch and temporary-file settings remain accessible through disclosures. The macOS launcher offers **Open Workers** beside **Open Dashboard** and groups paths and diagnostics under **Setup and diagnostics**.

The dashboard follows the system appearance. In a disposable browser queue, verified previews, full-render submission, list and board modes, search, preview preferences, pairing-link feedback, and discovery guidance. At a 390 px viewport, the queue and Workers fit without page-level horizontal overflow. All 76 regression tests passed on macOS arm64. JavaScript syntax and Swift type checks passed. The isolated universal macOS preview passed disk-image and signature verification and the native launcher's startup check. No queue migration is required.

## M8 — Studio role scope

The producer role can read the queue and change job priority through a team invitation or the studio gateway. The manager applies the existing priority transition and records the actor in job activity. The producer dashboard exposes **Queue priority** in Job details and leaves submission, state changes, job deletion, worker pairing and farm settings to the existing roles.

On macOS arm64, disposable gateway and team-invite farm checks covered producer access alongside viewer, artist and administrator permissions. After the administrator released the drain, a later job promoted by the producer rendered first. The browser check confirmed a producer could change priority from the dashboard. No queue migration is required. Before reverting to an older manager, replace producer gateway mappings or team invitations with a supported role.

All 75 regression tests passed on macOS arm64. Python compilation and dashboard JavaScript syntax checks passed.

### Workstation availability

Operators can pause and resume a joined workstation from its dashboard. A paused workstation finishes the current assignment and sends authenticated presence requests that never claim work. The manager keeps it visible as **Paused by workstation**. An administrator's drain remains independent and stays in force after the operator resumes. The change needs no queue migration. Older managers keep their previous behavior when a workstation pauses and may show it offline.

On macOS arm64, three targeted farm tests passed. A joined workstation paused with a frame in flight, published it, stayed online, and left the next job queued until resume. Its first frame kept the same bytes and modification time. The administrator's drain also held work until **Allow jobs**. Existing batch drain, reassign, and revoke checks passed. Python and dashboard JavaScript syntax checks passed.

### Studio rehearsal and 0.2.11 testing build

A disposable gateway rehearsal used three distinct identities. The artist submitted two jobs and assigned a worker. The producer raised the later job's priority, and the administrator let the drained worker accept jobs again. The worker finished the urgent job first and delivered six PNGs across both jobs, each matching the reference bytes.

All 75 regression tests passed on macOS arm64 with Python 3.14.6 for this build.

The local 0.2.11 testing build includes the signed universal macOS DMG and ZIP, Windows portable and worker ZIPs, Linux Debian and portable packages, and the standalone Blender extension. All seven package checksums passed. The native macOS app passed the startup check and a 0.2.10 → 0.2.11 → 0.2.10 upgrade and rollback rehearsal. The completed frame retained its bytes and timestamp, pending work rendered, and the queue settings and backup were preserved. The Windows build uses command launchers and awaits native installer validation. This was the initial portable testing bundle.

Published the [0.2.11 GitHub prerelease](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.11) at commit `2f1eb21`. It includes the Windows installer and a portable suite with the native Windows app from the matching CI build. All five [platform jobs](https://github.com/clonegitroot/queuetie/actions/runs/47798861654) passed, including Windows and Debian replacement tests. All eight downloaded release packages matched the SHA-256 manifest. The stable update channel still serves 0.2.8.

M8 is open. Studio capacity and recovery under load, a real multi-user studio rehearsal, and release acceptance remain pending. M7's LAN and native installer acceptance checks also remain open.

### Persistent team dashboard access

The host retains accepted memberships across restarts without a daily
sign-in timer. Only unused invites expire after ten minutes. The team
listener retains its port, and `QUEUETIE_TEAM_HOST` can advertise a stable
hostname for new invitations. Browser cookies renew when the dashboard
opens. The host can disconnect individual dashboard members or everyone
from Settings.

Three targeted farm tests and seven storage tests passed. The original
browser and workstation credentials survived a host restart, individual
revocation survived a second restart, and existing render output remained
intact. A real Blender rehearsal upgraded a disposable queue from published
0.2.11 schema 3 to schema 4 and rolled back from a stopped backup. The
completed PNG kept its exact bytes and modification time. The browser check
confirmed that disconnecting one teammate left the other teammate listed.
Schema 4 requires
a matching manager, and pre-update team sessions require one new invite.
All 76 regression tests passed on macOS arm64. The [0.2.12 GitHub prerelease](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.12) is published at commit `05abca1`. Its GitHub Actions run passed and all eight uploaded packages matched their checksums. The packaged macOS runtime passed the schema 3 to 4 upgrade and rollback rehearsal.

### Studio capacity and recovery baseline

Ran the [synthetic capacity rehearsal](TESTING.md#measure-studio-queue-capacity) on macOS 27.3 arm64 with Python 3.14.6 on local disk. Compared published 0.2.12 to the local change, using 100, 1,000, and 5,000 saved jobs. The manager now loads the full job table only for `/jobs`. File and thumbnail reads look up their own job ID. Endpoint responses and queue schema are unchanged.

| 5,000 saved jobs | 0.2.12 | Local change |
| --- | ---: | ---: |
| Worker status, median | 11.32 ms | 0.37 ms |
| Single-job progress, median | 11.35 ms | 0.44 ms |
| Full job list, median | 228.44 ms | 226.98 ms |
| Four concurrent full job lists | 1,453 ms | 1,481 ms |
| Manager restart to ready | 162 ms | 161 ms |

At each size, the interrupted job produced exactly six PNGs after recovery and retained the first PNG's bytes and modification time. At 5,000 saved jobs, restart through completion took about 4.6 seconds in both runs, including synthetic render time. All 76 regression tests passed on the updated manager. Full job polling remains the main measured cost. Remote worker scaling, asset transfer load, and a real multi-user studio workload remain open. No schema migration is required.

## M6 follow-up — Blender Geometry Nodes essentials links

Shared-path renders now recover stale links to Blender's bundled Geometry Nodes essentials library when the same Blender major and minor version provides that file locally. Available configured paths take precedence. Existing jobs can use the fallback without resubmission or queue migration. The fix is available in the [0.2.10 GitHub prerelease](https://github.com/clonegitroot/queuetie/releases/tag/v0.2.10), tagged at commit `a8c7c6b`. All five [CI jobs](https://github.com/clonegitroot/queuetie/actions/runs/47712015236) passed and all eight downloaded packages matched their SHA-256 checksums. The stable update channel still serves 0.2.8.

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
- **Strict pairing** — The Workers panel explains the ten-minute invitation window when strict pairing is enabled. On macOS arm64, four loopback farm tests passed covering unused invitation expiry, identity binding, manager restart, revocation and re-pairing, role scope, distributed workstation rendering with pause and resume, and drain-before-update. Existing worker identities, invitation format and queue schema are retained. The test changes an expiration record only in its disposable queue.
- **HTTPS pairing** — A disposable macOS arm64 manager rejected untrusted certificates and hostname mismatches. A separate worker process using a trusted test certificate and strict pairing delivered a synthetic Blender PNG, reconnected with the same credential and identity after a manager restart, and delivered a second PNG. Both matched the fixture byte for byte, and restarting preserved the first frame. This exercised the worker runtime over loopback. Native launchers, LAN certificate distribution, and discovery remain open. [HTTPS verification procedure](TESTING.md#verify-https-worker-pairing)
- **Preview upgrade and rollback** — The packaged macOS arm64 manager runtimes for 0.2.9 and 0.2.10 passed a stopped-queue rehearsal with Blender 5.2.3 and a generated cube. The source manager completed one frame, drained, and held a two-frame job. The 0.2.10 manager opened a copy of the stopped backup, retained the 20-frame batch setting, and delivered the pending frames. The 0.2.9 manager also delivered them from a separate rollback copy. The original published frame kept its SHA-256 and modification time, and the backup database remained unchanged. This exercised the packaged runtimes and copy command. Native installer replacement and upgrade through the desktop launcher still need verification. [Restore procedure](TESTING.md#rehearse-a-stopped-queue-restore)
- **LAN discovery and onboarding** — Opt-in discovery advertises an HTTPS endpoint only for a strict-pairing manager. The standalone worker launcher displays suggested endpoints and waits for an administrator's pairing link before connecting. Existing links and worker identities require no migration. A macOS loopback rehearsal discovered the endpoint, verified TLS certificate and hostname checks, and delivered frames before and after a manager restart. A launcher check confirmed discovery did not save or use a suggested endpoint. The packaged launcher was inspected in the macOS, Windows, and Linux suites. The dashboard guide now shows how to verify that the paired worker rendered the first job.
- **Replacement installation** — Replaced a signed macOS app bundle in a temporary folder, verified its signature, and repeated the Blender queue upgrade and rollback using its bundled runtime. Added Windows and Debian CI checks for same-version installer replacement that verify packaged files are restored and disposable queue files are preserved. The Windows check also starts and stops the reinstalled app with Blender. The new Windows and Debian steps await their first CI run.
- **Regression checks after discovery** — All 73 tests passed on macOS arm64 with Python 3.14.6. Python compilation, dashboard JavaScript syntax, and workflow YAML parsing passed.
- **Nearby passcode pairing** — With discovery, strict pairing, and HTTPS enabled, a worker can request pairing from a verified manager hostname. The administrator matches the request label and sets an editable eight-digit code. Pending requests stay in memory and end after three minutes, five incorrect attempts, or successful pairing. Success issues a revocable credential scoped to the saved worker identity using the existing token table. Manual links and existing worker credentials continue to work without migration. A macOS loopback HTTPS rehearsal paired a worker by passcode, rendered two synthetic Blender PNGs before and after restart, and compared the output bytes. Native launcher testing across two physical machines remains open.
- **Packaged passcode workflow** — On macOS arm64, the packaged worker launcher ran inside Blender 5.2.3 and paired with a separate manager over HTTPS. With local manager rendering paused, the worker delivered a 64×64 PNG from a generated scene. Restarting both processes preserved the worker identity and saved pairing, and the worker delivered a second PNG. The first output retained its exact checksum and modification time. The rehearsal drove the launcher prompts with a fixture and directed its discovery probe over loopback. A separate browser check used **Workers → Nearby workers** to edit the suggested passcode and approve a pending request, then confirmed the worker redeemed the code and the request cleared.
- **Regression checks after passcode pairing** — All 74 tests passed on macOS arm64 with Python 3.14.6.
- **Native macOS launcher check** — The signed universal app now supports a startup check with an explicit queue and loopback port. An isolated app build started its own manager through Blender's bundled Python, confirmed it responded, stopped it, and verified the port closed. The build used an upgrade copy from 0.2.9. The rehearsal then verified 0.2.10 render pickup and 0.2.9 rollback with the earlier PNG's bytes and modification time intact and the batch setting preserved. Swift type checking and app signature verification passed.
- **Remaining acceptance** — Verify discovery and manual pairing across two machines on a private LAN, run the Windows and Debian replacement checks, and rehearse native installer upgrades on macOS, Windows, and Linux. Observe an unfamiliar creative installing and completing a distributed render. Follow the [first-render procedure](TESTING.md#verify-the-first-blender-render). M8 release acceptance depends on the M7 workflows and owner authorization for public release.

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

## 2026-12-14 — 0.4.0 development · B, scheduler recovery, open

The manager now retries SQLite dispatch failures after rollback and retries terminal transactions with capped backoff while retaining active ownership. Health reports HTTP 503 during detected storage failures or if the scheduler exits. No queue migration. Supervisors should allow transient readiness failures to recover before restart.

macOS arm64, Python 3.12, disposable queues. Both tests in tests/test_dispatch_recovery.py and the overlapping-job regression passed. The trigger test preserved frame bytes, timestamp and a single attempt. The audit's 6.5-second local publication probe completed the first job and observed the second Rendering with dispatch alive. Compilation passed.

Still open: shorten publication transactions, verify sustained 25/90-second stalls with concurrent lease renewal, validate supervisor behavior and run the complete release suite. A remains open for storage and platform qualification. No release.

## 2026-12-14 — 0.4.0 development · B, staged delivery

Moved journal creation, private copy and file sync out of the SQLite writer. Final installation rechecks the grant, job, shutdown, mapped root and identity. Desktop and QNAP candidate startup checks now require health in addition to the version. Existing journals and wire contracts are unchanged. See decision 002 amendment. Isolated macOS tests passed pause during staging, 6 and 25 second parallel renewal trials and four update tests. Actual QNAP, network filesystem stalls at install and physical power loss remain unqualified. Keep the milestone open.

The separate 90-second stage hold also passed. The second worker renewed and delivered before the gate reopened. Both generated images matched exactly.

## 2026-12-14 — 0.4.0 development · C, restore and review, open

Stopped copies rebase references matching the original queue, job and frame name. External paths stay unchanged. Acceptance verifies that each expected file is available. Scanline EXR now checks exact raw sizes and bounded ZIP/ZIPS decompression with a 2 GiB decoded frame ceiling for those paths. No schema change. Recopy from the original stopped queue to repair earlier copies with stale references.

On isolated macOS queues, four review/copy/retention tests and six adapter tests passed. Blender 5.2.3 produced six stepped EXRs, restored thumbnails worked with the original absent, and the previously accepted damaged ZIP block failed. Remaining work includes stored digests, geometry checks, other EXR codecs, unresolved publication journals and offline storage UX. Missing files still require operator recovery.

The B staging snapshot passed all 106 Python tests in 301.29 seconds including real Blender. Later C and D changes are covered separately.

## 2026-12-14 — 0.4.0 development · D, lane eligibility and loss, open

Smart offers retain both the pool constraint and the selected identity until claim. Each new local task checks workstation availability. Retryable worker loss lets healthy lanes finish before retrying missing work. The scheduler still stops peers on reported renderer failure. No schema or network payload migration. The macOS disposable tests for pool drift and healthy heartbeat through peer expiry passed, including exact final files. Local pause stopped after one of six frames and ten jobs on four identities completed without double claims. Local re-enable during a remote grant, per-host asset/device checks and independent immediate retry remain open.

## 2026-12-14 — 0.4.0 development · E, spare slots and Fixed balance, open

The manager checks every remaining lane against distinct worker owners. When all groups are in flight an idle slot can start another eligible job even with multiple earlier tasks active. Pending groups, resize and uncertain ownership still block overlap. New single-wave Fixed jobs distribute uneven tails without extra scene starts. Existing multi-wave boundaries are retained. Five isolated macOS tests passed including 43 frames split 14/14/15, no duplicate claims, cancellation and same-directory exclusion. No migration. Adaptive Smart tails, warm-scene forecasting, fairness and physical concurrency qualification remain open.

## 2026-12-14 — 0.4.0 development · F, active plan and order, open

The manager now includes its row sequence alongside explicit queue positions. The dashboard uses that ordering, reports active versus requested sizing across replans and shows blocked finalization. Older managers retain the dense ordering fallback. No persistent migration. Three Node worker tests and inline script syntax passed. Browser walkthrough, focus preservation, reason projection and activity outcomes remain open.

The targeted combined run passed 17 tests. The audit reorder fixture produced C, B, A in the dashboard and C dispatched first. Smart restart, fallback, studio participation, live size edits and queue order passed. The team workstation now forwards linked asset checks to its selected manager.

## 2026-12-14 — 0.4.0 development · G, command length, open

Blender destination inspection now reads an attempt-local JSON frame list. AE uses JSON for more than 1,000 frames for destination inspection and batch execution. No new dependencies, schema or wire changes. Old workers must update for the AE command fix. The adapter run passed 15 tests including real Blender worker delivery, simulated AE and 10,000 high-numbered frames. Native Windows and native AE execution, paging, launch throttling and storage budgets remain open.

### Integrated checkpoint

The combined workspace runtime and tests matched the isolated copy. All 113 Python tests passed in 330.268 seconds on macOS arm64 with Python 3.12 and installed Blender, including the disconnected team asset-check regression. All three Node tests passed. No live queues, publishing or deployment. This is a development checkpoint. The open acceptance items above and studio release qualification still apply.

## 2026-12-14 — 0.4.0 development · E, adaptive Smart scheduling, open

Long Smart jobs with at least 32 missing frames per participating machine start with a weighted quarter capped at 32 frames per machine on average. A locked cursor distributes only ungranted work. Subsequent tasks target 120 seconds using elapsed task time, with growth and tail bounds. If estimated non-render time reaches both ten seconds and the reported render duration, favor larger shares. These are provisional tuning choices. Solo, short and packed-only participant jobs keep the previous planner. Eligible resumed local rendering can trigger a checkpoint replan. The dashboard identifies stepped task frames and explains waiting work. No schema, protocol or saved settings migration. Drain before downgrade.

macOS arm64 disposable queues, Python 3.12. Twelve targeted tests passed including real Blender mapped delivery, peer loss, restart, size changes, pool changes and drain. After cost tuning, five focused tests passed including exact 80-frame contents and local re-entry. Three Node tests and inline JS syntax passed. A 1,000-frame cold model at 1/2/4/8/16 seconds per frame without startup predicted 536 seconds versus 3,200 for static equal shares. With two equal one-second workers and 40 seconds per launch the model predicted 580 versus 540. These are simulations. Real heterogeneous farms, expensive loads, latency budgets, stable identity history and full-suite requalification remain open. No live lease splitting or release.

### 2026-12-14 — F, operator visibility (open)

Queue rows show assignments and scheduling wait reasons. Workers show the claimed job. Per-job task size drafts survive row rebuilds and overview counts refresh while editing. Migration is automatic with an additive running_manager_attempts index on schema 4 and optional response fields. No output or queue conversion is required.

On macOS, 15 targeted Python checks and five dashboard Node checks passed. A disposable browser session showed Studio Mac assigned, a second job waiting for capacity and one rendering worker. The API test also observed the specific busy reason after dispatch evaluation. No live queue or release activity.

Remaining work includes refreshing other rows while a control has focus, activity history and broader browser checks. Full regression and physical multi-machine tests were not repeated for this increment.

### 2026-12-14 — Windows frame marker access (open)

A reported 0.3.5 failure on frame_0865.json matches the unguarded progress read in the archived Windows runtime. The shared reader now retries PermissionError six times over 1.575 seconds before surfacing the original error. Missing markers and invalid metadata retain their prior handling. No migration or protocol change. Update the rendering host to pick up the fix.

Eight renderer contract tests passed on macOS with Python 3.12, including injected transient and persistent denial. Confirm on Windows during a long batch. The specific cause of the lock remains unverified.

## 2026-12-14 — 0.4 desktop LAN lending

Workers can discover opt-in hosts, compare a certificate-bound challenge and redeem the host passcode through the existing workstation switching service. Windows uses native certificate generation. See decision 004 for compatibility and migration. Isolated macOS TLS discovery, wrong-code rejection, completion and replay checks passed. Physical LAN and Windows verification remain separate gates.

### 0.4.0 stable release verification — 2026-12-14

Published [v0.4.0](https://github.com/clonegitroot/queuetie/releases/tag/v0.4.0) from d4fc707. All nine public packages matched the local SHA-256 manifest. Blender Python with 0.3.5 detected the stable release, three platform downloads and the runtime update. The existing supervisor needs a full install to receive readiness-check changes.

macOS Python 3.12 passed 120 tests including real Blender. Five Node tests passed. All five GitHub jobs passed after an unchanged macOS rerun. The producer priority test initially timed out at the final completion check and passed three more local repetitions. Keep the timing issue open for observation. Windows CI exercised native certificate creation and the installer. Disposable desktop and studio upgrade rehearsals covered rollback and the packaged runtime. The browser reached online lending with a simulated discovery result and two local processes. Separate loopback discovery and passcode tests passed. Physical LANs, long Windows lock contention and QTS hardware remain unverified. No new container image was shipped.

### 2026-12-14 — Pending delivery and inspection compatibility fixes

Windows unsupported-link fallback and narrowed Blender compositor checks are local, unreleased changes. Decision 007 documents recovery and compatibility. No database migration. On macOS, 11 isolated tests passed including simulated WinError, collision protection, five crash points, retained-frame retry and real mapped Blender delivery. Blender 5.2.3 also passed unused, nested and muted File Output checks. Native Windows share behavior and the reported project's log remain unverified.

### 2026-12-14 — Pending per-job Blender compatibility option

The supplied 0.4 log confirms an explicit compositor rejection. Added administrator-confirmed retry for legacy and current node errors. Schema 4 adds jobs.allow_file_outputs automatically, default off. On macOS, 12 isolated Python checks passed including simulated File Output refusal, successful opt-in retry, isolation from a second submission and legacy upgrade. Five dashboard tests passed. Real multi-pass delivery on Windows remains unverified. No release or live queue changes.

### Queue job card hierarchy

Job cards separate title, progress, state, and actions. Tasks, Output, and Render settings have separate disclosures. Copy folder path stays with the selectable path. Secondary actions retain their confirmations. No migration or manager API change.

Six Node tests passed on macOS, including read-only job cards, primary action placement, path grouping, and task-size drafts. The in-app browser showed all five job states with fictional data. At 320, 900 and 1440 CSS pixels in light and dark appearances, the long title and Windows path fit the card. Keyboard dismissal restored visible focus to Job actions. The fixtures did not exercise live renders or real file delivery.

### Smart full-frame allocations

Smart now allocates all remaining frames in one weighted split. It can replan after a frame is published when a compatible worker joins and the estimated time saved exceeds scene reload cost. A performance replan uses recent frame timings, requires at least three new samples from a lane and needs a gain above both reload cost and 10% of the projected remaining time. Performance replans have a two-minute cooldown. Worker loss keeps short healthy tails running and can trigger earlier redistribution on larger jobs. Packed-only deferred delivery keeps its durable allocation. No schema or worker protocol migration.

On macOS, 16 distinct targeted Python checks passed, covering the 1,000-frame late join, stale upload rejection, weighted performance replan, single-frame tail, worker loss, restart, live size changes, deferred uploads and real Blender delivery to a mapped path. Six dashboard tests passed. Physical farm performance and scene reload estimates remain unverified. Local changes only.

### 0.4.3 publication

Stable v0.4.3 targets af8f599. All nine public packages matched the release manifest. 0.4.2 detected the stable update. The disposable desktop upgrade and rollback kept the published frame bytes and timestamp. The full local macOS suite passed 126 Python and six dashboard tests. Ubuntu farm, Linux installer, Windows launcher, and Windows installer CI passed. macOS CI timed out in the existing producer priority test. That case passed three local repetitions and a CI rerun was queued at publication. The bilingual Vibes listing and GitHub README were updated. No physical farm or new QNAP image was validated for this release.

### Smart handoff to a finished worker

The manager now considers a finished worker for an active Smart job before admitting a queued job of equal or lower priority. It reserves a compatible helper until a frame is published and rechecks the timing benefit and availability at the handoff. The predicted finish accounts for render speed and scene reload time. The existing replan retires the old assignment before issuing a new split. Single frames and uneconomical short tails stay with their owner. Deferred delivery keeps its durable allocation. No schema or worker protocol changes.

On macOS, 19 targeted tests passed including the roughly 200-frame case after a recent speed replan, priority, helper timeout, stale upload rejection, published bytes, real Blender delivery and deferred reconnect. The seven focused handoff and sizing checks also passed after the final reservation changes, along with six dashboard tests. Physical farm timing remains unverified. Local changes only.

### 0.4.4 publication

Stable v0.4.4 targets 5d6db80. All nine public packages matched the release manifest. 0.4.3 detected the stable update, and the disposable runtime upgrade and rollback preserved the rendered frame. The full local macOS suite passed 130 Python and six dashboard tests. Ubuntu farm, Linux installer, Windows launcher, and Windows installer CI passed. macOS CI repeated the existing producer priority timeout and was queued for rerun at publication. The GitHub README and both Vibes locales were updated. No physical farm or new QNAP image was validated for this release.

## 2026-12-15 — Sortable dashboard Board and List

Board and List remember independent sorts. Display sorting leaves dispatch
ordering and same-priority manual moves with the manager. Desktop Board columns
scroll independently and load 20 cards at a time. At widths up to 750 CSS
pixels, the status selector displays one column with normal page scrolling and
a Show more control. Done cards open on demand and remember explicit choices.

There is no schema migration. The additive `/jobs.finished_at` projection uses
the existing acceptance timestamp or a successful manual finish event stored
in the existing activity table. Older manually finished jobs with no timestamp
sort last in both date directions. Manual finishes remain outside the
acceptance-based retention policy.

Verified on macOS 27.3 arm64 with Python 3.12 and the in-app browser. The
disposable 61-job queue exercised the desktop height cap and keyboard-driven
scroll loading, 320-pixel portrait and 667-pixel landscape layouts, separate
sort preferences, zero-result counts, mobile pagination, and opening Done job
actions and a frame preview. All seven dashboard tests and three focused farm
tests passed, including repeated-stop rejection, date persistence across
restart, legacy unknown dates, accepted-job retention, and queue reordering.
The light and dark status color pairs calculated to at least 5.73:1 contrast.
Dashboard JavaScript syntax and Python compilation passed.

Physical phone touch and screen-reader testing, visual dark-mode verification,
and scroll preservation across a changing live render remain open. Local source
change only.

### 0.4.5 stable publication

Published [v0.4.5](https://github.com/clonegitroot/queuetie/releases/tag/v0.4.5)
from `3db213838a586339e47c98ea622c68bf85bdc8a5`. All nine public packages
matched the release manifest. The 0.4.4 updater detected the stable release,
all three platform downloads, and the digest-qualified studio runtime. The
disposable desktop supervisor rejected a broken candidate, installed the exact
0.4.5 runtime, and preserved the published frame bytes and timestamp.

All five [GitHub validation jobs](https://github.com/clonegitroot/queuetie/actions/runs/49488377582)
passed. The local macOS arm64 farm suite passed 57 tests, with the skipped
Blender case passing in a separate real Blender run. The seven dashboard tests,
macOS disk image and bundle verification, and cross-platform archive content
checks passed. The GitHub README and both live Vibes locales were updated. The
project stayed published in Vibes and its Work visibility was preserved.
The remaining local Python regression suites passed 73 tests.

## 2026-12-15 — Dashboard viewport and release workflow, open

The dashboard uses a viewport-height shell with its own List, Workers,
Settings and Board scrolling regions. Narrow Board layouts retain all five
columns and offer a status selector that jumps horizontally. Finishing and
attention filters keep column headings visible. Appearance is a browser-local
System, Light or Dark preference. There is no queue or worker protocol migration.

The stable release helper uses the exact candidate's validation run and
Windows artifacts. It builds from a Git archive, preserves completed packages
with checksums, and downloads all draft assets for verification before
publishing. Tag pushes no longer start a second validation run.

Keep this milestone open until the packaged updater, both live Vibes locales,
and release asset read-back have been verified.

Local verification used Chromium on macOS with a fictional mixed queue, classic
scrollbars and desktop and short/narrow viewports. Switching filters kept the
toolbar and footer in place, including keyboard activation. The local Python
suite ran 131 tests with one Blender test skipped there and passed separately
with real Blender. All seven dashboard tests passed.

### 0.4.6 stable publication

Published [v0.4.6](https://github.com/clonegitroot/queuetie/releases/tag/v0.4.6)
from `18467c551311179cfa10be6f38973ad180aada44`. All five
[validation jobs](https://github.com/clonegitroot/queuetie/actions/runs/49506138846)
passed. The nine packages matched downloaded checksums. The macOS image and
bundle signature verified and Windows used the installer tested on that exact
CI revision. The running 0.4.5 desktop supervisor rejected a broken candidate,
then installed the packaged 0.4.6 runtime in a disposable queue and preserved
the existing frame bytes and timestamp. The 0.4.5 updater detected the stable
release, its three platform downloads and the digest-qualified runtime.

The live English and German Vibes refresh remains open. IONOS rejected the
available SSH authentication and the authorized control socket was absent.
No website changes were made.

## 2026-12-15 — Approved dashboard styling and motion, review open

The production dashboard now uses the approved draft’s status tiles, Board
order, typography, compact toolbar and scoped settings cards. The manager
still owns queue data, permissions, dispatch and job actions. No queue schema
migration is required. List/Board switches transition the results independently
of the toolbar. Removed cards fade and collapse, arrivals enter in sequence,
and keyboard tooltips and disclosure motion respect the browser’s accessibility
settings.

Built and locally signed a macOS candidate. Compared its packaged dashboard
against the approved draft using the same eight fictional jobs. Exercised
populated and filtered Boards in light/desktop and dark/narrow Chromium views
on macOS, checked fixed header/toolbar/footer geometry during filtering,
and opened Workers, Settings, and setup. All seven dashboard tests passed.
A short interaction recording accompanies the review. Publication remains
pending visual approval. Windows, Linux and Safari visual checks remain open.

### Review follow-up — live control style audit

Removed the redundant More filters menu and normalized legacy browser filter
preferences to All jobs. Matched the draft’s content-width badges, compact
Online indicator, queue selector and quiet footer actions. Shared modal, form,
menu, disclosure, disabled and danger treatments cover the production-only
controls. Manager APIs and queue data require no migration.

Re-signed the macOS candidate. Exercised Board and List with fictional jobs,
worker edit and diagnostics, gallery and frame preview, abort confirmation
(cancelled), pairing controls, storage and folder selection, team/network and
deferred-delivery disclosures, updates, and setup. Checked viewer, empty,
offline, and error fixtures. A narrow Chromium run reserved a 14 CSS-pixel
scrollbar gutter and kept header, toolbar and footer geometry fixed while
filtering. Dashboard tests passed. The review comparison, recording and
element inventory are local review artifacts. Publication remains pending
visual approval.

### Review follow-up — task-card hierarchy

Persistent missing-asset text now uses the draft’s muted card description.
See what’s missing opens recovery guidance, and retry remains in the job menu.
Queued cards group the labeled Priority selector and View job action after
the status and waiting reason. Pause remains available in Job actions.
Verified both details actions and priority success across reload, plus
priority rollback on a rejected request, using the signed macOS review
candidate and disposable fictional data. Dashboard tests passed. No changes
to queue data, permissions, or the manager API.

### Review follow-up — job dialog and priority popover

View job, See what’s missing, and View frames now open the same compact job
dialog. Recovery instructions or the rendered-frame gallery are shown from
the relevant entry point. Tasks, output, logs, settings, and secondary
actions remain available as disclosures. Priority buttons open an anchored
High/Normal/Low chooser wired to the existing manager action. The chooser
keeps the previous selection and displays an inline error when a save fails.
There is no queue or API migration.

Verified the re-signed macOS dashboard against the approved draft with a
disposable fictional queue. Exercised Board and List, desktop and narrow
viewports, keyboard selection and Escape focus return, outside dismissal,
successful and rejected priority updates, viewer permissions, and a frame
preview nested inside the job dialog. Card geometry remained fixed and the
inspector stayed open across background refreshes. The seven dashboard tests
passed. The updated recording and live review remain local pending approval.

Text buttons now align to the start consistently, including wrapped card and
dialog actions, setup and folder rows, and priority choices. Icon-only fold
and reorder controls remain centered. Verified the narrow Board, priority
popover, and job dialog in the re-signed Chromium review candidate. All seven
dashboard tests passed. Publication is still pending visual approval.

### Review follow-up — consistent dashboard motion

Task folds update only the affected card. Collapse fades the outgoing
content while the card shrinks, and expansion reveals the incoming content
as the card grows. Focus returns to the fold button, and the toolbar and
columns stay mounted. Shared dashboard duration, easing, offset and stagger
values now drive page and view entrances, dialogs, popovers, tooltips,
disclosures and card filtering. Panels and controls share their corner and
padding values. The existing Reduce Motion preference disables animated
folds and shared entrances.

Verified card-height changes and uninterrupted keyboard focus in the
re-signed macOS review candidate. Rapid keyboard toggles settled in the
narrow Board. The local recording covers fold, expand, job dialog, Tasks
disclosure and priority popover. All seven dashboard tests passed. The
candidate remains local pending approval.

### 0.4.7 stable publication

Published [v0.4.7](https://github.com/clonegitroot/queuetie/releases/tag/v0.4.7)
from `fc74068cf440abbdb55afc8345a7f8362655e21b`. The [GitHub validation run](https://github.com/clonegitroot/queuetie/actions/runs/49518463094)
passed Linux and Windows jobs. The hosted macOS job was canceled before a
runner started. On local macOS the exact candidate ran 131 Python tests
with one real-Blender test skipped and passed all seven dashboard tests.
All nine published packages matched their downloaded checksums. The 0.4.6
supervisor rolled back a broken candidate, installed 0.4.7, and preserved the
disposable queue's frame bytes and timestamp. The 0.4.6 updater detected
the stable release and digest-qualified runtime.

The English and German Vibes project pages were updated after a verified
private webspace backup. Both public pages show the 0.4.7 workflow copy and
guide links. Both Vibes listings include queuetie, and Work visibility, icon
and thumbnail metadata were preserved.


## 2026-12-15 — 0.4.9 stable publication

Published v0.4.9 from 641fef861cabd0232770b5d06123128acd22e8b4. All nine remote packages matched their downloaded SHA-256 manifest. Windows CI passed installer, launcher and updater metadata replacement checks. Linux farm and installer passed. Hosted macOS remained queued. Local macOS passed 58 farm tests with one opt-in Blender test skipped, asset checks, dashboard tests, metadata writes and rollback. The 0.4.8 supervisor installed the exact candidate and preserved rendered frame bytes through upgrade and rollback; its updater detected the live 0.4.9 runtime. Public README downloads updated. Windows installations affected by the status write bug need Windows Setup once.

Vibes refresh remains blocked because the previously authorized SSH control session is closed and localhost SSH connection was refused. Packaged Windows interactive upgrade/rollback and browser visual acceptance remain open.

The 0.4.9 Vibes refresh is complete after reopening SSH. Verified the site identity, private database and theme backups, English and German public release copy and v0.4.9 guide links, and membership in both Vibes listings. Work visibility, icon and image metadata were preserved.

## 2026-12-16 — Tabbed job inspector candidate

Job details now groups Tasks, Output and Job actions into accessible tabs, with a persistent status, progress, timing and Pause/Resume summary. Tab arrow keys and Home/End work, and outside pointer dismissal requires a press and release on the backdrop. Summary refresh preserves panel nodes and form edits. Task polling follows Tasks visibility. Output opens its gallery directly, and render settings remains secondary.

Seven existing dashboard checks and inline JavaScript syntax passed. A running synthetic queue candidate is available for review. Full browser, touch, theme and live-state interaction acceptance remain open. No publication.

## 2026-12-16 — Inspector polish and platform output paths

The inspector uses a compact close icon, restrained Pause/Resume controls, aligned timing groups, consistent tab focus and button sizes, and grouped destructive actions. Duplicate summary actions are removed from Job actions. Queued jobs without a recorded start show Not started.

The jobs response adds output_paths for macos, windows and linux using existing manager-owned path mapping logic. The dashboard selects the browser platform, displays the exact clipboard path, and offers a platform selector if detection is inconclusive. Unmapped paths retain an explicit Copy original path fallback. Existing role access applies.

Seven dashboard tests, seven path tests, Python compilation and inline JavaScript syntax passed. Browser screenshots, interaction recording, physical clipboard checks and full theme/viewport acceptance remain open. No publication.

## 2026-12-16 — Notification center candidate, open

Added shared bounded event history with per-member read, clear and dismiss state, authenticated inbox endpoints and team forwarding. Manager transitions record confirmed priority, pause/resume, completion, acceptance, failure and queue movement. Worker presence snapshots record offline/online changes without duplicating initial discovery. Additive tables initialize on queue open. The local dashboard uses its existing local operator identity.

The browser provides a bell panel, unread indicator, clickable notifications, timed toasts, individual dismissal and clear/read controls. System alerts are opt-in with event preferences, browser permission handling, test notification, service-worker display and desktop fallback. Web Locks coordinate system alert delivery when available. Runtime packages include the new modules.

Passed two notification tests, seven storage tests, seven dashboard tests, metadata and desktop rollback checks, Python compilation and JavaScript syntax. A live disposable candidate recorded a confirmed pause event through the API. Review candidate http://127.0.0.1:64180.

Open acceptance includes screenshots/recording, desktop/mobile visual review, real browser permissions and clipboard/focus behavior, screen readers and physical touch. Worker events currently follow manager presence snapshots on the workers endpoint. Multiple-tab deduplication without Web Locks, queue-scoped browser delivery markers, per-event read granularity, richer error events and durable member identity beyond the existing authenticated actor require further verification/refinement. No publication.

## 2026-12-16 — Notification refinement candidate

The header uses compact cog and overflow controls. The overflow opens as an overlay without shifting panel contents. Panel/toasts follow actual header height. Rows retain DOM nodes during polling and use aligned text, icon and dismiss targets. Individual read state and immutable member IDs replace name-based inbox identity. A persistent queue ID scopes browser preferences, coordination and delivery markers. Manager scheduling observes worker presence independently of UI polling. Update failures now enter history.

System notification delivery records completion after display and uses queue-scoped Web Locks or IndexedDB claims. Toast hover/focus pauses are independent and dismissal is idempotent. Runtime archives include the icon.

Passed three history tests, seven storage tests, seven dashboard tests and two authenticated disposable farm tests. Browser review confirmed the compact cog and overflow layout on a narrow dark preview; screenshot emitted in chat. Remaining acceptance includes light/desktop comparison, interaction recording, real permission/system delivery tests, full accessibility matrix, worker-specific navigation, repeated error deduplication and additional concurrent/failure paths. Review candidate http://127.0.0.1:51259. No publication.

## 2026-12-16 — Design system candidate

Added docs/DESIGN_SYSTEM.md and linked it from contributor and product UX instructions. Shared design-system.css defines rem-based functional typography, spacing, control dimensions, focus and component alignment. The local /design-system page demonstrates fictional controls, cards, badges, dialog/tabs, notification meanings and empty/error/disabled states.

Cards now have a dedicated badge/tools header and full-width job name below. Notification empty states use dedicated padding. Notification category and severity are additive fields, backfilled without changing IDs or inbox state. Existing system-alert preference groups remain intact. Shared CSS is included in runtime packages.

Passed four notification tests including legacy backfill and all category/severity values, seven dashboard tests, metadata and desktop rollback checks, and JavaScript syntax. Narrow dark browser review confirmed Board title space and notification empty-state alignment, with screenshots emitted in chat. Remaining acceptance includes desktop/light route audit, 200 percent zoom, physical touch, matched screenshots and interaction recording. Candidate http://127.0.0.1:55894 and reference /design-system. Publication pending review.

## 2026-12-16 — Card icon controls and contained toolbar

Centered the badge within the card header and standardized header/action icon targets. Card priority and job details now use flag/document icons with accessible names and hover/focus tooltips. Priority popup choices retain text. The toolbar uses an explicit contained responsive grid with reserved Stage space, fixed field rows and narrow-width stacking.

Updated design-system guidance and component reference. Seven dashboard tests and inline JavaScript syntax passed. Narrow dark Board browser review confirmed aligned header controls and the contained toolbar; screenshot emitted in chat. Remaining acceptance includes all requested viewport/theme/zoom combinations and the interaction recording. Review candidate http://127.0.0.1:60375. Publication pending review.

## 2026-12-16 — Compact toolbar and responsive header

All jobs is content-width, Search fills its row, and Sort shares the next mobile row with a segmented List/Board switch. Stage has no placeholder in List and appears on a full-width third row in narrow Board. Field widths are constrained within grid cells. Header Online and bell share one group, with full-width queue selection and navigation below at narrow widths. Updated design-system guidance; the reference page consumes the revised shared CSS.

Seven dashboard tests and JavaScript syntax passed. Narrow dark browser screenshot confirms the compact toolbar and integrated bell. Full requested viewport/theme/zoom matrix and matched desktop/mobile screenshots remain open. Candidate http://127.0.0.1:62787. Publication pending review.

## 2026-12-16 — Chevron insets

Shared 12 px chevron inset applied to Sort, Stage and queue selects using CSS indicators with native interaction and forced-colors fallback. Card headers constrain tools in an automatic grid column and allow badges to wrap, preserving centered 44 px targets. Updated design-system reference. Seven dashboard tests passed and the narrow dark candidate was reviewed in-browser. Remaining acceptance includes the requested full width/theme/zoom matrix and forced-colors platform checks. No publication.

## 2026-12-16 — Compact badges and mobile Queue sheet

Card badges use Ready and Attention abbreviations at 11/14 px without wrapping; full labels remain in tooltips, accessible names and inspector status. Mobile uses a compact status/count selector, view switch, Queue controls trigger and Board stage picker. Existing overview, search and sort nodes move into a native modal bottom sheet with focus trapping, Escape, close and backdrop handling. Sheet edits retain state and active search/sort is indicated on its trigger. Short windows also use compact mode.

Seven dashboard tests and JavaScript syntax passed. Narrow dark browser review showed a complete expanded representative card in Board and the open controls sheet; screenshots emitted. Corrected repeated select-arrow backgrounds found during review. Remaining acceptance includes the requested full width/theme/zoom matrix and height-trigger refinement to the measured 240 px threshold. Candidate http://127.0.0.1:51798. No publication.

## 2026-12-16 — Mobile density scale

Shared tokens now use 20/26 px page titles, 18/24 dialog titles, 15/20 section headings, 14/19 job names and 13/18 body text on mobile. Card padding and section gaps shrink consistently while controls retain 44 px targets and text entry stays 16 px. Applied compact spacing to header, setup, inspector, notification rows and Queue sheet. Design-system reference documents the mobile scale and examples inherit it.

Seven dashboard tests passed. Narrow dark Board browser review showed two representative expanded cards within the remaining viewport, with no visible clipping in the inspected state. Remaining acceptance includes all requested routes, light theme, 320/390/768 widths and 200 percent zoom. Candidate http://127.0.0.1:51798. Publication pending review.

## 2026-12-16 — Single mobile filter entry

Removed mobile status and Stage dropdowns. The compact row retains List/Board and the Queue controls icon. Filtering, Search, Sort and All jobs reset remain inside its sheet. Active filter/search/sort state marks the icon, whose label and tooltip include the selected status.

Seven dashboard tests and JavaScript syntax passed. Browser review confirmed the dropdowns are absent, all five Board columns remain, the sheet exposes All jobs, and closing returns focus to Queue controls. Screenshot emitted in chat. Full mobile filter/zero-match matrix remains open. No publication.

## 2026-12-16 — Mobile title row and queue-switch icon

Aligned Queue title and compact controls in one row. Added mobile queue-switch icon beside Online with a labelled anchored menu, checked selection, keyboard navigation, Escape focus return and outside dismissal. Existing switching handler and state are reused. Desktop dropdown remains.

Seven dashboard tests and JavaScript syntax passed. Narrow dark browser screenshot confirms reclaimed header space and title alignment. Verified queue menu opens with full current name and Escape returns focus. Multiple-queue failure paths and full theme/viewport coverage remain open. Candidate http://127.0.0.1:51798. No publication.


## 2026-12-16 — 0.4.10 stable publication

Published https://github.com/clonegitroot/queuetie/releases/tag/v0.4.10 from 9051f342699cb5ac21aeb253c1f87cc4d6f55e24. All nine remote packages matched downloaded SHA-256 checksums. Original UI candidate 615b31a passed every hosted job. The final packaging compatibility correction passed Windows launcher/installer and Linux installer checks; its repeated farm jobs were still running at publication. Local regression passed 136 tests with one optional real-Blender test skipped.

The original 0.4.9 updater rejected new standalone runtime assets. The runtime package now embeds UI resources and carries notification logic within the already-supported render_modules namespace. The exact final archive passed the 0.4.9 supervisor upgrade and forced rollback rehearsal with rendered frame bytes/timestamp preserved. Live 0.4.9 updater detected stable 0.4.10 with its digest-qualified runtime.

Public README links and both Vibes locales updated after verified private database/theme backup. Both public pages and Vibes listings verified. Work visibility and existing media metadata preserved. Full visual matrix, interaction recording and native system-alert platform acceptance remain verification limits.


## 2026-12-16 — 0.4.11 notification fixes published

Published v0.4.11 from cfde8d3d92c7d10a458f18ca7c1754a733d35f22. Joined-workstation notification writes now forward before local handling, preserving personal state on the selected manager. Disabled event categories suppress queued/visible in-app toasts and system alerts while history remains available. Unsupported host endpoints show update guidance, polling stops until retry/queue change, and failed personal actions report an in-panel error.

The joined-workstation farm regression exercises read_one, read, dismiss and clear through forwarding and confirms the local host inbox remains intact. Toast preference pruning was verified in a VM fixture. Seven dashboard checks passed. Local macOS passed 136 Python tests with one optional real-Blender test skipped. Linux farm/installer and Windows launcher/installer CI passed. Hosted macOS failed test_gateway_producer_prioritizes_without_controlling_jobs_or_workers, which passed locally and on Linux; its failed job was retried and remains a verification limit.

All nine downloaded packages matched their SHA-256 manifest. The exact final archive passed the 0.4.10 supervisor upgrade/forced-rollback rehearsal with frame bytes and timestamp preserved. The live previous updater detected 0.4.11. Public README downloads and both Vibes locales/listings verified after a private webspace backup. Existing Work visibility and media metadata preserved.

## 2026-12-17 — Full-render sampling and dashboard controls

Full renders of more than ten requested frames publish up to four evenly spaced production samples before dispatching the remaining frames. The manager projects duration and finish time from measured frame times and assigned renderers. Requeue can retain verified matching frames or explicitly replace output for the selected range. A blocked output produces one linked Needs attention notification. The expanded card uses three browser-local shortcuts per queue connection and a fixed Job details icon. Mobile Board columns snap at the full width of the scrollport.

- **macOS arm64, Blender 5.2.3** — Disposable 10- and 12-frame stepped sequences completed. The 12-frame run published 1, 9, 15 and 23 first, exposed a live estimate, and delivered all frames without duplicating samples. On the final 12-frame run, the last observed estimate was 16.3 seconds and actual elapsed time was 11.6 seconds.
- **Disposable farm checks** — Local and paired sample ordering, continued sampling after a manager restart, stale upload rejection, updated finish estimate after slower measurements, and preserved frame bytes and timestamps passed. Keep, explicit overwrite, unrelated frame preservation, collision notification, and interruption immediately before and after the atomic replacement passed. The macOS regression suite ran 140 tests with 139 passing and the optional real-Blender studio share test skipped.
- **Dashboard** — Seven Node checks and inline JavaScript syntax passed. The browser verified full-width columns at 320, 390 and 768 px, a five-column desktop Board at 1280 px, snapped horizontal navigation and filter jumps, persisted Open output folder selection, four aligned 44 px targets, focus in the task-size picker, both requeue choices, and live timing fields without horizontal clipping at 320 px.
- **Compatibility and remaining acceptance** — Queue schema and worker protocol are unchanged. Drain overwrite-enabled jobs before rolling back, since an earlier manager ignores the requeue policy sidecar. Production outputs that need version history require a separate backup. Keep this milestone open for Windows and Linux platform checks and the remaining browser zoom, touch and theme matrix.

## 2026-12-17 — 0.4.12 stable publication

Published v0.4.12 from 39adc1d1d8232a5b33667aa4f39694bb4ef71460. All nine uploaded packages passed downloaded SHA-256 verification. The previous desktop supervisor passed the exact runtime upgrade and forced rollback with frame bytes and modification time preserved. The 0.4.11 updater detected stable 0.4.12, including the verified runtime digest. Updated the public README downloads and both live Vibes locales after a verified private database and theme backup. Public project pages and Vibes listings passed verification with media and Work visibility preserved.

Windows installer and launcher checks and the Linux installer passed. The first Ubuntu farm run passed, while the hosted macOS gateway fixture exceeded its 12-second deadline while still delivering frames. The revised candidate only changes that test's deadline and the README. Its farm run remained pending at publication. The local macOS suite had 139 passes and one optional real-Blender studio share skip, with separate real Blender sampling verification recorded above.

## 2026-12-21 — Custom job buttons and dashboard refresh

Custom buttons now has one slot beside the job chevron and four along the bottom of the expanded card. Job details remains available on every expanded card. The dashboard reads existing three-slot browser preferences, preserving the selected actions and their order and keeping a previously configured Pause / Resume in the header. There is no queue or worker migration. Filters follow the Board's stage order.

Polling reuses unchanged job cards and avoids rendering the queue for identical snapshots. The inspector's frame gallery now loads when the Output tab is opened.

All 13 dashboard Node checks and the inline JavaScript syntax check passed. A macOS WebKit fixture with 60 fictional jobs verified the filter order, shortcut placement, inspector opening from a collapsed card, focus return and reuse of unchanged cards at 1280 and 390 CSS pixels. Across 20 single-job updates per layout, the fixture averaged about 8 ms per Board refresh versus 14 ms in v0.5.0, and 3 ms versus 6 ms in List. This measures client rendering and layout; manager and network timing remain open. Local candidate only.

## Dashboard responsiveness on shared queues (open)

Dashboard requests opt into summary responses on the existing jobs and render
settings routes. Settled frame listings are cached by folder modification
time. Delivery badges use one background scanner with at most eight pending
jobs. Badges can fill in after the job list appears and unchanged results are
rechecked after five minutes. Archive and cleanup operations still run their
full validation. Settings forms load without a cleanup estimate, which remains
available in the Storage usage and Preview cleanup paths. Older clients keep
the existing API responses. No queue schema, protocol, or data migration.

macOS Python 3.14 loopback tests used disposable queues and a synthetic Blender
worker. With 300 and 500 jobs and 100 frames per completed job, active job list
medians were 22 and 42 ms, and the 500-job first read took 194 ms. Render settings
took about 2 ms while rendering at 500 jobs. The priority action and confirmation
through the updated job list took 34 ms at 500 jobs. Dashboard Node, archive
verification, cleanup protection and publication crash recovery passed. Native
Windows with hundreds of delivery-backed jobs, a shared output destination,
browser painting and long-running refresh across several badge scans remain
open. No version bump or deployment.

## 2026-12-29 — Preview animation jobs (approved, acceptance open)

Implemented the agreed preview workflow from Blender and dashboard jobs: selected
range/step, adjustable shared presets, custom presets, independently relative or
fixed resolution and samples, Cycles and Eevee, and versioned sibling `_prev`
output folders. Relative resolution follows Blender's width/height convention
and includes its saved percentage. Preview settings are immutable per job;
Queue full render creates a separate production job with the original snapshot
and output path. Source jobs remain unchanged. The manager owns presets, output
reservation and scheduling; the Blender adapter owns quality semantics.

Preview workers advertise an optional protocol-2 capability. Older workers stay
eligible for ordinary jobs and cannot receive previews. Missing preview metadata
fails the job instead of silently rendering production quality. Compositor File
Output nodes are muted in memory for drafts. Shared preset edits detect concurrent
changes, and mapped-share preview folders must remain inside the share. See
[decision 014](decisions/014-preview-render-jobs.md) for the contract and rollback.

Evidence so far on macOS arm64, Python 3.12 and Blender 5.2.3:

- Six preview checks passed: relative/fixed/mixed quality, Cycles layer policies,
  engine rejection, validation, concurrent directory reservation, worker
  compatibility, shared preset persistence, restart stability, source-job
  preservation and separate full promotion. Fixtures use disposable queues.
- Real Cycles and Eevee single and batch adapter renders passed actual in-memory
  sample/dimension assertions, saved-resolution-percentage scaling and unchanged
  source bytes. Reproduce with `python3.12 tests/fixtures/preview-blender-smoke.py
  /path/to/Blender`.
- A separate disposable real-Blender manager and paired loopback worker delivered
  two frames at 32 × 32 through all four execution paths: local single, local
  batch, remote single and remote batch.
- The updated Blender add-on registered/unregistered successfully in Blender
  5.2.3. Thirteen dashboard Node checks, Python compilation and inline JavaScript
  syntax passed. Browser inspection confirmed the dashboard action, draft
  controls, a separately queued preview and the 390 px mobile dialog. Selected
  the mixed Quick draft preset, saved a custom shared Studio draft preset and
  verified focus returned to Queue preview after closing the dialog.
- Preview-specific manager restart preserved a published frame's bytes and
  timestamp, rejected the stale worker grant, and rendered only the missing
  frame under a fresh grant with unchanged preview settings.
- The full Python suite ran 221 tests: 217 passed, two skipped and two errors.
  The asset-remapping edge case was corrected during the run and its failed
  check passed separately; the final combined preview/asset-path run passed all
  13 checks. The connection restart fixture repeatedly failed
  because an existing process held UDP 8767 and its startup parser read the
  warning as a URL. That check passed using an isolated ephemeral discovery
  port; the existing process and production configuration were untouched.

Migration: no SQLite schema change or existing-job rewrite. Queue copies include
preset and preview sidecars; managed restore rebases queue-owned original output
references. Update the manager, extension and preview workers together. Finish or
remove preview jobs before rollback to an older manager, keeping external files
and a stopped-queue backup. Failed submissions may leave an empty reserved preview
folder, which is deliberately kept to avoid reusing another request's destination.

Remaining acceptance: a clean unmodified full-suite run with its discovery port
available; minimum supported Blender 4.5, native Windows/Linux, graphical Blender submission/shared preset
editing, full desktop/mobile/theme/zoom/keyboard matrix, active preview worker-loss and
remote-batch interruption scenarios, real compositor File Output
fixtures and mapped-share publication. Keep the milestone open. No version bump,
package publication or installed application replacement.

### 0.6.4 release candidate

Prepared from verified stable v0.6.3, retaining the released five-slot custom
buttons, filter order and incremental dashboard rendering. Ported only the preview
feature and its documentation. Synchronized runtime, extension and Mac bundle to
0.6.4/build 64. The isolated candidate passed 21 targeted preview/asset/adapter
checks, 13 Node checks and real Blender 5.2.3 Cycles/Eevee single/batch sample,
dimension and source-preservation assertions. Hosted validation, exact package
upgrade/rollback, downloaded asset hashes and updater detection are release gates.

## 2026-12-29 — Native online updater layout mismatch (hotfix candidate)

Reproduced the reported Mac/Windows “unexpected layout” error using the installed
Mac updater and published 0.6.5 runtime. Four files required by native installs
were absent; the earlier rehearsal used a downloaded runtime whose own required
list had been rewritten. The failure occurs before extraction and queue changes.

The packager now produces a canonical archive without source rewriting. New
validators accept complete canonical and former embedded layouts while preserving
file, digest and schema checks. Added a frozen native 0.6.5 reader fixture and
independent installed-app baseline to the supervisor test. CI runs layout tests
on macOS/Linux and Windows. See decision 016 for older embedded-only readers and
the separate schema-3/schema-4 manual-upgrade boundary. Existing releases and
installed apps remain unchanged while the candidate is verified.


### Mixed-version manual completion diagnosis

The connected Mac manager reports 0.6.5; its selected Windows queue host reports
0.6.4 over the saved pinned, authenticated connection. The older host rejects
Complete → Finished even though the newer local UI offers Mark finished. Missing
rendered files are not the cause. The Windows host needs the manual-completion
runtime (0.6.5 or newer). No live queue state was modified. The candidate now
explains a rejected manual-completion request with host-update guidance instead
of only the generic state error; no verification bypass or unsafe retry is added.


CI caught a Windows-only duplicate ZIP entry caused by mixing backslash renderer
paths with slash-separated required paths; archive member paths now normalize to
POSIX before deduplication. The native-baseline test also now uses its standalone
frozen fixture without requiring PYTHONPATH when invoked directly, matching CI.


## 2026-12-29 — Worker-list availability under notification contention

User-provided native Windows 0.6.6 logs show healthy `/health` and team identity
responses, followed by repeated `database is locked` failures in `/workers`
notification writes. A restart did not resolve that request-path bug. Removed
presence mutations from GET `/workers`; the existing manager sampling loop is
now its sole production caller, acquires the writer before observing state, and
uses a bounded 250 ms wait. Unchanged presence does not issue any writes.
No data migration, queue reset, filesystem deletion, or protocol change.
Regression checks use disposable queues and hold a SQLite writer while polling
the actual workers and inbox endpoints; notification state resumes afterward.
Native Windows verification and the source of any longer external writer stall
remain open; the log alone does not establish which operation held the writer.


## 2026-12-29 — Robust desktop startup (M7 follow-up, acceptance open)

Repeated Windows launches encounter the existing supervisor lock and emit a
traceback. Busy `/health` responses were treated as absent managers, and the
fallback worker-list request could fail on notification writes. The candidate
uses one native Windows window per session/port with an event to reopen its tray
window. Start is guarded while a child exists. Both startup probes accept valid
HTTP-503 health responses as liveness, without relaxing the updater's strict
readiness gate. Supervisor contenders wait up to twenty seconds, reuse a
responding manager, or safely acquire ownership after the prior owner exits.
Unresponsive owners receive an actionable message, without killing processes or
removing lock files. See decision 017. Runtime-only online updates cannot replace
installed native launchers; use the matching installer for these startup fixes.
No schema migration, queue reset, frame rewrite or pairing change.

Six disposable startup tests cover busy/unrelated health, live-owner reuse,
delayed binding, released owner, bounded refusal and OS-lock reuse after killing
an owner. Native Windows CI runs these tests and extends its installed Start/Stop
rehearsal with repeated foreground/background launches and tray reopen checks.
Keep acceptance open until that exact native candidate and the affected user's
installation are verified. The earlier unshipped 0.6.7 contention candidate's
release is superseded by this combined candidate; no 0.6.7 release was published.


## 2026-12-30 — Submission regression audit and repair

See [the focused audit](audits/2026-12-30-manager-regressions.md) and decision 018.
Live read-only settings probes through the Mac worker showed summary policy in
~0.08 s and a full settings request exceeding four seconds. The full route scans
cleanup output references; the add-on requests it before upload admission. The
provided log has no upload POST for the failed submissions. The host's own
add-on also fails, consistent with the shared policy route. The installed Mac
add-on received a backed-up one-line summary request; Blender restart loads it.
No live scene, queue, pairing or output changed.

Both host settings routes now avoid filesystem inventory. Cleanup scans without
the SQLite writer/upload admission lock, then fences batches of at most 32
unlinks using unchanged connection data_version, no active uploads, and all prior
identity/directory/pin checks. Invalidated automatic scans retry. Preflight
failures now distinguish no-upload from uncertain POST results, without replay.
The former startup-only 0.6.7 candidate is held; final publication must use this
combined audited commit, not the already-running older packaging preparation.

Blocked-inventory submission, changed-plan refusal, cleanup preview/confirmation,
interruption, stale publication and existing frame preservation checks passed
locally. Actual Blender 5.2.3 operators cover Test/Full/Preview, preflight timeout
and lost-reply warnings with synthetic endpoints. A ~16 MB file stream traversed
a paired pinned workstation to the host with exact scene bytes and prior frame
bytes/timestamps preserved. Automatic inventory may still delay scheduler dispatch
on slow filesystems; lifecycle-safe asynchronous maintenance remains open.

Startup/update follow-up: automatic inventory is deferred while the supervisor
holds the manager drained, so a slow scan cannot delay strict candidate readiness
and cause an unnecessary rollback. It starts only after resume. The disposable
regression holds inventory indefinitely, verifies health before resume, then
observes inventory begin afterward. This leaves upgrade readiness strict.
