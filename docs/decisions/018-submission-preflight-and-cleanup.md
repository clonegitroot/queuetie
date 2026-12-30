# 018 — Keep submission preflight separate from cleanup inventory

Status: Implemented candidate; actual affected-host verification open.
Supersedes decision 008's locking sequence, preserving its deletion safeguards.

## Evidence

The Mac workstation log contains successful version checks and summary settings
reads, but no job-upload or upload-check requests for failed submissions. A live
read-only comparison returned `/render-settings?summary=1` in about 0.08 seconds
while `/render-settings` exceeded four seconds. The full route enumerates old
output-reference files through `cleanup_plan`; the add-on waits on it before
upload admission. The Windows host uses scratch/asset cleanup enabled, and its
local add-on also fails. The generic add-on interruption message did not
separate a preflight failure from an unknown upload result.

The existing automatic cleanup also takes the SQLite writer, upload admission
and asset-store locks before doing that filesystem inventory. A blocked-inventory
fixture reproduces stalled submission/startup. Earlier production database-lock
logs establish contention, but do not identify their precise writer owner.

## Decision and compatibility

The add-on requests summary policy. Both full and summary settings routes return
without filesystem inventory, so existing add-ons also benefit from the host
update. The legacy full settings `reclaimable_bytes` is the latest background
storage estimate or null when unknown; callers requiring an estimate use the
existing `/storage-usage` background service. Current dashboard settings already
use the summary route. Schema, job/worker protocol, paths and pairing stay intact.

Cleanup inventories without holding the SQLite writer or upload admission locks.
Before unlinking, it acquires the original upload/store locks and a writer, and
compares the same connection's `PRAGMA data_version` against the pre-scan value.
A changed queue or active upload invalidates the plan conservatively. Deletions
use batches of at most 32, repeat that fence for each batch, and retain every
existing per-file identity, link and directory check. Automatic cleanup retries
invalidated inventory; manual confirmation requires a fresh preview if nothing
was removed. A partial batch result reports skipped changed items. Published
outputs, receipt recovery and asset pin rules remain unchanged.

The add-on tracks whether the upload request was started. A timeout before that
point says no scene was uploaded; an interrupted POST keeps the existing
check-the-queue guidance. Mutations are never automatically replayed.

No destructive recovery or live queue writes were used in diagnosis. The only
installed change is a backed-up one-line Mac add-on summary request. Restart
Blender to load it; the final package also contains the host compatibility fix.

Automatic cleanup is deferred while the manager is held drained for upgrade
acceptance. This keeps strict readiness checks independent of slow maintenance;
inventory starts after the supervisor resumes dispatch.
