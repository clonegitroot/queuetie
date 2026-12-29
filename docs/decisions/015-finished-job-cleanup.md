# 015 · Manual completion and cleanup of finished jobs

Approved behavior: operators may mark Ready to review jobs Finished without verifying delivery. Every Finished job is eligible for manual archiving and the configured automatic archive schedule, including old and manually finished jobs, queue-only frames, missing or changed external deliveries, missing checksums, and direct Blender passes. This supersedes the Finished-job delivery and acceptance gates in records 007 and 010. Ready to review jobs retain their verified archive path until explicitly marked Finished.

The manager reuses the finish transition and revokes unpublished grants. Verified acceptance remains a separate action; manual completion does not set accepted_at. A concurrent delivery review is cancelled and cannot change the completed state. The dashboard describes cleanup eligibility in the confirmation and the schedule in Settings.

Archive preview and commit skip delivery checks for Finished jobs. They still compare project input identities, output overlaps and state under the writer and asset locks, and protect active work, pending publication, upload reservations and shared assets. Archiving releases only the existing saved project and managed snapshot inputs. It keeps queue frames, external output, references, previews, logs and Analytics history. Publication fencing and archive crash recovery remain unchanged.

## Migration and rollback

Schema 4 gains an additive nullable jobs.cleanup_finished_at field, independent of delivery evidence. New manual and verified finishes record their cleanup age in the same state transaction. On first migration, existing Finished jobs inherit accepted_at, the latest Marked finished activity time, or archived_at. Jobs with no known completion date receive the migration time. Repeated startup preserves these values. Unknown dates remain unknown in the historical finished_at projection.

Automatic selection and its final age check use cleanup_finished_at and the existing archive_policy_since and interval. A disabled or unset schedule remains disabled; no schedule is enabled by migration. Existing known dates are honored and may already satisfy an enabled policy. Unknown legacy dates receive a full configured interval from migration.

Older managers ignore the new column and retain their prior cleanup rules. Do not mix managers against the same queue. For rollback, stop the manager and restore a pre-change queue backup with the matching runtime, reviewing legacy retention settings first. Preserve the upgraded queue separately. Archived project inputs require the original source or a backup to render again.

## Validation

Use disposable queues to cover unavailable, deleted, changed and checksum-less output, queue-only frames, direct passes, project changes after preview, retained bytes and timestamps, shared assets, concurrent review and restart. Keep the candidate acceptance open until applicable native Windows/Linux and real network storage checks pass. See Progress for current evidence.
