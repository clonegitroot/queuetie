"""Manager-owned job transitions and queue order."""

from dataclasses import dataclass
from time import time


QUEUE_ORDER = "priority DESC, COALESCE(queue_position, rowid), rowid"


@dataclass(frozen=True)
class Transition:
    sources: tuple[str, ...]
    changes: str
    pending_assignment: bool = False


ACTIVE = ("Queued", "Rendering", "Paused")
TRANSITIONS = {
    "start": Transition(("Queued",), "state = 'Rendering', error = '', render_started_at = COALESCE(render_started_at, :now)"),
    "pause": Transition(("Queued", "Rendering"), "state = 'Paused', error = '', next_worker = NULL"),
    "resume": Transition(("Paused", "Failed"), """
        state = 'Queued', error = '', next_worker = NULL, retry_count = 0, retry_at = 0
    """),
    "accept": Transition(("Complete",), "state = 'Finished', error = '', next_worker = NULL, cleanup_finished_at = :now"),
    "finish": Transition((*ACTIVE, "Failed", "Complete"), "state = 'Finished', cleanup_finished_at = :now"),
    "abort": Transition(ACTIVE, "state = 'Aborted'"),
    "cancel": Transition(ACTIVE, "state = 'Canceled'"),
    "assign": Transition((*ACTIVE, "Failed"), """
        worker_target = :value, next_worker = NULL, retry_count = 0, retry_at = 0,
        state = CASE WHEN state = 'Rendering' THEN 'Queued' ELSE state END
    """),
    "assign_after": Transition(("Rendering",), "next_worker = :value"),
    "apply_assignment": Transition(("Rendering",), """
        state = 'Queued', error = '', worker_target = next_worker, next_worker = NULL, retry_count = 0, retry_at = 0
    """, pending_assignment=True),
    "complete": Transition(("Rendering",), "state = 'Complete', error = '', render_ended_at = :now"),
    "wait": Transition(("Rendering",), "state = 'Queued', error = :value"),
    "fail": Transition(("Rendering",), "state = 'Failed', error = :value"),
    "recover": Transition(("Rendering",), """
        state = 'Queued', worker_target = COALESCE(next_worker, worker_target), next_worker = NULL
    """),
    "batch": Transition(("Queued", "Paused", "Failed", "Rendering"), "batch_size = :value, super_smart = COALESCE(:super_smart, super_smart)"),
    "priority": Transition(ACTIVE, "priority = :value"),
}


def transition(db, action, job_id=None, *, value=None, super_smart=None):
    """Apply the transition and its source-state check in the same SQL statement."""
    rule = TRANSITIONS[action]
    if job_id is None and action != "recover":
        raise ValueError("A queue transition requires a job ID")
    params = {f"source{index}": state for index, state in enumerate(rule.sources)}
    sources = ", ".join(f":{name}" for name in params)
    params.update(id=job_id, value=value, super_smart=super_smart)
    if action in ("start", "complete", "finish", "accept"):
        params["now"] = time()
    where = f"state IN ({sources})"
    if job_id is not None:
        where += " AND id = :id"
    if rule.pending_assignment:
        where += " AND next_worker IS NOT NULL"
    changed = db.execute(f"UPDATE jobs SET {rule.changes} WHERE {where}", params).rowcount
    if changed and action in ("pause", "abort", "cancel", "finish", "assign", "apply_assignment"):
        db.execute("""UPDATE frame_grants SET state = 'Revoked'
                      WHERE job_id = ? AND state != 'Published'""", (job_id,))
    if changed and job_id and action in ("priority", "complete", "finish", "accept", "fail", "pause", "resume"):
        from notifications import record
        job = db.execute("SELECT name FROM jobs WHERE id=?", (job_id,)).fetchone()
        label = {"priority": "Priority changed", "complete": "Ready to review", "finish": "Marked finished",
                 "accept": "Render finished", "fail": "Render needs attention", "pause": "Render paused",
                 "resume": "Render resumed"}[action]
        kind = "issues" if action == "fail" else "finished" if action in ("complete", "finish", "accept") else "changes"
        if action == "fail" and isinstance(value, str) and value.startswith("Output already exists:"):
            label = "Existing output blocked render"
        record(db, kind, label + " · " + job[0], job_id)
    return changed


def retry(db, job_id, error, now):
    count = db.execute("SELECT retry_count FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]
    if count >= 3:
        return transition(db, "fail", job_id, value=error)
    return db.execute("""
        UPDATE jobs SET state = 'Queued', error = ?, retry_count = ?, retry_at = ?
        WHERE id = ? AND state = 'Rendering'
    """, (error, count + 1, now + 2 ** (count + 1), job_id)).rowcount


def enqueue(db, identifier, name, start, end, *, mode, version, step, output_format,
            priority=0, batch_size=None, super_smart=None, worker_target="", source_job_id=""):
    db.execute("""
        INSERT INTO jobs (id, name, start, end, state, error, mode, blender_version, priority,
                          frame_step, output_format, batch_size, super_smart, worker_target, source_job_id)
        VALUES (?, ?, ?, ?, 'Queued', '', ?, ?, ?, ?, ?,
                COALESCE(?, (SELECT batch_size FROM render_settings WHERE id = 1)),
                COALESCE(?, (SELECT super_smart FROM render_settings WHERE id = 1)), ?, ?)
    """, (identifier, name, start, end, mode, version, priority, step, output_format,
          batch_size, super_smart, worker_target, source_job_id))


def reorder(db, job_id, target, *, after=False):
    """Move a queued job next to a peer of the same priority in a write transaction."""
    ordered = list(db.execute(f"SELECT id, priority FROM jobs WHERE state = 'Queued' ORDER BY {QUEUE_ORDER}"))
    priorities = {row["id"]: row["priority"] for row in ordered}
    if job_id == target or job_id not in priorities or target not in priorities:
        return False
    if priorities[job_id] != priorities[target]:
        return False
    ids = [row["id"] for row in ordered]
    ids.remove(job_id)
    ids.insert(ids.index(target) + int(after), job_id)
    db.executemany("UPDATE jobs SET queue_position = ? WHERE id = ?", enumerate(ids, 1))
    from notifications import record
    name = db.execute("SELECT name FROM jobs WHERE id=?", (job_id,)).fetchone()[0]
    record(db, "changes", "Queue position changed · " + name, job_id)
    return True


def can_delete(state, active):
    return state != "Rendering" and not active
