# 008 · Queue cleanup

The manager uses one eligibility check for automatic cleanup, manual previews and storage estimates. It handles recognized files in expired render work folders and old, unpinned files in the managed asset store. It keeps logs, nested work files, unknown files, shared assets and published output. Existing whole-job retention stays separate.

Automatic cleanup uses separate age limits for scratch and unused assets. New queues default to seven days for each. Existing queues preserve their scratch limit and begin with scheduled asset cleanup off. The manager adds `asset_cleanup_days` with a zero default to existing databases under schema 4. Older managers ignore the setting. Use the existing stopped queue backup workflow before switching versions. Removed temporary files require a backup to recover.

Manual cleanup accepts an age and category independent of saved settings. When applying, the manager recomputes eligibility under its SQLite writer lock and the locks used for uploads and asset ingestion. A per-process token represents the exact preview. Changed candidates or a restart require a new preview. Each unlink checks file identity again. Unlinks are independent so the next run can safely continue after a crash. Existing scratch API callers retain their endpoint. A temporary cleanup call leaves recurring settings intact.

The estimate counts allocated bytes where available and marks file-length estimates. Shared or uncertain files remain protected. Disk free space may change independently while cleanup runs.
