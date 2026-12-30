# Testing queuetie

## Resilient queue connections

Run `PYTHONPATH=tests:. python3.12 -m unittest test_connections -v` on a host
that permits loopback listeners and subprocesses. Fixtures create their own
queues, TLS files and credentials. They exercise an already-unreachable legacy
HTTP team URL with a pinned HTTPS worker link, automatic migration with the same
worker/connection/member IDs, rendering and preserved frame bytes/timestamps,
revocation, a running client's recovery after a worker port change, wrong-pin
rejection before credential binding, bounded recovery discovery with new pairing
disabled, clone ambiguity, dual-interface identity, failed persistence, unknown
mutation results, explicit binds and offline-start retry.

Run the Routine reliability suite below and the existing farm pairing,
workstation switching, deferred upload and stale-publication tests. Run
`node --test tests/dashboard-workers.test.cjs` and
`python3.12 tests/check-dashboard-queue-isolation.py` with Playwright/Chromium.
The latter checks reconnect status, Retry connection routing and address details
at 1440 and 390 CSS pixels in both color schemes with reduced motion. Optional
`QUEUETIE_TEST_ARTIFACTS=/temporary/path` saves fictional UI screenshots.

Before closing this milestone, use disposable native macOS/Windows/Linux queues
and two actual private IPv4 networks. Pair once, upgrade in both orders, and
move the host, client and both without restarting. Repeat after sleep/wake,
offline startup and network flaps. Check Wi-Fi/Ethernet alternates, multiple
interfaces, blocked UDP, private-network firewall/permission prompts, explicit
bind/DNS restrictions, revoked credentials and a changed certificate. Observe
the 30-second reconnect target only after both apps and the network are ready.
Repeat while rendering and uploading: verify canonical bytes and timestamps,
retained staged frames, correct final job state and stale grant rejection.
Also rehearse the portable launcher's persisted pairing and its rollback from a
private stopped backup. CI/loopback mocks do not establish physical LAN behavior.

## Routine checks

For the [reliability review](audits/2026-12-22/README.md), run
`PYTHONPATH=tests:. python3.12 -m unittest test_reliability_review test_dispatch_recovery test_delivery_review test_thumbnails test_desktop_update test_studio_update`
on macOS or Linux. Run the dashboard isolation check below at both sizes.
Exercise the Blender operator with `blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python tests/fixtures/blender-asset-preflight.py`.

On a disposable native installation, start with an older launcher, update
the runtime, reload the dashboard and check component versions. Verify
an incorrect release or digest leaves the launcher usable. Install the
matching launcher, quit and reopen, recheck versions and run a paired job.
On Windows, check that cancelling an idle claim or stopping during transfer
leaves no worker renderer behind and that a pending staged upload survives.
Confirm the tray update waits for exit and opens the upgraded installation.

Run from the source directory. Use Python 3.12 for CI parity. The farm tests bind loopback ports and use disposable queue directories. Run them on a host that allows loopback listeners and child processes.

With Playwright and its Chromium engine installed, run `python3 tests/check-dashboard-queue-isolation.py` to exercise queue switching with delayed replies at desktop and touch-emulated mobile widths. The browser test uses fictional responses. The workstation integration test covers actual request routing with disposable queues.

For Settings → Queue storage, run `python3 tests/test_queue_storage.py -v` and `python3 tests/test_farm.py FarmTest.test_storage_scan_runs_in_background_while_manager_dispatches FarmTest.test_manager_restart_and_scratch_retention -v`. The inventory tests check shared files, links outside the queue and partial scans. The farm tests hold a scan open while a render completes, then check the estimate against allocated scratch space and confirm the scan preserves render and scratch files. The dashboard queue isolation check also verifies that storage totals reset on queue switch at both widths.

When checking on another filesystem, compare a disposable queue with an independent inventory of regular files on its volume. Count each hard-linked file once. Include queue frames, shared assets and abandoned scratch. Record the platform, filesystem, counted bytes, partial results and scan time. Validate separately that the reported estimate matches space freed by the applicable cleanup policy. Some filesystems report apparent file sizes or count shared extents individually.

Run `python3 tests/test_farm.py FarmTest.test_storage_cleanup_preview_protects_outputs_and_pins_and_preserves_schedule FarmTest.test_interrupted_cleanup_can_resume_without_touching_delivered_frames FarmTest.test_single_frame_upload_restart_and_replay_preserve_authoritative_bytes -v`. The fixtures add an output reference after a preview, interrupt the manager after the first unlink, and hold a worker upload open during a preview. Compare delivered bytes and check that replaying a stale worker grant fails. The dashboard queue isolation check covers preview, confirmation, and queue routing at desktop and mobile widths.

For Settings → Analytics, run `python3 tests/test_queue_storage.py -v` and `python3 tests/test_farm.py FarmTest.test_render_history_keeps_deleted_jobs_and_does_not_count_reused_frames_as_new FarmTest.test_roles_and_revocable_worker_pairing FarmTest.test_a_workstation_runs_the_dashboard_and_helps_another_queue -v`. The tests cover time across concurrent workers, UTC month boundaries, repeated migration, reused frames, historical names after deletion and role enforcement. The browser queue isolation check exercises the month chart, date filters, search and selected queue on desktop and mobile.

For archive protection, run `python3 tests/test_farm.py FarmTest.test_archive_automatically_includes_finished_queue_only_jobs FarmTest.test_archive_bulk_skips_queue_only_and_changed_deliveries FarmTest.test_archive_manager_restart_restores_uncommitted_inputs_and_retires_committed_inputs -v`. These fixtures cover the archive schedule, mixed selections, changed and unavailable deliveries, shared assets and restart on both sides of the archive commit. The dashboard queue isolation check exercises the Queue only badge and filter, then confirms that finished queue-only and externally delivered jobs are both submitted for archiving.

Run `PYTHONPATH=tests python3 -m unittest test_requeue_recovery` on a host that allows loopback listeners. This holds frame verification past the original worker lease, checks renewals and delivery, and interrupts the manager during preparation and after folder promotion. It also checks that a retained EXR reference resolves after promotion.

