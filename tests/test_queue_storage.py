"""Queue transition and schema migration checks using disposable SQLite files."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

import queue_state
from queue_storage import (SCHEMA_VERSION, begin_attempt, database, delete_job_rows, issue_frame_grants, migrate,
                           migrate_unversioned, render_analytics, save_render_history, scan_storage)


class StorageInventoryTest(unittest.TestCase):
    def test_uses_file_length_when_allocated_bytes_are_unavailable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            file = root / "queue.sqlite"
            file.write_bytes(b"fixture")
            lstat = os.lstat

            def without_blocks(path):
                info = lstat(path)
                if Path(path) != file:
                    return info
                return SimpleNamespace(st_dev=info.st_dev, st_mode=info.st_mode,
                                       st_size=info.st_size, st_nlink=info.st_nlink)

            with patch("queue_storage.os.lstat", side_effect=without_blocks):
                scan = scan_storage(root, {}, "project.blend", set())
            self.assertTrue(scan["estimated"])
            self.assertEqual(scan["skipped"], 0)
            self.assertEqual(scan["categories"], {"database": 7})

    def test_counts_shared_files_once_and_requires_every_link_to_be_reclaimable(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            root = parent / "queue"
            work = root / "job" / "work-old"
            assets = root / ".assets"
            work.mkdir(parents=True)
            assets.mkdir()
            shared = assets / "texture"
            shared.write_bytes(b"a" * 8192)
            os.link(shared, work / "texture")
            scratch = work / "unused"
            scratch.write_bytes(b"b" * 8192)
            second = work / "second"
            os.link(scratch, second)
            candidates = {work / "texture", scratch, second}
            file_bytes = sum(getattr(file.stat(), "st_blocks", file.stat().st_size / 512) * 512
                             for file in (shared, scratch))
            scan = scan_storage(root, {"job": "PNG"}, "project.blend", candidates)
            self.assertEqual(scan["total_bytes"], file_bytes)
            self.assertEqual(scan["reclaimable_bytes"], scan["categories"]["temporary"])
            self.assertGreater(scan["categories"]["assets"], 0)
            os.link(scratch, parent / "outside")
            scan = scan_storage(root, {"job": "PNG"}, "project.blend", candidates)
            self.assertEqual(scan["reclaimable_bytes"], 0)
            self.assertEqual(scan["total_bytes"], file_bytes)
            self.assertEqual(scratch.read_bytes(), b"b" * 8192)

    @unittest.skipIf(sys.platform == "win32", "Creating symlinks may require Windows privileges")
    def test_skips_links_without_counting_external_contents(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            root = parent / "queue"
            root.mkdir()
            outside = parent / "outside"
            outside.mkdir()
            (outside / "data").write_bytes(b"external")
            (root / "link").symlink_to(outside, target_is_directory=True)
            scan = scan_storage(root, {}, "project.blend", set())
            self.assertEqual(scan["skipped"], 1)
            self.assertEqual(scan["total_bytes"], 0)


class QueueStorageTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "queue.sqlite"

    def test_device_consent_expires_after_recovery_in_both_directions(self):
        for original, other in (("CPU", "GPU"), ("GPU", "CPU")):
            with database(self.path) as db:
                migrate(db, "blender")
                db.execute("INSERT INTO jobs(id,name,start,end,state) VALUES(?,?,1,4,'Rendering')", (original, original))
                db.commit()
                def report(backend, status, force=""):
                    queue_state.device_result(db, original, "local", "Manager",
                                              f"{original}:{backend}:{status}", force)
                    db.commit()

                def route():
                    job = db.execute("SELECT * FROM jobs WHERE id=?", (original,)).fetchone()
                    return queue_state.device_route(db, job, True, [])

                backend = "CPU" if original == "CPU" else "CUDA"
                report(backend, "failed")
                report(backend, "failed")
                self.assertFalse(route()[0])
                self.assertEqual(db.execute("SELECT count(*) FROM notifications WHERE job_id=?", (original,)).fetchone()[0], 1)
                queue_state.transition(db, "wait", original, value="Waiting for " + original)
                db.commit()
                self.assertTrue(queue_state.device_action(db, original, "override-device", other))
                self.assertEqual(route()[2]["force"], other)
                queue_state.transition(db, "start", original)
                db.commit()
                report("CPU" if other == "CPU" else "CUDA", "verified", other)
                db.execute("UPDATE device_issues SET recheck=0")
                db.commit()
                self.assertEqual(route()[2]["force"], "")
                report(backend, "verified")
                report(backend, "failed")
                self.assertFalse(route()[0])

    def test_render_analytics_counts_concurrent_workers_reuse_and_missing_history(self):
        def epoch(month, day):
            return datetime(2026, month, day, tzinfo=timezone.utc).timestamp()

        with database(self.path) as db:
            migrate(db, "blender")

            def save(identifier, name, frames, ended, retained=()):
                start = ended - 3600 if ended is not None else None
                db.execute("""INSERT INTO jobs (id,name,start,end,state,render_started_at,render_ended_at)
                              VALUES (?,?,1,?,'Complete',?,?)""", (identifier, name, frames, start, ended))
                return lambda: save_render_history(
                    db, db.execute("SELECT * FROM jobs WHERE id = ?", (identifier,)).fetchone(),
                    range(1, frames + 1), retained)

            original = save("original", "Überblick", 2, epoch(1, 31))
            db.executemany("INSERT INTO frame_measurements VALUES (?, ?, ?, ?, ?, ?)", [
                ("original", 1, "Manager", "", "CPU", 3600),
                ("original", 2, "Helper", "", "GPU", 3600),
            ])
            # A retried frame still contributes a single final observation.
            db.execute("INSERT OR REPLACE INTO frame_measurements VALUES ('original', 1, 'Manager', '', 'CPU', 3600)")
            original()
            original()
            save("requeue", "Requeued Überblick", 2, epoch(2, 1), (1, 2))()
            save("legacy", "Missing measurements", 3, None)()
            delete_job_rows(db, "original")

            report = render_analytics(db, "all", "ÜBER", 0, now=epoch(3, 3))
            self.assertEqual(report["count"], 2)
            self.assertEqual([row["month"] for row in report["months"]], ["2026-01", "2026-02"])
            self.assertEqual(report["totals"]["completed_jobs"], 3)
            self.assertEqual(report["totals"]["rendered_frames"], 2)
            self.assertEqual(report["totals"]["reused_frames"], 2)
            self.assertEqual(report["totals"]["unclassified_frames"], 3)
            self.assertEqual(report["totals"]["undated"], 1)
            self.assertEqual(report["totals"]["worker_seconds"], 7200)
            self.assertEqual({row["name"]: row["seconds"] for row in report["workers"]},
                             {"Manager": 3600, "Helper": 3600})
            original_row = next(row for row in report["jobs"] if row["job_id"] == "original")
            self.assertEqual(original_row["elapsed_seconds"], 3600)
            self.assertTrue(original_row["deleted"])
            recent = render_analytics(db, "30d", "", 0, now=epoch(3, 3))
            self.assertEqual(recent["totals"]["completed_jobs"], 1)
            self.assertEqual(recent["totals"]["worker_seconds"], None)
            self.assertEqual(recent["lifetime"]["completed_jobs"], 3)

    def test_cleanup_age_migrates_once_without_claiming_verified_delivery(self):
        with database(self.path) as db:
            migrate(db, "blender")
            db.execute("ALTER TABLE jobs DROP COLUMN cleanup_finished_at")
            db.executemany("INSERT INTO jobs (id,name,state,accepted_at) VALUES (?,?,?,?)", [
                ("accepted", "Accepted", "Finished", 100),
                ("manual", "Manual", "Finished", None),
                ("legacy", "Legacy", "Finished", None),
                ("review", "Review", "Complete", None)])
            db.execute("INSERT INTO activity VALUES ('tester','Marked finished','manual',200)")
            db.commit()
            with patch("queue_storage.time", return_value=300):
                migrate(db, "blender")
            ages = dict(db.execute("SELECT id,cleanup_finished_at FROM jobs"))
            self.assertEqual(ages, {"accepted":100, "manual":200, "legacy":300, "review":None})
            db.commit()
            with patch("queue_storage.time", return_value=400):
                migrate(db, "blender")
            self.assertEqual(dict(db.execute("SELECT id,cleanup_finished_at FROM jobs")), ages)
            self.assertIsNone(db.execute("SELECT accepted_at FROM jobs WHERE id='legacy'").fetchone()[0])
            with patch("queue_state.time", return_value=500):
                self.assertEqual(queue_state.transition(db, "finish", "review"), 1)
            self.assertEqual(tuple(db.execute("SELECT state,accepted_at,cleanup_finished_at FROM jobs WHERE id='review'").fetchone()),
                             ("Finished", None, 500))

    def test_fresh_queue_enables_cleanup_and_existing_queue_keeps_its_policy(self):
        with database(self.path) as db:
            migrate(db, "blender")
            self.assertEqual(tuple(db.execute("SELECT scratch_days, asset_cleanup_days FROM render_settings").fetchone()),
                             (7, 7))
            db.execute("UPDATE render_settings SET scratch_days = 18")
            db.execute("ALTER TABLE render_settings DROP COLUMN asset_cleanup_days")
        with database(self.path) as db:
            migrate(db, "blender")
            self.assertEqual(tuple(db.execute("SELECT scratch_days, asset_cleanup_days FROM render_settings").fetchone()),
                             (18, 0))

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
