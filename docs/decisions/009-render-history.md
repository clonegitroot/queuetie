# 009 · Persistent render history

The manager stores one compact Analytics record per rendered job. The record holds the job name, render mode, available dates, frame counts, timings and per-worker sums. It has no project files, media, asset lists, output paths or renderer logs. Analytics is available to queue administrators and follows the selected queue.

The manager saves completion history in the same SQLite transaction as the job completion. The existing job deletion path saves missing history before removing operational records and keeps any saved summary. Restarting or repeating migration cannot duplicate the record. The summary table has no foreign key to live jobs. An older runtime can open the same schema and ignores this table. It cannot capture new Analytics history for jobs it deletes.

Frame totals count distinct published or measured frames per job. Verified frames retained by a requeue count as reused unless the replacement job rendered them again. Older completed frames without evidence of origin are unclassified. Combined worker time sums measured frame durations across workers, grouped by the recorded worker name. Elapsed time spans render start to completion and can include pauses or delivery.

Startup backfills surviving completed jobs from existing records. It cannot recover jobs already deleted by an older manager. Missing dates and timings are shown as unavailable. Monthly and recent reports use UTC and the recorded completion date, falling back to an explicit acceptance date when available. Jobs with no reliable date contribute to all-time totals only.
