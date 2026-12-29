# 010 · Job archiving and delivery protection

Finished-job cleanup eligibility is superseded by [015](015-finished-job-cleanup.md). Verified acceptance and publication protection remain separate.


The manager archives individual jobs or a verified selection of up to 50 jobs. Jobs whose rendered frames are inside the active queue are marked Queue only and are skipped. The Queue only filter shows affected jobs in the dashboard. Missing destinations, changed files, missing checksums, active work and unresolved publication block archiving. Jobs that allowed direct Blender File Output nodes remain protected because the manager cannot verify every extra pass.

Verification checks every expected frame against its recorded SHA-256 checksum and resolves its destination outside the queue. The manager hashes on a background thread, then rechecks identities, paths, output overlaps and queue ownership under the writer and asset locks. An approved manual preview is valid only for the same verified jobs and inputs. Changed jobs in a bulk run are skipped independently.

Archiving retains the job row, delivery references, frames, previews, logs and Analytics history. The manager moves the saved project and snapshot inputs to a recovery directory before committing the archive flag. Startup restores inputs for an uncommitted archive and retires inputs for a committed archive. After commit, the manager releases only matching managed cache files with no remaining links from other jobs. A restart can leave an unused cache file for ordinary storage cleanup.

New queues schedule archiving 30 days after explicit acceptance. Existing queues retain the previous setting for review and suspend the legacy deletion timer. An administrator chooses a new archive period or turns it off. The new schedule must be in effect for the chosen interval before it can run.

Schema 4 gains additive archive fields. Older managers ignore those fields and may still honor the old timer in `job-retention.json`. To roll back, restore a stopped pre-upgrade queue copy and its matching manager. Review or disable any legacy deletion policy on that restored copy before starting it. Preserve the upgraded queue separately to reconcile later work. Archived projects require the original source or a pre-archive backup to render again.
