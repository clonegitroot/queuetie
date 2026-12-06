-- Schema from the 0.2.6 portable manager.
CREATE TABLE jobs (
    id TEXT PRIMARY KEY, name TEXT, start INTEGER, end INTEGER, state TEXT, error TEXT,
    mode TEXT NOT NULL DEFAULT 'full', priority INTEGER NOT NULL DEFAULT 0,
    queue_position INTEGER, frame_step INTEGER NOT NULL DEFAULT 1,
    batch_size INTEGER NOT NULL DEFAULT 1, worker_target TEXT NOT NULL DEFAULT '',
    next_worker TEXT, source_job_id TEXT NOT NULL DEFAULT '',
    output_format TEXT NOT NULL DEFAULT 'PNG', blender_version TEXT NOT NULL DEFAULT ''
);
CREATE TABLE render_settings (
    id INTEGER PRIMARY KEY, batch_size INTEGER NOT NULL,
    asset_mappings TEXT NOT NULL DEFAULT '[]', renderer_id TEXT NOT NULL DEFAULT '',
    scratch_days INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE attempts (
    id TEXT PRIMARY KEY, job_id TEXT NOT NULL, frames TEXT NOT NULL,
    executor TEXT NOT NULL, state TEXT NOT NULL, started REAL NOT NULL
);
CREATE TABLE activity (actor TEXT, route TEXT, job_id TEXT, occurred REAL);
CREATE TABLE worker_tokens (hash TEXT PRIMARY KEY, worker_id TEXT, expires REAL, revoked INTEGER);
CREATE TABLE worker_settings (
    id TEXT PRIMARY KEY, pool TEXT NOT NULL, draining INTEGER NOT NULL, alias TEXT NOT NULL DEFAULT ''
);
CREATE TABLE frame_measurements (
    job_id TEXT NOT NULL, frame INTEGER NOT NULL, worker TEXT NOT NULL, version TEXT NOT NULL,
    device TEXT NOT NULL, seconds REAL NOT NULL, PRIMARY KEY (job_id, frame)
);
