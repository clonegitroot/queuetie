# 012 · Idle backup scheduling and rotation

The queue host dashboard offers an opt-in backup schedule. It defaults to a seven-day interval and keeps three scheduled copies. The destination must be an existing folder outside the active queue. The manager records its identity so a missing mount or a different directory at the same path cannot receive a scheduled backup.

A due backup waits for rendering, transfers and publication recovery to settle. The manager rechecks those conditions before copying. The next interval starts when the verified copy succeeds. Missed intervals produce one backup at the next idle opportunity. The due time and catalog entry survive restart. If a copy was published just before an interruption, the manager verifies and records that copy before trying a new one.

Rotation follows verification of the replacement and operates on registered scheduled copies. The manager checks the recorded folder identity and file inventory and acquires the old copy's lock before retiring it. Missing, changed, and in-use copies are skipped. A copy moved aside during an interrupted rotation stays available for inspection at the recovery path reported in the catalog.

Schedule settings and scheduled backup metadata are additive under schema 4. Managed restores start with scheduled backups off and an empty catalog. If a stopped copy carries an enabled schedule, the manager pauses it when it detects the different queue folder. Re-enabling a copied queue's schedule only grants rotation over backups made by that queue folder. Manual copies retain their existing behavior. Older managers ignore the new metadata.