```sh
python3 -m compileall -q queuetie.py queuety.py queue_state.py queue_storage.py lan.py asset_paths.py verified_assets.py submit.py thumbnails.py updates.py render_modules addon packaging tests
python3 -m unittest discover -s tests -v
```

Run `node --test tests/dashboard-workers.test.cjs` to exercise the shipped
worker renderer with a versioned online worker, a known offline worker and
an injected rendering failure. The wake check spies on the command and
does not send a network packet. For graphical acceptance, use a disposable
queue with paired workers, disconnect one, and confirm the host and both
workers remain listed. Verify the wake action and permission boundaries.

For static validation, check the dashboard's inline JavaScript with `node --check` after extracting the script block, run `bash -n` on packaging shell scripts, and run `plutil -lint` on the macOS bundle plist. The macOS release build compiles and type-checks Swift. Windows CI compiles the C# desktop app and exercises launcher/installer entry points. Python and JavaScript have no configured project lint or semantic type-check command. See the [CI workflow](../.github/workflows/validate.yml).

Check the After Effects script with `node --check < packaging/after-effects/Queuetie.jsx`. Run the Blender ownership fixture with `Blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python tests/fixtures/blender-asset-preflight.py`. It creates a scratch scene, finds a missing image through a material, and verifies its object selection and submit settings. For a graphical check, open a scratch scene with a missing linked asset and confirm **Find in Scene** selects the object and reveals it in the Outliner.

For **Ignore missing linked assets**, submit a scratch scene with one available relative texture, one missing texture and a missing linked Blender library. Verify the default fails, then enable the option and check the test frames and the warning in the render log. Use a paired worker for a full batch. The worker contract and farm tests cover legacy worker eligibility and rejection of the override for verified snapshots.

In an isolated manager, set up secure pairing in Settings, restart, and use the fresh link from Workers in an updated launcher. Verify a changed host trust code fails before binding the worker, the original code survives a restart and discovery supplies only the endpoint. Test nearby pairing separately on two machines. For render settings, submit with overrides, resize a running job, and confirm the active grants finish and the remaining task plan changes without modifying published files. The temporary farm tests cover the same checks over loopback.

Build from an isolated source copy or clean checkout because the release script writes archives beside the source. Follow the [build and release guide](RELEASING.md). Inspect the contents and integrity of each package before trusting it. A package build alone does not establish an install or upgrade result.

## Representative projects

| Fixture | Reproduction and assertions |
| --- | --- |
| Color Bars | Run `python3 tests/test_farm.py FarmTest.test_colorbars_module_submits_renders_and_delivers_without_blender -v`. The test generates a 64×36 JSON project, renders eight frames with a LAN helper, and checks delivery, image differences and preview access. |
| Blender CLI smoke | Generate the default factory cube, set Cycles to CPU and one sample, and set 64×64 at 100%. Start the existing manager with a disposable `QUEUETIE_DATA`, `--blender /path/to/Blender`, and `--port 0`. Use the printed URL in `python3 submit.py cube.blend --manager URL --start 1 --end 3 --output /absolute/temp/cube-####.png`. Check the job's final state, exact file count, and image dimensions. |
| Windows Cycles performance | Save a GPU scene and render the same frame in Blender and through a disposable queue in Auto mode. Use the same Blender installation and compare Blender's render time excluding file save. Verify that the queue log names the enabled Cycles devices from Blender Preferences. Repeat with an unlimited batch and verify the delivered images. |
| Live sizing and queue overlap | Run the farm tests for local Unlimited to Smart, late worker splits, live Fixed resizing and free workers. Verify a superseded upload returns 410, saved bytes and timestamps survive, and draining stays active until both jobs finish. On real machines repeat with a slow Blender frame, a new helper and two queued scenes. Verify jobs sharing an output directory stay sequential. |
| Smart frame tasks | Run the Smart allocation and restart tests in `tests/test_farm.py`. They check one task with a sole executor, a split weighted by timing history, and recovery of only unfinished frames with rejection of the old grant. |
| Synthetic Blender | `tests/test_farm.py` generates a fake Blender executable that emits small valid PNGs. Use it for repeatable manager/worker and job control behavior. The color and path tests do not establish actual Blender behavior. |
| Future renderer fixtures | Add a generated Blender scene with linked textures, UNC/NAS path cases, and OpenEXR output. Add a redistributable After Effects project with explicit font, footage, and temporal requirements when the integration begins. |

For the cube, generate the input inside a temporary directory. Replace the illustrative executable path with the installed Blender binary.

```sh
fixture_dir="$(mktemp -d)"
export QUEUETIE_FIXTURE="$fixture_dir/cube.blend"
export QUEUETIE_DATA="$fixture_dir/queue"
/path/to/Blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python-expr 'import bpy, os; s = bpy.context.scene; s.render.engine = "CYCLES"; s.cycles.device = "CPU"; s.cycles.samples = 1; s.render.resolution_x = s.render.resolution_y = 64; s.render.resolution_percentage = 100; bpy.ops.wm.save_as_mainfile(filepath=os.environ["QUEUETIE_FIXTURE"])'
```

Record monotonic time from manager process launch to the first successful dashboard response, time from submission to the first observed completion, and manager-only RSS while idle (`ps -o rss= -p PID` on macOS). Record OS, CPU architecture, Python and Blender versions, frame count, batch size, and polling interval. The first measurements are in [Progress](PROGRESS.md). Add repeated sampling, CPU, assignment latency, throughput under file transfer, and scale tests before setting acceptance budgets.

## Reliability and migration test matrix

Isolate file-system and network tests from production data. Record expected frame names and bytes independently of the queue. A recovery test passes when the correct files and final state agree, including after a second restart.

