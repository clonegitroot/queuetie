"""SQLite schema and durable render task/attempt records for the manager."""

from contextlib import contextmanager
import json
import sqlite3
from time import time
from uuid import uuid4


SCHEMA_VERSION = 4


@contextmanager
def database(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            yield connection
    finally:
        connection.close()


def migrate(db, renderer_id, *, allow_untagged_jobs=True):
    """Upgrade a supported queue atomically. Use a fresh connection."""
    db.execute("BEGIN IMMEDIATE")
    from notifications import initialize
    initialize(db)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if not 0 <= version <= SCHEMA_VERSION:
        raise RuntimeError(f"Unsupported queue schema version {version}. Use a compatible manager.")
    if version == 0:
        migrate_unversioned(db)
    if version == 2:
        db.execute("ALTER TABLE frame_grants RENAME TO single_frame_grants")
    if version < 3:
        db.execute("""CREATE TABLE frame_grants (
            job_id TEXT NOT NULL REFERENCES jobs(id), frame INTEGER NOT NULL,
            attempt_id TEXT NOT NULL REFERENCES attempts(id),
            state TEXT NOT NULL, worker TEXT NOT NULL DEFAULT '', expires REAL, receipt TEXT,
            PRIMARY KEY (job_id, frame)
        )""")
        db.execute("CREATE INDEX frame_grants_attempt ON frame_grants(attempt_id)")
        add_columns(db, "jobs", (("retry_count", "INTEGER NOT NULL DEFAULT 0"),
                                 ("retry_at", "REAL NOT NULL DEFAULT 0")))
        if version == 2:
            db.execute("""INSERT INTO frame_grants (job_id, frame, attempt_id, state, worker, expires)
                          SELECT job_id, frame, attempt_id, state, worker, expires FROM single_frame_grants""")
            db.execute("DROP TABLE single_frame_grants")
    if version < 4:
        db.execute("CREATE TABLE team_settings (id INTEGER PRIMARY KEY CHECK(id = 1), port INTEGER NOT NULL)")
        db.execute("""CREATE TABLE team_members (
            id TEXT PRIMARY KEY, credential_hash TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL, role TEXT NOT NULL, joined REAL NOT NULL
        )""")
    db.execute("""CREATE INDEX IF NOT EXISTS running_manager_attempts ON attempts(job_id)
                  WHERE state='Running' AND executor='Manager'""")
    add_columns(db, "jobs", (("accepted_at", "REAL"), ("allow_file_outputs", "INTEGER NOT NULL DEFAULT 0")))
    add_columns(db, "jobs", (("render_started_at", "REAL"), ("render_ended_at", "REAL")))
    add_columns(db, "render_settings", (("queue_name", "TEXT NOT NULL DEFAULT ''"),))
    add_columns(db, "jobs", (
        ("super_smart", "INTEGER NOT NULL DEFAULT 0"),
        ("sample_plan", "TEXT"),
        ("sample_budget", "INTEGER"),
        ("calibration_frames", "TEXT"),
    ))
    add_columns(db, "render_settings", (("super_smart", "INTEGER NOT NULL DEFAULT 0"),))
    db.execute("""CREATE TABLE IF NOT EXISTS frame_forecasts (
        job_id TEXT NOT NULL, frame INTEGER NOT NULL, seconds REAL NOT NULL,
        PRIMARY KEY (job_id, frame)
    )""")
    saved_renderer = db.execute("SELECT renderer_id FROM render_settings WHERE id = 1").fetchone()[0]
    if saved_renderer and saved_renderer != renderer_id:
        raise RuntimeError("This queue uses a different renderer module. Select another queue folder.")
    if not saved_renderer:
        if not allow_untagged_jobs and db.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
            raise RuntimeError("Select a separate queue for this renderer. This queue already contains untagged jobs.")
        db.execute("UPDATE render_settings SET renderer_id = ? WHERE id = 1", (renderer_id,))
    if version != SCHEMA_VERSION:
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def add_columns(db, table, columns):
    existing = {column["name"] for column in db.execute(f"PRAGMA table_info({table})")}
    for name, declaration in columns:
        if name not in existing:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")


def migrate_unversioned(db):
    db.execute("""CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY, name TEXT, start INTEGER, end INTEGER, state TEXT, error TEXT,
        mode TEXT NOT NULL DEFAULT 'full'
    )""")
    # Keep ALTER TABLE defaults for queues that predate each setting, including 0.2.0.
    add_columns(db, "jobs", (
        ("mode", "TEXT NOT NULL DEFAULT 'full'"),
        ("priority", "INTEGER NOT NULL DEFAULT 0"),
        ("queue_position", "INTEGER"),
        ("frame_step", "INTEGER NOT NULL DEFAULT 1"),
        ("batch_size", "INTEGER NOT NULL DEFAULT 1"),
        ("worker_target", "TEXT NOT NULL DEFAULT ''"),
        ("next_worker", "TEXT"),
        ("source_job_id", "TEXT NOT NULL DEFAULT ''"),
        ("output_format", "TEXT NOT NULL DEFAULT 'PNG'"),
        ("blender_version", "TEXT NOT NULL DEFAULT ''"),
    ))
    db.execute("CREATE TABLE IF NOT EXISTS render_settings (id INTEGER PRIMARY KEY, batch_size INTEGER NOT NULL)")
    db.execute("INSERT OR IGNORE INTO render_settings (id, batch_size) VALUES (1, 1)")
    add_columns(db, "render_settings", (
        ("asset_mappings", "TEXT NOT NULL DEFAULT '[]'"),
        ("renderer_id", "TEXT NOT NULL DEFAULT ''"),
        ("scratch_days", "INTEGER NOT NULL DEFAULT 0"),
    ))
    db.execute("CREATE TABLE IF NOT EXISTS activity (actor TEXT, route TEXT, job_id TEXT, occurred REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS worker_tokens (hash TEXT PRIMARY KEY, worker_id TEXT, expires REAL, revoked INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS worker_settings (id TEXT PRIMARY KEY, pool TEXT NOT NULL, draining INTEGER NOT NULL)")
    add_columns(db, "worker_settings", (("alias", "TEXT NOT NULL DEFAULT ''"),))
    db.execute("""CREATE TABLE IF NOT EXISTS frame_measurements (
        job_id TEXT NOT NULL, frame INTEGER NOT NULL, worker TEXT NOT NULL, version TEXT NOT NULL,
        device TEXT NOT NULL, seconds REAL NOT NULL, PRIMARY KEY (job_id, frame)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS render_tasks (
        id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), frames TEXT NOT NULL,
        UNIQUE (job_id, frames)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS attempts (
        id TEXT PRIMARY KEY, job_id TEXT NOT NULL, frames TEXT NOT NULL,
        executor TEXT NOT NULL, state TEXT NOT NULL, started REAL NOT NULL
    )""")
    add_columns(db, "attempts", (("task_id", "INTEGER REFERENCES render_tasks(id)"),))

    # Legacy attempts recorded the executed subset, which may differ from the original plan.
    db.execute("""
        INSERT INTO render_tasks (job_id, frames)
        SELECT DISTINCT attempts.job_id, attempts.frames FROM attempts JOIN jobs ON jobs.id = attempts.job_id
        ON CONFLICT (job_id, frames) DO NOTHING
    """)
    db.execute("""
        UPDATE attempts SET task_id = (SELECT id FROM render_tasks
                                       WHERE job_id = attempts.job_id AND frames = attempts.frames)
        WHERE task_id IS NULL
    """)


def begin_attempt(db, job_id, frames, executor, *, planned_frames=None, task_id=None):
    if task_id is None:
        plan = json.dumps(frames if planned_frames is None else planned_frames)
        db.execute("""
            INSERT INTO render_tasks (job_id, frames) VALUES (?, ?)
            ON CONFLICT (job_id, frames) DO NOTHING
        """, (job_id, plan))
        task_id = db.execute(
            "SELECT id FROM render_tasks WHERE job_id = ? AND frames = ?", (job_id, plan)
        ).fetchone()[0]
    identifier = uuid4().hex
    inserted = db.execute("""
        INSERT INTO attempts (id, job_id, frames, executor, state, started, task_id)
        SELECT ?, job_id, ?, ?, 'Running', ?, id FROM render_tasks WHERE id = ? AND job_id = ?
    """, (identifier, json.dumps(frames), executor, time(), task_id, job_id))
    if not inserted.rowcount:
        raise ValueError("Render task does not belong to this job")
    return identifier, task_id


def finish_attempt(db, identifier, state):
    db.execute("UPDATE attempts SET state = ? WHERE id = ? AND state = 'Running'", (state, identifier))


def issue_frame_grants(db, job_id, frames, remote, planned_frames=None):
    db.execute("""UPDATE attempts SET state = 'Interrupted' WHERE state = 'Running' AND id IN (
                     SELECT attempt_id FROM frame_grants WHERE job_id = ?
                     AND frame IN (SELECT value FROM json_each(?)))""", (job_id, json.dumps(frames)))
    attempt, _ = begin_attempt(db, job_id, frames, "LAN" if remote else "Manager", planned_frames=planned_frames)
    db.executemany("""
        INSERT INTO frame_grants (job_id, frame, attempt_id, state) VALUES (?, ?, ?, ?)
        ON CONFLICT (job_id, frame) DO UPDATE SET
            attempt_id = excluded.attempt_id, state = excluded.state, worker = '', expires = NULL, receipt = NULL
    """, ((job_id, frame, attempt, "Offered" if remote else "Local") for frame in frames))
    return attempt


def update_frame_lease(db, attempt, worker, action, now, duration, frame=None, receipt=None):
    conditions = {
        "claim": ("state = 'Leased', worker = :worker, expires = :expires", "state = 'Offered'"),
        "renew": ("expires = :expires", "state = 'Leased' AND worker = :worker AND expires > :now"),
        "receive": ("state = 'Received', receipt = :receipt",
                    "frame = :frame AND state = 'Leased' AND worker = :worker AND expires > :now"),
    }
    changes, prior = conditions[action]
    return db.execute(f"""
        UPDATE frame_grants SET {changes}
        WHERE attempt_id = :attempt AND {prior}
          AND EXISTS (SELECT 1 FROM jobs WHERE id = frame_grants.job_id AND state = 'Rendering')
          AND EXISTS (SELECT 1 FROM attempts WHERE id = :attempt AND state = 'Running')
    """, dict(attempt=attempt, worker=worker, now=now, expires=now + duration, frame=frame,
              receipt=json.dumps(receipt) if receipt is not None else None)).rowcount > 0


def receive_local_frame(db, attempt, frame, receipt):
    return db.execute("""
        UPDATE frame_grants SET state = 'Received', receipt = ?
        WHERE attempt_id = ? AND frame = ? AND state = 'Local'
          AND EXISTS (SELECT 1 FROM jobs WHERE id = frame_grants.job_id AND state = 'Rendering')
          AND EXISTS (SELECT 1 FROM attempts WHERE id = frame_grants.attempt_id AND state = 'Running')
    """, (json.dumps(receipt), attempt, frame)).rowcount == 1


def received_frames(db, job_id):
    return list(db.execute("""
        SELECT frame, attempt_id, receipt FROM frame_grants
        WHERE job_id = ? AND state = 'Received' AND receipt IS NOT NULL ORDER BY frame
    """, (job_id,)))


def discard_receipt(db, attempt, frame):
    db.execute("""UPDATE frame_grants SET state = 'Lost', receipt = NULL
                  WHERE attempt_id = ? AND frame = ? AND state = 'Received'""", (attempt, frame))


def frame_grant(db, job_id, frame, attempt):
    return db.execute("""
        SELECT frame_grants.state, attempts.state AS attempt_state
        FROM frame_grants JOIN attempts ON attempts.id = frame_grants.attempt_id
        WHERE frame_grants.job_id = ? AND frame = ? AND attempt_id = ?
    """, (job_id, frame, attempt)).fetchone()


def publish_frame_grant(db, attempt, frame):
    db.execute("UPDATE frame_grants SET state = 'Published' WHERE attempt_id = ? AND frame = ?", (attempt, frame))
    db.execute("""UPDATE attempts SET state = 'Published' WHERE id = ? AND state IN ('Running', 'Interrupted')
                  AND NOT EXISTS (SELECT 1 FROM frame_grants WHERE attempt_id = ? AND state != 'Published')
                  AND (SELECT COUNT(*) FROM frame_grants WHERE attempt_id = ?) = json_array_length(frames)
               """, (attempt, attempt, attempt))


def interrupt_attempts(db, job_id=None):
    if job_id is None:
        db.execute("UPDATE attempts SET state = 'Interrupted' WHERE state = 'Running'")
    else:
        db.execute("UPDATE attempts SET state = 'Interrupted' WHERE state = 'Running' AND job_id = ?", (job_id,))


def delete_job_rows(db, identifier):
    for table in ("frame_grants", "attempts", "render_tasks", "activity", "frame_measurements", "frame_forecasts"):
        db.execute(f"DELETE FROM {table} WHERE job_id = ?", (identifier,))
    db.execute("DELETE FROM jobs WHERE id = ?", (identifier,))
