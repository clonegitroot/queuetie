# queuetie reliability audit · 22 December 2026

The running local manager reported 0.6.1 through GET /update-version. The app bundle in /Applications reported 0.3.2 and this workspace's updates.py reported 0.4.14. Confirm the executable path and runtime version before shipping any fix. The historical incident build cannot be established from the screenshot.

Tests ran on macOS 27.3 arm64 with Python 3.14 and disposable queues from isolated Git archives. Source locations below refer to 0.6.1 revision f6254a05. The release comparison used tags v0.4.17, v0.5.0 and v0.6.0. No production queue mutations or product changes.

## Online update path on the Mac

The local updater's active and installed markers both confirm 0.6.1. Online updates replace the runtime separately from the 0.3.2 application bundle. The active runtime's lan.py and thumbnails.py match the audited release byte for byte.

The installed desktop_update.py accepts the expected version alone at line 69. The 0.6.1 installer also checks /health before accepting a candidate. An online upgrade can therefore miss a scheduler readiness failure on this installation. The health check itself does not verify worker reconnection. Test both launchers with an unhealthy candidate and with a connected worker across an online upgrade. Verify rollback and subsequent job pickup separately. The original outage remains unattributed.

## P1 · Accept render can approve a changed delivery

Reproduced on 0.6.1. Submit two synthetic frames to an external local destination. Pause the acceptance check at entry to frame 2, replace frame 1 with changed bytes, then continue. The HTTP action returned success and the job became Finished. The manager checks each file's identity before and after hashing it, then advances to the next file. An earlier file can change before the state transition. See queuetie.py lines 229–249 and 5708–5719.

Keep checksum verification. Capture the output references, identities and expected digests for the reviewed generation. Recheck the whole set and job generation immediately before committing. Reject changes with a frame-specific explanation. Include replaced, missing and redirected outputs in regression tests. External writers can still change files after verification.

## P1 · A temporary writer lock can fail a render and block Retry

Using DispatchRecovery.hold_stage, pause after staging a frame, acquire BEGIN IMMEDIATE on a second SQLite connection, release staging, hold the writer for 6.3 seconds and roll back. The job entered Failed with “database is locked” and the staged file remained. Health returned 200 after the lock cleared. This happened twice.

In the second trial, hold another writer during Resume. The five-second test client timed out and the job remained Failed. After releasing the writer, Retry completed the job in both trials. The next job completed and the original remained Complete after restart. These results reproduce the symptom under contention. They do not identify the original writer, prove a scheduler crash or establish that a reboot was necessary.

The publication transaction starts at queuetie.py:1240. The execution handler at 3097 treats SQLite errors as job failures. The separate retry loop at 3100 protects finalization only. Retry transient busy/locked errors at the safe transaction boundary with backoff and cancellation. Revalidate grants and receipts before installing anything. Test forced contention, paused and revoked grants, duplicate uploads, interleaved jobs and restart. Require unchanged published bytes, no stale publication and recovery without manual retry.

## P1 · A partial manager response terminates worker polling

Send a loopback /claim HTTP 200 response declaring 500 bytes, send nine bytes of JSON, then close. The real worker_loop raised IncompleteRead after one request and exited. The claim handler at lan.py:901–918 omits HTTPException. The workstation thread at queuetie.py:2642–2653 also lets this exception escape. This is a plausible disconnect during an update. The original outage remains unattributed.

Handle interrupted reads as transient failures. Discard partial assignments, back off and reconnect using the saved identity. Retain the existing checks for rejection and certificate trust. Test service upgrades, interrupted claims and recovery with a fresh job, independently restarting each side. The existing secure restart and deferred upload test passed.

## P2 · Acceptance time scales with every delivered byte

One local HTTP Accept render request per build, timed through the response. A disposable completed job was expanded to 1,300 frame references, each pointing to the same valid 80,010,173-byte synthetic PNG with a matching digest. This models 104 GB of logical checks on a warm filesystem, not 104 GB of distinct disk reads. The fixture isolates verification from Blender render time and browser refresh. Treat small timing differences as noise.

| Version | Seconds | Check |
|---|---:|---|
| 0.4.17 | 0.030 | Output present |
| 0.5.0 | 36.577 | Full digest |
| 0.6.0 | 36.167 | Full digest |
| 0.6.1 | 36.407 | Full digest |

With 107-byte PNGs the same 0.6.1 request took 0.076 seconds. A separate one-frame job submitted during the large check completed in 0.96 seconds while acceptance was still pending. Acceptance hashes before its state write. This test found no global scheduling stall during hashing. See 0.4.17 queuetie.py:4730 and 0.6.1 queuetie.py:5712.

Return a verification operation promptly and expose progress, cancellation and errors. Coalesce duplicate requests. Keep the job in Review until verification succeeds. Time first feedback, verification, commit and visible refresh separately on distinct real-sized files with simultaneous uploads. Measure pause and resume independently.

## P2 · Windows exit remains unverified

A loopback manager held an idle claim for eight seconds. After shutdown was requested, the Python worker loop remained alive at six seconds and returned at 8.006 seconds. The claim timeout is 15 seconds (lan.py:879). The desktop worker thread is a daemon with a three-second join (queuetie.py:2837). The Windows launcher waits six seconds after requesting shutdown and ignores tray Quit while busy or copying (packaging/windows/Workstation.cs:201, 497–520). A stalled loop alone does not establish that the process hangs.

Exercise the installed Windows tray app during idle, rendering, uploading, disconnection and update. Record the stop response, process tree, port release, preserved uploads and relaunch. Check both the launcher and standalone worker. Make pending shutdown visible and ensure cancellation interrupts blocked work safely. The Windows launcher, lan.py and thumbnails.py were byte-identical across the four revisions.

## P2 · On-demand previews

Dashboard strips use lazy /thumbs requests. Clicking opens /files, which reads the full PNG into memory. The handler prefers a queue PNG and falls back to the .output destination. See dashboard.html:3131, 4337 and queuetie.py:4804–4832. The cache holds at most 192 previews or 32 MiB. A single lock covers conversion and cache hits (thumbnails.py:34–64).

On the synthetic PNG, Blender generated a 320-pixel preview in 0.778 seconds. A repeat took 0.00015 seconds. The repetitive test pattern produced a small 3,517-byte thumbnail. Actual preview sizes and conversion times will vary. Conversion was separate from the acceptance test.

Keep generation on demand. Check browser requests for unseen frames and test eviction, parallel cold requests and warm hits behind a slow conversion. Prefer per-image deduplication with bounded conversion concurrency. Resolve explicitly requested full PNGs from verified final destinations for externally delivered jobs. Protect queue-only originals, recovery data and pending uploads. Verify stale cache invalidation when a file changes.

## Stabilization order and coverage

1. Add permanent reproductions for changed deliveries, transient writer contention and interrupted claims. Address these independently and verify output integrity after each change.
2. Verify update and shutdown on installed Windows and Mac machines. Require successful reconnect and fresh work without reboot. Record exact package and runtime versions before and after.
3. Make acceptance progress visible, measure other job actions and profile on-demand previews under concurrent load. Repeat with distinct local PNGs and a long-running mixed queue.

On 0.6.1, 14 checks passed and one SMB-only test skipped across test_dispatch_recovery, test_delivery_review, test_thumbnails and the FarmTest secure restart/deferred upload and single-frame restart/replay cases. The new probes were temporary audit experiments. Native Windows, a real installer update, sustained distinct-file load, dashboard paint timing and the original incident remain unverified. No migration or release is required for this report.