| Case | Expected assertion | Baseline coverage |
| --- | --- | --- |
| Worker disconnect or reassignment | Preserve completed files; render outstanding work under the configured policy. | Tests cover manager fallback, partial batch expiry on a pinned worker, drain, deferred reassignment and abort. The real Blender loopback run kills one helper and replaces it mid-batch. |
| Manager kill and restart | Single manager owns the queue; resume missing work without modifying published files. | Single-frame tests cover worker upload, stage copy, both sides of replacement and commits. The batch test kills the manager after a receipt commits, publishes that receipt after restart, then dispatches only the last missing frame. |
| Expired, replayed or canceled attempt | A stale result cannot modify canonical bytes or advance queue state. | Tests cover a lease expiring partway through upload, old submissions after reassignment or restart, and duplicate batch uploads after a lost acknowledgment. |
| Corrupt, missing or inaccessible artifact | Surface the failure; keep correct output and retry only eligible work. | Invalid PNG uploads are rejected. A blocked destination keeps its verified receipt and retries delivery without rerendering that frame. Full OpenEXR corruption, disk-full and actual NAS loss remain open. |
| Upgrade and restore | Maintain supported old jobs, settings and paths, with restart and documented rollback. | Frozen 0.2.0 and 0.2.6 schemas and schema 1 and 2 migration tests. Coverage includes a process killed before schema commit, unsupported-version refusal, stopped backup restore, preserved PNGs, and worker reconnection. |
| Mixed platform and security | Only eligible, authorized workers claim. Test role scope, credentials, first-run flows, and actual mounts. | Existing mapping, role, pairing and device tests. The macOS manager and native Windows worker passed the Blender batch recovery check with a blocked local destination. Actual NAS loss and broader deployment checks remain open. |

## Queue compatibility baseline

| Source | Destination | What the fixture represents |
| --- | --- | --- |
| 0.2.0 macOS app manager | Schema 3 manager | Original job-only schema. Published PNGs live in the queue, with delivered files stored separately. Upgrading adds the newer settings and job fields with defaults. |
| 0.2.6 portable and unversioned 0.2.8 managers | Schema 3 manager | These source snapshots have the same job and settings schema. Upgrading keeps settings, persisted attempts and external output references, and marks previously running attempts interrupted. |
| M2 manager using schema 1 | Schema 3 manager | Keeps existing task and attempt links and adds the grant and retry records. |
| M3 manager using schema 2 | Schema 3 manager | Keeps single-frame grants and attempt links while allowing one attempt to grant multiple frames. Keeps the frame step and batch size. |

The historical baseline is the two unversioned layouts. Schema 1 and 2 represent the M2 and M3 development snapshots. Other release and prerelease layouts need their own migration evidence. The checked-in SQL fixtures describe schemas only. Tests generate the sample queue, projects, frames, and pairing keys in temporary directories.

Run the compatibility tests directly:

```sh
python3 tests/test_farm.py -v FarmTest.test_legacy_queues_upgrade_and_restore_without_rerendering_published_frames FarmTest.test_legacy_png_worker_and_test_to_full_promotion FarmTest.test_controlled_renderer_failure_retries_only_the_missing_frame
```

The worker test uses the minimal shared-key PNG request shape. Without capability metadata it can claim a single frame, download its scene, and send a PNG. It does not establish support for old worker binaries with batching, OpenEXR, strict pairing, or TLS. The promotion test checks the existing `/jobs` and `/requeue` behavior through the manager. The synthetic Blender executable supports a controlled nonzero exit for the frame selected by the test. The tests verify unchanged bytes and timestamps on already published frames.

### Schema 3 migration

The manager reads SQLite's `PRAGMA user_version` under the queue lock. The migration upgrades unversioned queues to the M2 layout, adds batch-capable grants and retry metadata, checks the renderer, and writes version 3 in one transaction. Schema 2 grants are copied without changing their attempt identities. Existing frame references and measurement rows are retained. Startup reconciles publication journals before interrupting unfinished attempts and requeuing their jobs.

