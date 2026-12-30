"""SQLite schema and durable render task/attempt records for the manager."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from math import isfinite
import os
import re
import shutil
import sqlite3
import stat
from time import time
from uuid import uuid4


SCHEMA_VERSION = 4


def storage_category(parts, jobs, project_filename):
    root, *inside = parts
    name = parts[-1]
    if not inside and root in {"queue.sqlite", "queue.sqlite-wal", "queue.sqlite-shm", "queue.sqlite-journal"}:
        return "database"
    if root == ".assets" or (root in jobs and inside[:1] == ["asset-files"]):
        return "assets"
    if root not in jobs or not inside:
        return "other"
    if inside[0].startswith(("work-", "batch-")) or name.endswith((".publishing", ".preview", ".stage")):
        return "temporary"
    if len(inside) != 1:
        return "other"
    if name == project_filename:
        return "projects"
    if name.endswith(".log"):
        return "logs"
    if re.fullmatch(r"frame_-?\d+\.[a-zA-Z0-9]+", name):
        extension = name.rsplit(".", 1)[-1].lower()
        if extension in {"output", "sha256"}:
            return "other"
        if extension == "png" and jobs[root] in {"OPEN_EXR", "TIFF", "JPEG"}:
            return "previews"
        return "frames"
    return "other"


def scan_storage(root, jobs, project_filename, cleanup_candidates):
    """Measure files on the queue volume without reading their contents."""
    volume = root.stat().st_dev
    free = shutil.disk_usage(root).free
    categories = {}
    hard_links = {}
    total = reclaimable = skipped = 0
    estimated = False
    directories = [root]
    while directories:
        directory = directories.pop()
        try:
            info = directory.lstat()
            if (not stat.S_ISDIR(info.st_mode) or info.st_dev != volume
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                skipped += 1
                continue
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        # Windows DirEntry.stat may omit device, inode and link count.
                        info = os.lstat(entry.path)
                    except OSError:
                        skipped += 1
                        continue
                    if (info.st_dev != volume or stat.S_ISLNK(info.st_mode)
                            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                        skipped += 1
                        continue
                    path = directory / entry.name
                    if stat.S_ISDIR(info.st_mode):
                        directories.append(path)
                        continue
                    if not stat.S_ISREG(info.st_mode):
                        skipped += 1
                        continue
                    category = storage_category(path.relative_to(root).parts, jobs, project_filename)
                    size = getattr(info, "st_blocks", None)
                    estimated |= size is None
                    size = info.st_size if size is None else size * 512
                    candidate = path in cleanup_candidates and category in {"temporary", "assets"}
                    if info.st_nlink > 1:
                        if not info.st_ino:
                            skipped += 1
                            continue
                        key = (info.st_dev, info.st_ino)
                        if key in hard_links:
                            previous, size, remaining, eligible = hard_links[key]
                            if previous != category:
                                category = "assets" if "assets" in (category, previous) else "other"
                                categories[previous] -= size
                                categories[category] = categories.get(category, 0) + size
                            hard_links[key] = (category, size, remaining - 1, eligible and candidate)
                            continue
                        hard_links[key] = (category, size, info.st_nlink - 1, candidate)
                    elif candidate:
                        reclaimable += size
                    categories[category] = categories.get(category, 0) + size
                    total += size
        except OSError:
            skipped += 1
    reclaimable += sum(size for _, size, remaining, eligible in hard_links.values() if remaining == 0 and eligible)
    if skipped:
        reclaimable = 0
    return dict(categories=categories, total_bytes=total, free_bytes=free,
                reclaimable_bytes=reclaimable, protected_bytes=total - reclaimable,
                skipped=skipped, estimated=estimated, scanned_at=time())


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
    fresh = version == 0 and db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'jobs'").fetchone() is None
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
    db.execute("""CREATE TABLE IF NOT EXISTS device_issues (
        job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE, worker TEXT, device TEXT,
        message TEXT, recheck REAL, PRIMARY KEY(job_id,worker,device))""")
    add_columns(db, "jobs", (("device_request", "TEXT NOT NULL DEFAULT ''"),
                             ("device_selected", "TEXT NOT NULL DEFAULT ''"),
                             ("device_override", "TEXT NOT NULL DEFAULT ''")))
    add_columns(db, "jobs", (("accepted_at", "REAL"), ("allow_file_outputs", "INTEGER NOT NULL DEFAULT 0")))
    add_columns(db, "jobs", (("render_started_at", "REAL"), ("render_ended_at", "REAL")))
    add_columns(db, "render_settings", (("queue_name", "TEXT NOT NULL DEFAULT ''"),))
    add_columns(db, "jobs", (
        ("super_smart", "INTEGER NOT NULL DEFAULT 0"),
        ("sample_plan", "TEXT"),
        ("sample_budget", "INTEGER"),
        ("calibration_frames", "TEXT"),
    ))
    add_columns(db, "render_settings", (
        ("super_smart", "INTEGER NOT NULL DEFAULT 0"),
        ("asset_cleanup_days", "INTEGER NOT NULL DEFAULT 0"),
        ("archive_after_days", "INTEGER"),
        ("archive_policy_since", "REAL"),
    ))
    add_columns(db, "jobs", (("archived_at", "REAL"),))
    # Separate cleanup age from verified acceptance. Backfill once, including
    # legacy finishes without a timestamp, without inventing delivery evidence.
    if "cleanup_finished_at" not in {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}:
        add_columns(db, "jobs", (("cleanup_finished_at", "REAL"),))
        db.execute("""UPDATE jobs SET cleanup_finished_at = COALESCE(
            accepted_at, (SELECT MAX(occurred) FROM activity
                          WHERE job_id=jobs.id AND route='Marked finished'), archived_at, ?)
            WHERE state='Finished'""", (time(),))

    if fresh:
        db.execute("""UPDATE render_settings SET scratch_days = 7, asset_cleanup_days = 7,
                      archive_after_days = 30, archive_policy_since = ? WHERE id = 1""", (time(),))
    db.execute("""CREATE TABLE IF NOT EXISTS frame_forecasts (
        job_id TEXT NOT NULL, frame INTEGER NOT NULL, seconds REAL NOT NULL,
        PRIMARY KEY (job_id, frame)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS render_history (
        job_id TEXT PRIMARY KEY, name TEXT NOT NULL, mode TEXT NOT NULL,
        ended_at REAL, elapsed_seconds REAL, completed INTEGER NOT NULL,
        rendered_frames INTEGER NOT NULL, reused_frames INTEGER NOT NULL,
        unclassified_frames INTEGER NOT NULL, timed_frames INTEGER NOT NULL,
        worker_seconds REAL, workers TEXT NOT NULL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS render_history_date ON render_history(ended_at DESC, job_id DESC)")
    db.execute("""CREATE TABLE IF NOT EXISTS managed_backups (
        id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, created_at REAL NOT NULL
    )""")
    add_columns(db, "managed_backups", (
        ("scheduled_for", "REAL"),
        ("verified_at", "REAL"),
        ("verification", "TEXT"),
        ("retired_path", "TEXT"),
        ("schedule_owner", "TEXT"),
    ))
    db.execute("""CREATE TABLE IF NOT EXISTS backup_schedule (
        id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL,
        folder TEXT NOT NULL, folder_identity TEXT,
        interval_days INTEGER NOT NULL, retain_count INTEGER NOT NULL,
        next_due REAL, last_success REAL, last_error TEXT, retry_at REAL
    )""")
    db.execute("""INSERT OR IGNORE INTO backup_schedule
                  (id, enabled, folder, interval_days, retain_count) VALUES (1, 0, '', 7, 3)""")
    add_columns(db, "backup_schedule", (("rotation_backup_id", "TEXT"), ("queue_identity", "TEXT")))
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


def save_render_history(db, job, planned, retained=()):
    """Keep the per-job record independent of the queue rows and files."""
    identifier = job["id"]
    planned = None if planned is None else set(planned)
    measurements = {row["frame"]: row for row in db.execute(
        "SELECT frame, worker, seconds FROM frame_measurements WHERE job_id = ?", (identifier,))
        if planned is None or row["frame"] in planned}
    published = {row[0] for row in db.execute(
        "SELECT frame FROM frame_grants WHERE job_id = ? AND state = 'Published'", (identifier,))}
    if planned is not None:
        published &= planned
    rendered = set(measurements) | published
    completed = (job["state"] == "Complete" or job["state"] == "Finished" and
                 (job["render_ended_at"] is not None or job["accepted_at"] is not None
                  or bool(planned) and planned <= rendered))
    # A requeue can replace a retained frame. A publication for this job wins.
    reused = (planned & set(retained)) - rendered if completed and planned is not None else set()
    if not (completed or rendered):
        return
    workers = {}
    timed = 0
    for row in measurements.values():
        name = row["worker"] or "Unknown worker"
        counts = workers.setdefault(name, {"name": name, "frames": 0, "seconds": None})
        counts["frames"] += 1
        seconds = row["seconds"]
        if isinstance(seconds, (float, int)) and isfinite(seconds) and seconds >= 0:
            timed += 1
            counts["seconds"] = (counts["seconds"] or 0) + seconds
    worker_seconds = sum(worker["seconds"] or 0 for worker in workers.values()) if timed else None
    ended = job["render_ended_at"] or job["accepted_at"]
    started = job["render_started_at"]
    rendered_end = job["render_ended_at"]
    elapsed = rendered_end - started if rendered_end is not None and started is not None and rendered_end >= started else None
    unclassified = len(planned - rendered - reused) if completed and planned is not None else 0
    db.execute("""
        INSERT INTO render_history VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(job_id) DO UPDATE SET
            name=excluded.name, mode=excluded.mode, ended_at=excluded.ended_at, elapsed_seconds=excluded.elapsed_seconds,
            completed=excluded.completed, rendered_frames=excluded.rendered_frames, reused_frames=excluded.reused_frames,
            unclassified_frames=excluded.unclassified_frames, timed_frames=excluded.timed_frames,
            worker_seconds=excluded.worker_seconds, workers=excluded.workers
    """, (identifier, job["name"] or "Untitled job", job["mode"], ended, elapsed, int(completed), len(rendered),
          len(reused), unclassified, timed, worker_seconds, json.dumps(list(workers.values()))))


def analytics_bounds(period, now):
    if period == "all":
        return None
    if period == "12m":
        current = datetime.fromtimestamp(now, timezone.utc)
        first = current.year * 12 + current.month - 12
        year, month = divmod(first, 12)
        return datetime(year, month + 1, 1, tzinfo=timezone.utc).timestamp()
    return now - {"30d": 30, "90d": 90}[period] * 86400


def render_analytics(db, period, search, page, *, now=None):
    cutoff = analytics_bounds(period, time() if now is None else now)
    where = "WHERE ended_at >= ?" if cutoff is not None else ""
    params = (cutoff,) if cutoff is not None else ()
    metrics = """COUNT(*) AS records, COALESCE(SUM(completed), 0) AS completed_jobs,
                 COALESCE(SUM(rendered_frames), 0) AS rendered_frames,
                 COALESCE(SUM(reused_frames), 0) AS reused_frames,
                 COALESCE(SUM(unclassified_frames), 0) AS unclassified_frames,
                 COALESCE(SUM(timed_frames), 0) AS timed_frames, SUM(worker_seconds) AS worker_seconds"""
    totals = dict(db.execute(f"""SELECT {metrics}, COUNT(*) - COUNT(ended_at) AS undated
                                 FROM render_history {where}""", params).fetchone())
    lifetime = dict(db.execute(f"SELECT {metrics} FROM render_history").fetchone()) if params else totals
    months = [dict(row) for row in db.execute(f"""
        SELECT strftime('%Y-%m', ended_at, 'unixepoch') AS month, {metrics}
        FROM render_history {where} GROUP BY month HAVING month IS NOT NULL ORDER BY month
    """, params)]
    workers = [dict(row) for row in db.execute(f"""
        SELECT json_extract(worker.value, '$.name') AS name,
               SUM(json_extract(worker.value, '$.frames')) AS frames,
               SUM(json_extract(worker.value, '$.seconds')) AS seconds
        FROM render_history, json_each(render_history.workers) AS worker {where}
        GROUP BY json_extract(worker.value, '$.name') ORDER BY frames DESC, name
    """, params)]
    db.create_function("analytics_casefold", 1, str.casefold, deterministic=True)
    conditions = ["history.ended_at >= ?"] if params else []
    if search:
        conditions.append("instr(analytics_casefold(history.name), ?) > 0")
        params += (search.casefold(),)
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    count = db.execute(f"SELECT COUNT(*) FROM render_history AS history {where}", params).fetchone()[0]
    page_size = 20
    page = min(page, max(0, (count - 1) // page_size))
    jobs = [dict(row) for row in db.execute(f"""
        SELECT history.*, jobs.id IS NULL AS deleted
        FROM render_history AS history LEFT JOIN jobs ON jobs.id = history.job_id
        {where} ORDER BY history.ended_at DESC, history.job_id DESC LIMIT ? OFFSET ?
    """, (*params, page_size, page * page_size))]
    for job in jobs:
        job["workers"] = json.loads(job["workers"])
    return dict(totals=totals, lifetime=lifetime, months=months, workers=workers, jobs=jobs,
                page=page, page_size=page_size, count=count)
