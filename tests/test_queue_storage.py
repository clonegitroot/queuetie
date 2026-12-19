"""Queue transition and schema migration checks using disposable SQLite files."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

import queue_state
from queue_storage import SCHEMA_VERSION, begin_attempt, database, issue_frame_grants, migrate, migrate_unversioned


class QueueStorageTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "queue.sqlite"

    def load_legacy_schema(self, version):
        fixture = Path(__file__).with_name("fixtures") / f"queue-{version}.sql"
        with database(self.path) as db:
            db.executescript(fixture.read_text(encoding="utf-8"))

    def test_interrupted_migration_rolls_back_schema_and_data(self):
        self.load_legacy_schema("0.2.0")
        with database(self.path) as db:
            db.execute("INSERT INTO jobs (id, name, state) VALUES ('old', 'Legacy job', 'Finished')")
        script = """
import sys
from queue_storage import database, migrate
with database(sys.argv[1]) as db:
    migrate(db, "blender")
    print("ready to commit", flush=True)
    sys.stdin.read()
"""
        with subprocess.Popen([sys.executable, "-B", "-c", script, str(self.path)], cwd=PROJECT,
                              text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as process:
            try:
                self.assertEqual(process.stdout.readline().strip(), "ready to commit")
            finally:
                process.kill()
                process.wait(timeout=5)

        with database(self.path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertEqual([row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")],
                             ["jobs"])
            self.assertEqual(tuple(db.execute("SELECT name, state FROM jobs WHERE id = 'old'").fetchone()),
                             ("Legacy job", "Finished"))
            migrate(db, "blender")
        with database(self.path) as db:
            migrate(db, "blender")
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(tuple(db.execute("SELECT name, state FROM jobs WHERE id = 'old'").fetchone()),
                             ("Legacy job", "Finished"))

    def test_current_schema_without_super_smart_fields_migrates(self):
        with database(self.path) as db:
            migrate(db, "blender")
            db.execute("INSERT INTO jobs (id, name, state) VALUES ('saved', 'Saved', 'Complete')")
            for column in ("super_smart", "sample_plan", "sample_budget", "calibration_frames"):
                db.execute(f"ALTER TABLE jobs DROP COLUMN {column}")
            db.execute("ALTER TABLE render_settings DROP COLUMN super_smart")
            db.execute("DROP TABLE frame_forecasts")
        for _ in range(2):
            with database(self.path) as db:
                migrate(db, "blender")
                self.assertEqual(tuple(db.execute(
                    "SELECT name, state, super_smart, sample_plan, sample_budget, calibration_frames FROM jobs"
                ).fetchone()), ("Saved", "Complete", 0, None, None, None))
                self.assertEqual(db.execute("SELECT super_smart FROM render_settings").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM frame_forecasts").fetchone()[0], 0)

    def test_unknown_schema_version_is_rejected(self):
        with database(self.path) as db:
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        with self.assertRaisesRegex(RuntimeError, "Unsupported queue schema version"):
            with database(self.path) as db:
                migrate(db, "blender")
        with database(self.path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION + 1)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchone())

    def test_schema_one_upgrade_retains_attempt_links(self):
        with database(self.path) as db:
            migrate_unversioned(db)
            db.execute("PRAGMA user_version = 1")
            db.execute("INSERT INTO jobs (id, name, start, end, state) VALUES ('queued', 'Saved', 1, 2, 'Queued')")
            attempt_id, task_id = begin_attempt(db, "queued", [1], "Manager")
        with database(self.path) as db:
            migrate(db, "blender")
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(tuple(db.execute("SELECT id, task_id FROM attempts").fetchone()),
                             (attempt_id, task_id))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM frame_grants").fetchone()[0], 0)

    def test_schema_two_upgrade_preserves_published_grants_and_allows_batch_attempts(self):
        with database(self.path) as db:
            migrate_unversioned(db)
            db.execute("PRAGMA user_version = 2")
            db.execute("""CREATE TABLE frame_grants (
                job_id TEXT NOT NULL REFERENCES jobs(id), frame INTEGER NOT NULL,
                attempt_id TEXT NOT NULL UNIQUE REFERENCES attempts(id),
                state TEXT NOT NULL, worker TEXT NOT NULL DEFAULT '', expires REAL,
                PRIMARY KEY (job_id, frame)
            )""")
            db.execute("""INSERT INTO jobs (id, name, start, end, state, frame_step, batch_size)
                          VALUES ('saved', 'Saved', 1, 5, 'Queued', 2, 3)""")
            original, _ = begin_attempt(db, "saved", [1], "Manager")
            db.execute("UPDATE attempts SET state = 'Published' WHERE id = ?", (original,))
            db.execute("INSERT INTO frame_grants (job_id, frame, attempt_id, state) VALUES ('saved', 1, ?, 'Published')",
                       (original,))
        with database(self.path) as db:
            migrate(db, "blender")
            attempt = issue_frame_grants(db, "saved", [3, 5], remote=True, planned_frames=[1, 3, 5])
            self.assertEqual([tuple(row) for row in db.execute(
                "SELECT frame, attempt_id, state FROM frame_grants ORDER BY frame")],
                [(1, original, "Published"), (3, attempt, "Offered"), (5, attempt, "Offered")])
            self.assertEqual(tuple(db.execute("SELECT batch_size, frame_step FROM jobs").fetchone()), (3, 2))
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_retry_budget_stops_and_resets_on_manual_resume(self):
        with database(self.path) as db:
            migrate(db, "blender")
            queue_state.enqueue(db, "retry", "Retry", 1, 3, mode="full", version="", step=1,
                                output_format="PNG")
            for delay in (2, 4, 8):
                queue_state.transition(db, "start", "retry")
                queue_state.retry(db, "retry", "Temporary delivery failure", 10)
                self.assertEqual(tuple(db.execute("SELECT state, retry_at FROM jobs").fetchone()),
                                 ("Queued", 10 + delay))
            queue_state.transition(db, "start", "retry")
            queue_state.retry(db, "retry", "Temporary delivery failure", 20)
            self.assertEqual(db.execute("SELECT state FROM jobs").fetchone()[0], "Failed")
            queue_state.transition(db, "resume", "retry")
            self.assertEqual(tuple(db.execute("SELECT state, retry_count, retry_at FROM jobs").fetchone()),
                             ("Queued", 0, 0))

    def test_migration_preserves_queue_order_batch_and_review_and_backfills_attempts(self):
        self.load_legacy_schema("0.2.6")
        with database(self.path) as db:
            db.execute("INSERT INTO render_settings VALUES (1, 4, '[]', 'blender', 0)")
            db.executemany("INSERT INTO jobs (id, state, priority, queue_position, batch_size) VALUES (?, ?, ?, ?, ?)",
                           [("later", "Queued", 1, 3, 2), ("next", "Queued", 1, 1, 4),
                            ("low", "Queued", 0, 0, 1), ("review", "Complete", 0, 2, 5),
                            ("done", "Finished", 0, None, 1)])
            db.executemany("INSERT INTO attempts VALUES (?, 'review', '[1, 2]', 'Manager', ?, 1)",
                           [("original", "Interrupted"), ("retry", "Published")])

        with self.assertRaisesRegex(RuntimeError, "different renderer"):
            with database(self.path) as db:
                migrate(db, "colorbars")
        with database(self.path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name = 'render_tasks'").fetchone())

        with database(self.path) as db:
            migrate(db, "blender")
            ordered = db.execute(f"SELECT id, batch_size FROM jobs WHERE state = 'Queued' ORDER BY {queue_state.QUEUE_ORDER}")
            self.assertEqual([tuple(row) for row in ordered], [("next", 4), ("later", 2), ("low", 1)])
            self.assertEqual(dict(db.execute("SELECT id, state FROM jobs WHERE id IN ('review', 'done')")),
                             {"review": "Complete", "done": "Finished"})
            attempts = list(db.execute("SELECT task_id FROM attempts WHERE job_id = 'review'"))
            self.assertEqual(len(attempts), 2)
            task_id = attempts[0]["task_id"]
            self.assertIsNotNone(task_id)
            self.assertEqual(attempts[1]["task_id"], task_id)
            self.assertEqual(tuple(db.execute("SELECT job_id, frames FROM render_tasks WHERE id = ?", (task_id,)).fetchone()),
                             ("review", "[1, 2]"))
        with database(self.path) as db:
            migrate(db, "blender")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM render_tasks").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT task_id FROM attempts WHERE id = 'original'").fetchone()[0], task_id)
            with self.assertRaisesRegex(ValueError, "does not belong"):
                begin_attempt(db, "done", [2], "Manager", task_id=task_id)

    def test_conflicting_commands_and_completion_cannot_overwrite_operator_state(self):
        with database(self.path) as db:
            migrate(db, "blender")
            for job in ("race", "paused", "deferred"):
                queue_state.enqueue(db, job, job, 1, 2, mode="full", version="", step=1, output_format="PNG")

        ready = Barrier(2, timeout=5)

        def finish_or_abort(action):
            with database(self.path) as db:
                ready.wait()
                return queue_state.transition(db, action, "race")

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(finish_or_abort, ("finish", "abort")), [0, 1])

        with database(self.path) as db:
            self.assertIn(db.execute("SELECT state FROM jobs WHERE id = 'race'").fetchone()[0],
                          ("Finished", "Aborted"))
            self.assertEqual(queue_state.transition(db, "resume", "race"), 0)
            self.assertEqual(queue_state.transition(db, "accept", "paused"), 0)
            self.assertEqual(queue_state.transition(db, "start", "paused"), 1)
            self.assertEqual(queue_state.transition(db, "pause", "paused"), 1)
            self.assertEqual(queue_state.transition(db, "complete", "paused"), 0)
            self.assertEqual(queue_state.transition(db, "fail", "paused", value="late"), 0)
            self.assertEqual(queue_state.transition(db, "resume", "paused"), 1)
            self.assertEqual(queue_state.transition(db, "complete", "paused"), 0)
            self.assertEqual(queue_state.transition(db, "start", "deferred"), 1)
            self.assertEqual(queue_state.transition(db, "apply_assignment", "deferred"), 0)
            self.assertEqual(queue_state.transition(db, "assign_after", "deferred", value="local"), 1)
            self.assertEqual(queue_state.transition(db, "apply_assignment", "deferred"), 1)
            row = db.execute("SELECT state, worker_target, next_worker FROM jobs WHERE id = 'deferred'").fetchone()
            self.assertEqual(tuple(row), ("Queued", "local", None))


if __name__ == "__main__":
    unittest.main()