Existing attempts link to the exact frame group recorded at execution. If an old attempt contains only part of its original task, its exact historical group is retained. Newly executed subsets link to the full task plan. This preserves existing settings, review states, output references and completed frames. See the [architecture](ARCHITECTURE.md#wire-and-data-contracts) for current manager and worker ownership.

Drain running work and back up the entire stopped queue plus external output locations before upgrading. Keep publication journals and their stages until the matching manager has reconciled them. A batch that is still running across upgrade or restart gets a fresh grant for missing frames. Existing workers use the same HTTP protocol. Only M4 workers retry an interrupted upload within the original lease. To roll back, restore the pre-upgrade backup with the matching older manager and keep the upgraded copy to reconcile work completed after the backup.

### Schema 4 and persistent team access

Schema 4 adds the team listener port and hashed membership credentials to the queue database. Earlier managers cannot open a schema 4 queue. Keep a stopped schema 3 backup for rollback. Existing in-memory sessions from earlier versions need one new invitation after upgrading. Restoring an older backup can restore the team access recorded at the time of that backup. Review the member list before making a restored queue reachable on the LAN.

Run `python3 tests/test_farm.py FarmTest.test_team_dashboard_members_survive_restart_and_can_be_revoked_individually FarmTest.test_a_workstation_runs_the_dashboard_and_helps_another_queue -v`. The rehearsal verifies reuse of the original team address and saved browser and workstation credentials after restart, individual revocation, rejection of unused pre-restart invites, and preservation of existing render output.

### Single-frame publication checks

```sh
python3 tests/test_farm.py -v FarmTest.test_single_frame_publication_recovers_across_process_death FarmTest.test_single_frame_upload_restart_and_replay_preserve_authoritative_bytes FarmTest.test_single_frame_lease_can_expire_during_upload
```

For manual Blender verification, generate a disposable CPU scene, pause local rendering and pair a helper. Submit three single-frame tasks to an empty external destination. Stop the manager once frame 1 is published and frame 2 is leased. Restart the manager and reconnect the helper. Compare frame 1's bytes and timestamp, verify all three final images and the final queue state, and inspect attempts for frame 2.

### Batch and reconnect checks

```sh
python3 tests/test_farm.py -v FarmTest.test_batch_restart_recovers_received_frame_before_dispatch FarmTest.test_pinned_batch_expiry_respects_target_and_stops_on_renderer_error FarmTest.test_batch_delivery_retries_existing_verified_frame FarmTest.test_batch_worker_resends_after_lost_ack FarmTest.test_batch_drain_reassign_and_cancel_preserve_published_frames
```

For the mixed-platform Blender check, run the manager and a helper on different supported operating systems with matching Blender versions. Start a batch aimed at a disposable output destination. After the first verified frame, stop the worker and temporarily block the destination. Check that the replacement receives only missing frames and that delivery resumes when the original folder returns. Check exact frame bytes, file count, timestamps, attempt history and task identity. Use the same procedure with a real shared mount if claiming recovery from its loss.

### Renderer and worker contract checks

```sh
python3 tests/test_render_contract.py -v
python3 tests/test_farm.py -v FarmTest.test_worker_protocol_excludes_incompatible_advertisements FarmTest.test_legacy_png_worker_and_test_to_full_promotion
```

Exercise the previous and current worker and manager in both combinations with disposable batches. For native Blender verification, generate a saved scene with a linked texture, use a matching renderer version and a GPU backend present on the worker, and submit a stepped OpenEXR sequence. Confirm that the assigned worker negotiated the protocol and that the renderer selected the reported backend. Decode the delivered frames in Blender and request a dashboard PNG preview. Test shared mappings when the source and worker paths differ.

### After Effects pilot checks

Run `python3 tests/test_after_effects.py -v` against the controlled aerender fixture. The tests cover worker eligibility, pilot snapshot preflight, exact stepped frame outputs, malformed PNGs, renderer errors and abort. The paired-worker check uses disposable queues and the CLI entry points on macOS.

On each native pilot platform, save a small self-contained composition with a visible change between successive frames and one PNG Sequence output module. [The synthetic fixture script](../tests/fixtures/after-effects-png.jsx) creates a moving solid in an empty project using the installed PNG Alpha output template. If that template is unavailable, choose PNG Sequence in the queued item's Output Module before saving a scratch copy. Submit a stepped range through the [pilot CLI](AFTER_EFFECTS.md) and compare decoded pixels to a continuous render from After Effects. Verify the dashboard PNG and worker assignment, then abort a render and check that it publishes no new frame. Record the Adobe build and background session. Keep the fixture and its output separate from production projects.

### Managed and verified shared assets

```sh
python3 tests/test_verified_assets.py -v
python3 tests/test_farm.py -v FarmTest.test_managed_snapshot_range_authorization_restart_and_requeue
```

Generate a saved Blender scene with an unpacked, single-file texture and render a reference PNG. Submit a managed batch, remove the source texture, and compare the decoded frame to the reference. Repeat with a paired helper and the manager paused, then with **Verified shared** from a mapped read-only source. Change the shared texture after submission to check that the renderer rejects the mismatched bytes. Restore the exact input and retry. When testing a real NAS, disconnect the mount and test a separate no-NAS farm on two OSes. Confirm that older workers only claim the existing shared-path jobs. Test a read-only output destination separately from read-only render inputs.

## Verify the first Blender render

1. Start a Blender manager with a fresh disposable queue. Verify the wizard opens with the three setup choices. Walk each branch. Save a queue name, download the extension, and reopen from **Settings → Setup wizard** after closing midway. Verify the name after restarting. Map a disposable shared folder through the picker, configure secure pairing, pair a second app using the link, and verify its name and online status. For a studio, verify the invite handoff. A viewer should see no setup or submission controls.
2. Save a generated Blender scene with three PNG frames and a disposable output destination. Use the extension's **Test Frames** operator. Verify the wizard reports the completed test, **Review test in queue** opens the job, and a preview opens. Click **Queue full render** on the test job, confirm the range, and submit. Verify the full job completes and writes exactly three images to the chosen destination.
3. For M7 distributed acceptance, have a creative unfamiliar with queuetie install the manager, extension and worker on the platforms under test. Have them pair the worker, submit a test render and verify from the job activity that the worker actually rendered a frame. Record elapsed time, assistance, platform versions, and both discovery and manual pairing outcomes.

Run `python3 tests/test_farm.py FarmTest.test_strict_pairing_expiry_restart_and_repair -v` for the manual-link protocol. The test expires a token record in a disposable queue so the check can run without waiting ten minutes. It verifies rejection of an unused expired link, reconnect with a paired identity after the invitation window and a restart, rejection of a different worker identity, and successful re-pairing after revocation.

## Verify the studio host walkthrough

Open **Studio with a server** in a disposable Blender manager. Select each host
and verify the matching instructions are visible. Expand the headless Linux,
WSL networking, and Container Station details. Close the wizard, reload the
dashboard, and verify that it resumes on the selected host before continuing
to queue naming. Open **Get AI help with this setup**, change hosts, and verify that the prompt changes to match. Copy it and paste it into a scratch editor. If the browser blocks clipboard access, verify that it selects the prompt for manual copying. These checks cover navigation and content. First-time installs,
network reachability, and real hardware remain deployment checks.

## Verify queued job ordering

Drain a disposable manager and submit three equal-priority jobs plus one higher-priority job. In Board, drag the last equal-priority job above the first, then move it below a peer using its handle or **↓**. Verify the visible order and retry after reloading. Drops on a higher-priority or rendering job must have no effect. Resume the manager and verify the configured priority and revised within-priority order. The farm regression covers the manager's before/after actions and cross-priority rejection.

## Verify HTTPS worker pairing

1. Generate a temporary certificate with a DNS subject alternative name of `localhost`. Start an isolated manager with a disposable queue, `--worker-bind 127.0.0.1`, a fixed unused worker port, `QUEUETIE_WORKER_HOST=localhost`, `QUEUETIE_STRICT_PAIRING=1`, and the test certificate and key configured through `QUEUETIE_TLS_CERT` and `QUEUETIE_TLS_KEY`.
2. Obtain a fresh pairing link and confirm it advertises HTTPS. Verify that a client without trust in the test certificate rejects the listener. Trust that certificate for the test client only, then verify that connecting by IP instead of the advertised hostname still fails certificate validation.
3. Keep the approved hostname and use a separate worker process with the test certificate trusted. Pair using the link, pause the manager's local renderer, and submit a disposable job. Confirm the worker rendered the frame and compare its bytes to the reference.
4. Restart the manager on the same worker port. Reconnect using the original token and worker identity. Confirm the worker delivers new work and the first frame still matches its reference. Remove the disposable queue and temporary certificate material when the test ends.

For discovery, use **Settings → Network & pairing → LAN discovery and secure pairing** on the queue host. Enable discovery and individual worker links, enter the HTTPS paths and hostname, save, and restart. For a service deployment, `QUEUETIE_DISCOVERY=1` with strict pairing and trusted HTTPS provides the same capability. On another machine on the same private IPv4 LAN, type `?` in the worker launcher. Confirm it displays only manager endpoints and leaves you at the pairing prompt. Turn off discovery and restart to verify that pairing by link still works.

Run `python3 tests/test_farm.py FarmTest.test_dashboard_network_settings_enable_discovery_and_preserve_existing_worker_pairing FarmTest.test_dashboard_network_settings_respect_launch_overrides_and_deny_gateway_access ListenerTest -v` for loopback coverage. These checks use a disposable queue and an explicitly trusted fixture certificate. They verify validation before persistence, application after restart, passcode redemption, existing credential preservation when discovery is turned off, launch overrides, and rejection of gateway access.

For passcode pairing, select a trusted manager from the launcher and match the request label in **Workers → Nearby workers**. Set a passcode in the dashboard and enter it on the worker. Verify the request disappears, the worker renders, and restarting it with the saved pairing reconnects. Separate requests should fail after five incorrect passcodes or three minutes, and entering a passcode before the administrator sets one should leave the request pending. Verify a manual pairing link still works.

## Rehearse a stopped-queue restore

For managed backups, run `python3 tests/test_farm.py FarmTest.test_managed_backup_restores_queue_frames_assets_history_and_renders FarmTest.test_manual_backup_refuses_active_render FarmTest.test_backup_copies_never_expose_unfinished_queues FarmTest.test_stopped_queue_copy_preserves_hardlinks_and_existing_destination -v`. The rehearsal checks queue-owned frame bytes, archived history, shared asset links, moved backup recovery, a fresh render on the restored queue, and rejection of changed or interrupted copies. Compare the original external delivery bytes after the run. The dashboard queue isolation check covers manual creation and guided restore on desktop and mobile.

Run `python3 tests/test_farm.py FarmTest.test_scheduled_backups_wait_recover_and_rotate_only_verified_copies -v` for the automatic schedule. The fixture models a worker holding a grant at an overdue time, missing several intervals, restarting after publication and before rotation, and losing the destination temporarily. It checks that a fourth verified copy retires only the oldest eligible copy and that manual, changed, and locked copies stay in place. The dashboard queue isolation check covers saving a schedule and displaying an overdue reason.

For the packaged Windows launcher, the native installer job runs
`--queue-copy-check` with a disposable original, backup and restore, verifies
SQLite and frame bytes, and starts the restored queue. The desktop entry and
installed Linux script are verified in the Linux installer job. Its
scripted chooser rehearsal checks the backup, restore, cancel and existing
destination paths, including preserved hardlinks and next-start selection.

For the macOS launcher controls, use a disposable queue containing a known
job. Verify both copy actions are unavailable while the manager runs. Stop
it, open **Setup and diagnostics**, and back up the queue to a new folder.
Restore to another new folder, confirm the launcher selects it, then start
the manager and compare the job, history and published files. Cancel a
folder dialog and try an existing destination to check that the source and
original destination stay intact.


1. Generate a disposable queue on the source manager and complete a test render. Record job IDs, state, settings, output paths and a checksum of the delivered frames. Keep the example's external outputs under a disposable folder. Stop the manager and disconnect its workers.
2. Copy the entire queue directory into a private backup, including `queue.sqlite`, SQLite sidecars if present, job folders and pairing state. For a queue with managed snapshots, use a copy or archive tool that preserves hardlinks within the queue. Back up files delivered outside the queue separately. External frame references and project mappings retain their original paths when the queue directory moves.
3. Make a separate copy of the backup and select that copy as `QUEUETIE_DATA` for the target manager. Keep the backup untouched. Use an isolated listener. Keep original external paths accessible for read-only inspection. Use isolated destinations for new work during the rehearsal.
4. Confirm the saved job states and settings, view the old frames, and compare the external output checksums. Restart once more and confirm the same results. Reconnect a worker with the saved pairing credential when appropriate. Update its endpoint if the hostname or port changed. Submit a fresh render inside the disposable environment and verify the worker completes it.
5. To roll back, stop the target manager. Restore a fresh copy of the pre-upgrade backup and use the original manager version and configuration. Recover external output files independently if they changed. Jobs and settings added after the backup require separate reconciliation.

Document the compatibility window and pending-work behavior before shipping a schema change. Verify strict pairing, external deployment settings, and platform-specific paths separately if the installation uses them.

For a preview-to-preview rehearsal, run both packaged manager versions with separate disposable queue paths. Complete a render to an external output folder, activate update drain, and submit a second job that stays queued. Stop the source manager and use `--copy-queue-to` to create the backup and separate upgrade and rollback copies. Verify the upgraded manager picks up the held job and preserves the earlier output's checksum, modification time, and queue settings. Move the rehearsal's new outputs aside before testing rollback so the older manager has a fresh destination. Compare the backup database checksum before and after the rehearsal.

On macOS, run the signed test bundle's `Contents/MacOS/queuetie --startup-check`
with `QUEUETIE_DATA` set to the absolute path of the disposable upgrade copy
and `QUEUETIE_PORT` set to an unused loopback port other than 8765. The native
launcher uses Blender's bundled Python and exits zero only after its own
manager responds and stops. Review `manager.log` in the disposable queue if the
check fails.

## Verify the QNAP image and studio updater

Run `packaging/build-qnap-image.sh` against Docker Engine 24 from an isolated
checkout. Keep the candidate archive checksum with the test record. On
Container Station 3, import the archive using **Images → Import** with
**Import and create container** unchecked. Validate and start the matching
Compose configuration with disposable named volumes.

- Confirm the dashboard responds over trusted HTTPS and rejects unsigned-in
  requests. Download the CA and compare its SHA-256 fingerprint with QTS
  logs. Confirm unrelated files are unavailable through the public endpoint.
- Check **Settings → Queue host** and the wizard. Test Auto, an explicit
  local assignment, and the wait state with the worker offline. Disable
  rendering during a local task and compare the completed frame's bytes
  and timestamp after restart.
- Mount a disposable share without a central renders folder. Check read
  and write access separately and pair a workstation over HTTPS. Submit a
  **Full Render**, frames 1–3, 640 × 360, PNG, with a Blender-defined output.
  Decode each PNG and confirm the worker rendered every frame. Disconnect
  the worker and confirm another job waits with zero local attempts.
- Recreate the application and then replace the image against the same
  stopped volumes. Confirm the CA, rendering preference, outstanding
  work and published frames are preserved. Rehearse a read-only trust
  mount and verify the manager remains available with a clear diagnosis.

The scheduler regression runs as part of the farm suite. Reproduce the
real Blender mapped-delivery check on macOS, Windows, or Linux by setting
`QUEUETIE_TEST_BLENDER` to the Blender executable and running
`python3 tests/test_farm.py FarmTest.test_studio_worker_publishes_to_the_mapped_project_share -v`.
This local check uses two processes and a disposable folder.

Rehearse a compatible fixture update while a real render is running. Hold a
second job through the restart, verify it completes under the new manager,
and compare the bytes and timestamp of an earlier delivered frame. Repeat
with a candidate that fails startup. Confirm the supervisor restores the
previous manager and the stopped-queue database. Exercise Container Station
import and worker pairing on QTS before claiming hardware validation.

## Verify worker power controls and deferred delivery

Run `python3 tests/test_farm.py FarmTest.test_secure_worker_restart_and_deferred_upload_reconnect -v`.
The disposable HTTPS rehearsal configures a fixture MAC, intercepts the
wake request so no hardware wakes, refuses a shared-path job, interrupts
upload, and checks that staged PNG bytes reach the original assignment after
reconnection. It also checks restart after the current task and manager
restart with the same worker identity and saved wake preference.

On the intended LAN, test the actual worker's supported sleep state and
the manager's broadcast interface. On macOS and Windows, confirm an active
render prevents idle sleep and ordinary sleep resumes after the task. For
VPN acceptance, disconnect after a Managed snapshot has downloaded, inspect
the worker's local PNGs, and restore the link within the lease. Verify that
a cancelled or superseded assignment cannot publish the retained frames.

## Verify online updates for desktop managers

Run `python3 tests/test_desktop_update.py -v` against a disposable queue.
The test installs a deliberately broken candidate and verifies rollback.
It then installs a compatible fixture, verifies the same completed frame
bytes and timestamp, stops through the desktop launcher endpoint, and
restarts into the installed runtime. Run this before publishing a stable
manager update for the desktop channel.

## Verify the desktop launcher lifecycle

Build from an isolated checkout and use a disposable queue. Start the manager
and confirm that startup leaves the browser closed. Close the launcher
window and confirm the same manager is still serving requests. Reopen from
the macOS menu bar or Windows notification area, then explicitly quit and
check that the manager's loopback port closes. Repeat while the launcher is
connected to a separately started manager and confirm that process survives.

With a disposable user profile, check that **Start at login** defaults to off,
sign-in startup respects the setting, and the browser remains closed.
Remove the optional login item after the check. The Windows native
`--startup-check` also exercises Close, tray visibility, reopen and stop.

## Verify saved queue switching

Use a disposable workstation and two managers. Connect to one with a team
invite and the other with a worker-only link. Verify the dashboard and
submission endpoint follow the team connection and return to the local queue
for a worker-only connection. Switch away while the workstation is rendering.
Verify the active task finishes, its output is published by the original
manager, and the published bytes and timestamp are preserved after switching
back. Restart the workstation and verify it restores the active connection
and still lists both saved queues. Repeat from a legacy `workstation.json`
and verify the worker identity and pairing survive.

In the browser, verify the **Queue connection** picker stays available when a
team host goes offline, and the two add-queue modes display the corresponding
invite or pairing-link field.

## Verify studio role isolation

For the studio role workflow, run `python3 tests/test_farm.py FarmTest.test_gateway_producer_prioritizes_without_controlling_jobs_or_workers FarmTest.test_team_invites_apply_roles_to_the_same_queue -v`. The gateway check holds two artist submissions with update drain. A producer prioritizes the later job, and an administrator drains and then reopens the assigned worker. The test verifies the producer's audit entry, that the urgent job runs first, and that every worker-delivered frame matches the reference. It also checks denial of submit, pause, deletion, drain changes, and worker pairing. The team check covers producer access through an invite alongside the existing viewer and artist roles.

For workstation availability, run `python3 tests/test_farm.py FarmTest.test_a_workstation_runs_the_dashboard_and_helps_another_queue FarmTest.test_batch_drain_reassign_and_cancel_preserve_published_frames -v`. Pause a joined workstation with a frame in flight, confirm it publishes the frame, and confirm the worker remains online without claiming another frame. Resume it and check that queued work completes and the first frame keeps its bytes and timestamp. Repeat with the manager's **Drain worker** and **Allow jobs** controls.

## Measure studio queue capacity

Run `python3 tests/benchmark_studio.py 100 1000 5000` on a host that permits
loopback listeners. It creates disposable queues with three finished one-frame
jobs for every paused job. Each request timing is the median of five sequential
requests. The concurrent result is elapsed time for four full queue reads
while a separate synthetic job is active.

The renderer pauses before writing the second frame. The rehearsal kills the
manager after the first frame is published, restarts it, and verifies that the
interrupted attempt is recorded, exactly six valid outputs are present, and
the first frame retains its original bytes and modification time. The
reported completion time includes the synthetic renderer's frame delay.

Record OS, architecture, Python version, and storage environment. Compare
before and after on the same host without concurrent build or test runs.
This measures manager overhead on synthetic local queues. A live studio
workload, transfer throughput, and remote worker scaling need separate runs.

## Queue storage checks

Run `python3 tests/test_farm.py FarmTest.test_archive_automatically_includes_finished_queue_only_jobs -v`.
Use an externally delivered accepted render, a queue-only accepted render, and a
render awaiting review. Compare delivered file bytes before and after the manager
restarts. Confirm only the verified and accepted external job archives. Exercise
the folder picker while stopped, then verify the next launch reports the selected
path. Keep the original queue for rollback.

### 0.4 delivery stalls

In a disposable source copy run `python3.12 -m unittest discover -s tests -p test_dispatch_recovery.py -v`. Repeat with QUEUETIE_TEST_STALL_SECONDS set to 6, 25 and 90. The gate holds a completed private stage before the installation transaction. A second worker must renew, publish and finish while that gate remains closed. Both files must match the generated images. The pause test requires the staged output to remain invisible, removal of private stages and successful resume. Also run the process-death publication matrix. These tests do not emulate a blocked link or a failed network filesystem.

### Adaptive Smart scheduling

Run `python3.12 -m unittest discover -s tests -p test_lane_policy.py -v` in the disposable test copy. The fast-worker case holds a slow lease, confirms the extra task is disjoint, then checks every published image. The drain case excludes the drained helper from the next wave. Test local re-entry with rendering initially paused. Repeat on physical machines with expensive loading and variable render costs before making throughput claims.

## Smart scheduling and Windows timing

Run `python3.12 -m unittest discover -s tests -p test_smart_costs.py -v` for the synthetic timings and repeat with `test_lane_policy.py` for live loopback workers. The synthetic 1,449-frame comparison holds speeds fixed after one decision. It measures the effect of that split alone. It cannot predict total savings on a real scene.

Use a disposable manager and a generated animation with a lightweight section and a dense section. Keep Blender version, OptiX device, assets, resolution, seed, samples and output storage constant. Check that the render log has no missing assets. Use separate empty output directories for each run.

1. On Windows alone, render the same dense frames as one Unlimited batch and as several Fixed batches. Compare the first frame with later frames in each batch. Run the same range directly in Blender for a control.
2. With the same two machines, compare Smart and Unlimited. Repeat in reverse order to expose cold cache effects. For a before/after comparison repeat Smart on the previous manager in a separate disposable queue.
3. On the Windows host, record GPU use and memory once a second with Task Manager or, if available, `nvidia-smi --query-gpu=timestamp,utilization.gpu,memory.used,memory.total --format=csv -l 1`. Record CPU use, disk and network activity alongside frame saves. Stop collection after each run.
4. Compare total duration, restart counts, within-batch frame intervals and output contents. Verify no reload for short fluctuations, and confirm a useful late worker still shortens a long job. Check worker loss, stalled uploads, restart recovery and stale publication rejection separately.

Smart writes JSON lines prefixed with `queuetie Smart` to the job render log. Times are in seconds. Each lane is indexed within its batch. The first acceptance includes startup, transfer and publication. The renderer duration includes frame setup and saving. Publication measures the manager's acceptance path. Missing measurements are unknown. The startup estimate can include first-render warmup, transfer and storage delays.

For speed and arrival decisions, compare `keep` and `predicted` against the required `margin`. Repeated identical outcomes are suppressed. Helper and worker loss events identify other causes. Compare the batch summaries through the end of the job with the prediction. A changed assignment alone does not establish a performance improvement.

## Super Smart comparison

Run the loopback benchmark from the source directory. Use a disposable checkout of the verified release for the regular Smart baseline and the candidate checkout for Super Smart. If the baseline checkout lacks the harness, supply its absolute path from the candidate while leaving the baseline checkout as the working directory. Alternate modes and avoid running other renders during a timed comparison.

```sh
PYTHONPATH=.:tests python3.12 tests/fixtures/smart-trace-bench.py super clustered 3
```

Repeat with `uniform`, `alternating` and `hidden` in each mode. The `hidden` trace has 1,449 frames and a costly section at 362–437. The harness changes the worker identities associated with each speed in the second trial. It verifies all generated output bytes and reports wall time through manager completion, first pass time, claim waits by worker, scene launches and boundary replans. These are synthetic render delays with real manager dispatch and publication. Run the same comparison on physically unequal Blender workers with matched cache conditions for production acceptance.

For the Phase 2 comparison, use `paired` in place of `super` and set repeats to `7`. Each pair shares the same injected worker speeds and alternates the order of the two modes across pairs. Use the same candidate source for both modes to isolate the effect of the toggle.

Save each trace's JSON lines in execution order. Combine exactly one complete run per trace, then run `python3.12 tests/fixtures/smart-trace-summary.py < matrix.jsonl`. The summary checks the four trace lengths, seven pairs, mode order and matching sequence digests. It exits unsuccessfully for incomplete evidence or a missed target. Compare median wall times including setup and delivery. Use a 10% improvement target for clustered work and a 5% regression ceiling for the other three traces. Preserve earlier results separately when tuning.

The benchmark's `workloads` list records each production allocation's pattern, calibrated worker count and frame counts. Inspect it alongside the launch and interruption counts. On the dashboard, open a measured job in a long queue, inspect the peak and both ends of the range, zoom, and verify that the worker colors, selected frame and forecast survive refresh. Check slider overflow at 320, 390 and 1280 CSS pixels.
# Mounted SMB publication

The optional macOS source workflow uses `smbprotocol` in the manager's Python environment. Set `QUEUETIE_SMB_PUBLICATION` to a JSON object with `mount`, `server`, `share` and `account`. Map the root of the mounted share to the same SMB share and use the exact account label from its SMB Internet Password entry in Keychain. The manager requests that entry and requires SMB signing. Keep the same mapping available until pending publications have recovered.

With an isolated queue, set `QUEUETIE_TEST_DELIVERY_PARENT` to a writable test directory on that mount. Run `PYTHONPATH=tests python3 -m unittest test_delivery_review` with the optional client available in the active environment. The test publishes a frame, introduces a destination collision, then kills the manager after the server rename and before the queue commits. It checks the recovered frame bytes, modification time and acceptance.

## Preview render jobs

Run `PYTHONPATH=tests:. python3.12 -m unittest test_preview -v`, the routine Python
suite, `node --test tests/dashboard-workers.test.cjs`, and the dashboard inline
JavaScript syntax check. Fixtures use disposable queues and destinations. Check
concurrent folder reservations, file prefixes, malformed quality, legacy worker
exclusion, source-job preservation, saved presets, restart stability and separate
production promotion.

On Blender 4.5 and the current installed version, render scratch Cycles and Eevee
scenes through local single, local batch, paired single and paired batch paths.
Compare dimensions and samples for relative, fixed and mixed settings, a saved
resolution percentage below 100, adaptive Cycles and per-view-layer overrides.
Compare the source snapshot bytes before and after rendering. Include File Output
nodes and confirm their original destinations remain untouched. Promote a preview
and verify original quality and destination without reusing draft frames. Repeat
restart, worker loss and stale-upload checks during previews, comparing existing
frame bytes and timestamps.

In the dashboard, open Job details → Job actions → Queue preview. Exercise preset
selection, mixed settings, creation/update/deletion, range validation, queuing,
and promotion. Check queue switching with an open draft and concurrent preset
edits, keyboard/Escape/focus return, desktop/mobile, both themes, and 200% zoom.
In Blender verify registration, preset loading, adjustment and shared save,
submission, missing-output errors and old-manager guidance.

The reproducible real-adapter smoke command is
`python3.12 tests/fixtures/preview-blender-smoke.py /path/to/Blender`. It creates
its own scenes and verifies actual in-memory sample limits, per-layer Cycles
settings, output dimensions and unchanged source bytes for both engines and
single/batch commands.

## Manual completion and finished-job cleanup

Run `PYTHONPATH=tests:. python3.12 -m unittest test_queue_storage test_delivery_review test_farm.FarmTest.test_finished_dates_preserve_manual_completion_and_partial_frames test_farm.FarmTest.test_manual_finish_archives_unverified_deliveries_and_rechecks_inputs test_farm.FarmTest.test_archive_automatically_includes_finished_queue_only_jobs test_farm.FarmTest.test_archive_bulk_skips_queue_only_and_changed_deliveries test_farm.FarmTest.test_archive_manager_restart_restores_uncommitted_inputs_and_retires_committed_inputs -v`.

The fixtures exercise missing/changed/offline/checksum-less deliveries, direct passes and queue-only frames after manual completion, unchanged bytes and timestamps, background review cancellation, automatic policy age, disabled scheduling, idempotent legacy migration and changed project inputs after preview. Ready to review delivery protection remains covered separately. Run the routine reliability suite, dashboard unit tests and desktop/mobile isolation check. Before closing acceptance, repeat on native Windows/Linux and real network storage, including file identity and ownership protection during publication and cleanup.

## Runtime package layout regression

Run `PYTHONPATH=tests:. python3.12 -m unittest test_studio_update test_desktop_update -v`
with loopback access. Verify canonical packages with the frozen native 0.6.5
reader, complete old embedded packages with the new reader, and rejection of
partial layouts, unexpected paths, mismatched schemas and invalid digests. The
supervisor check must start from native source independently of the update ZIP;
check rollback, installation, restart and preserved frame bytes/timestamps.
Repeat the exact final archive under the previous native supervisor before release.
Native Windows update clicks remain an explicit platform acceptance item.


## Worker dashboard under a locked writer

Run `PYTHONPATH=tests:. python3.12 -m unittest test_notifications test_reliability_review.ReliabilityTest.test_worker_dashboard_reads_survive_locked_notification_writer -v`.
The disposable manager fixture holds a SQLite writer while repeatedly reading
workers and notifications, then checks health and background presence recovery.
The unmodified 0.6.6 manager times out in the worker-list request. Unchanged
presence must not open a write transaction. Repeat on the affected Windows host
with normal paired-worker polling; this fixture does not establish the source
of every long-running writer on production storage.


## Desktop startup ownership

Run `python3.12 tests/test_manager_startup.py -v` on macOS, Windows and Linux.
Fixtures bind only loopback and use disposable lock directories. They verify
HTTP-503 liveness, rejection of unrelated responses, two contenders, delayed
binding, owner exit, bounded refusal and lock reuse after forced owner death.
Run `tests/test_desktop_update.py` to retain strict candidate-readiness and
rollback gates. Windows installer CI's `--startup-check` also opens foreground
and background duplicate native apps while the original is hidden in the tray,
checks that its process is unchanged and the window reopens, then stops it.
On the affected native host, repeat rapid launches while idle, rendering, after
sleep, and during an update. Verify one owner, preserved output bytes/timestamps,
unchanged pairing and no orphan renderer. A locked queue is never reset.


## Submission during cleanup inventory

Run `PYTHONPATH=tests:. python3.12 -m unittest test_reliability_review.ReliabilityTest.test_submission_and_settings_do_not_wait_for_cleanup_inventory test_upload_policy test_connections.ConnectionFarmTest.test_streamed_scene_submission_through_paired_workstation -v`.
The fixtures hold inventory open while reading settings and enqueueing, reject
an inventory plan after another connection commits, and stream a multi-megabyte
scene through a paired workstation. Compare previous output bytes/timestamps.
Run the cleanup preview, interrupted-cleanup and stale-publication farm checks.
Run `tests/fixtures/blender-asset-preflight.py` in factory background Blender;
it exercises Test/Full/Preview operator preflight and timeout boundaries using
synthetic endpoints and in-memory online-access preference only.

## Cycles device acceptance

Run the following on the Windows render machine with a supported GPU and Blender on PATH. The test creates temporary scenes and images. It checks the Cycles path-tracing report for single frames and two-frame batches with CPU, GPU and untouched settings, both with and without a temporary switch.

```powershell
$env:QUEUETIE_TEST_GPU_BLENDER = (Get-Command blender.exe).Source
py -3.12 tests/test_render_devices.py -v
```

Repeat with CPU and GPU both enabled in a disposable Blender profile. Verify GPU-only sampling for GPU and Auto and check that preferences are unchanged. Record the Blender version, backend, driver, worker and actual path-tracing device. Confirm that CPU preparation or denoising never counts as CPU sampling.

Use a disposable manager and two updated workers. Simulate an unavailable device before starting a batch. Verify the warning names the worker and device, compatible workers continue, and unrelated CPU jobs can finish. Remove the last eligible GPU and restart the manager. Confirm waiting survives without duplicate alerts. Try **Continue on CPU**, restore GPU availability during a frame and check that only new frames return to GPU after detection. Repeat with the classes reversed and simulate a second outage. Verify published bytes, stale upload rejection, worker targets, and temporary consent expiration.
