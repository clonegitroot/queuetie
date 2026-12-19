"""Deterministic projections from disposable worker and job snapshots."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import queue_state
import queue_storage
from queuetie import forecast_speeds, project_queue, queue_forecast, renderer


def queued(duration, workers, output, *, retry_in=0, blocked=False):
    return dict(state="Queued", eligible=workers, output=output, blocked=blocked,
                retry_in=retry_in, speeds={worker: duration for worker in workers if duration is not None},
                startup={}, groups=lambda lanes: [1])


class QueueForecastTest(unittest.TestCase):
    def test_parallel_and_serial_totals(self):
        for workers in (3, 1):
            with self.subTest(workers=workers):
                jobs = [queued(hours * 3600, [str(index % workers)], str(index))
                        for index, hours in enumerate((1, 2, 3))]
                report = project_queue(jobs, {}, 100)
                self.assertEqual(report["remaining_seconds"], (3 if workers == 3 else 6) * 3600)
                self.assertEqual(report["combined_seconds"], 6 * 3600)

    def test_live_reservations_delayed_retry_and_shared_output(self):
        jobs = [
            dict(state="Rendering", owners=["slow"], duration=30, output="shared"),
            queued(20, ["fast"], "shared", retry_in=45),
            queued(20, ["fast"], "other"),
        ]
        releases = {"slow": None}
        report = project_queue(jobs, releases, 0)
        self.assertEqual(report["remaining_seconds"], 85)
        self.assertEqual(report["combined_seconds"], 70)
        self.assertEqual(releases, {"slow": None})

    def test_unknown_release_blocked_and_paused_do_not_supply_duration(self):
        jobs = [
            dict(state="Rendering", owners=["busy"], duration=None, output="active"),
            queued(30, ["busy"], "waiting"),
            queued(None, ["idle"], "no history"),
            queued(20, [], "no worker"),
            queued(10, ["idle"], "drained", blocked=True),
            dict(state="Paused"),
            queued(10, ["independent"], "known"),
        ]
        report = project_queue(jobs, {}, 0)
        self.assertEqual(report["remaining_seconds"], 10)
        self.assertEqual(report["combined_seconds"], 10)
        self.assertEqual(report["unknown_count"], 3)
        self.assertEqual(report["blocked_count"], 2)
        self.assertEqual(report["paused_count"], 1)

    def test_empty_and_unmeasured_return_null_times(self):
        for jobs in ([], [queued(None, ["idle"], "no history")]):
            report = project_queue(jobs, {}, 0)
            self.assertIsNone(report["remaining_seconds"])
            self.assertIsNone(report["combined_seconds"])

    def test_fixed_waves_apply_per_worker_speed_and_reload(self):
        job = queued(10, ["slow", "fast"], "output")
        job.update(speeds={"slow": 10, "fast": 4}, groups=lambda lanes: [3, 3, 2],
                   startup={"fast": 2, "slow": 1})
        report = project_queue([job], {}, 0)
        self.assertEqual(report["remaining_seconds"], 31)
        self.assertEqual(report["combined_seconds"], 31)

    def test_smart_uses_unequal_speeds_and_reserves_lanes(self):
        smart = queued(8, ["slow", "fast"], "smart")
        smart.update(speeds={"slow": 8, "fast": 4}, groups=lambda lanes: 12)
        report = project_queue([smart, queued(5, ["fast"], "follow-up")], {}, 0)
        self.assertEqual(report["remaining_seconds"], 37)
        self.assertEqual(report["combined_seconds"], 37)

    def test_unavailable_release_marks_coverage_partial_with_spare_capacity(self):
        report = project_queue([queued(10, ["waiting", "idle"], "output")], {"waiting": None}, 0)
        self.assertTrue(report["uncertain_capacity"])
        self.assertEqual(report["unknown_count"], 0)
        self.assertEqual(report["remaining_seconds"], 10)


    def test_snapshot_retains_frames_and_grants_across_pause_and_worker_loss(self):
        with TemporaryDirectory() as temporary, patch("queuetie.ROOT", Path(temporary)):
            root = Path(temporary)
            folder = root / "job"
            folder.mkdir()
            retained = folder / "frame_0001.png"
            retained.write_bytes(b"synthetic published frame")
            pairing = SimpleNamespace(running_jobs={}, draining=False, dispatch_blocked=False,
                                      forecast_local_device=None, pending_finalizations=set())
            local = {"busy": False, "available": False}
            worker = dict(id="worker", name="Worker", version="5.2", device="CPU", pool="",
                          online=True, draining=False, paused=False, rendering=False,
                          job_id=None, formats=["PNG"], shared_assets=True, batched=True)
            with queue_storage.database(root / "queue.sqlite") as db:
                queue_storage.migrate(db, "blender")
                queue_state.enqueue(db, "job", "Fixture", 1, 3, mode="full", version="5.2",
                                    step=1, output_format="PNG", batch_size=1, worker_target="worker")
                db.execute("INSERT INTO attempts (id, job_id, frames, executor, state, started) "
                           "VALUES ('attempt', 'job', '[1]', 'Worker', 'Finished', 0)")
                db.execute("INSERT INTO frame_grants (job_id, frame, attempt_id, state) "
                           "VALUES ('job', 2, 'attempt', 'Published')")
                db.execute("INSERT INTO frame_measurements VALUES ('job', 2, 'Worker', '5.2', 'CPU', 40)")
                db.commit()

                def snapshot():
                    return queue_forecast(db, pairing, [worker], local, "5.2", 100)

                before = list(db.iterdump())
                self.assertEqual(snapshot()["remaining_seconds"], 40)
                worker["online"] = False
                self.assertEqual(snapshot()["blocked_count"], 1)
                worker["online"] = True
                self.assertEqual(snapshot()["remaining_seconds"], 40)
                self.assertEqual(list(db.iterdump()), before)
                self.assertEqual(retained.read_bytes(), b"synthetic published frame")
                db.execute("UPDATE jobs SET state='Paused' WHERE id='job'")
                self.assertEqual(snapshot()["paused_count"], 1)
                self.assertIsNone(snapshot()["remaining_seconds"])
                db.execute("UPDATE jobs SET state='Queued' WHERE id='job'")
                self.assertEqual(snapshot()["remaining_seconds"], 40)


    def test_related_history_requires_managed_project_and_matching_executor(self):
        with TemporaryDirectory() as temporary, patch("queuetie.ROOT", Path(temporary)):
            root = Path(temporary)
            original = root / "original"
            replacement = root / "replacement"
            for folder in (original, replacement):
                folder.mkdir()
                (folder / "assets.json").write_text('{"manifest": {"mode": "managed"}}')
            (original / renderer.PROJECT_FILENAME).write_bytes(b"synthetic project")
            os.link(original / renderer.PROJECT_FILENAME, replacement / renderer.PROJECT_FILENAME)
            with queue_storage.database(root / "queue.sqlite") as db:
                queue_storage.migrate(db, "blender")
                for job_id in ("original", "replacement"):
                    queue_state.enqueue(db, job_id, "Fixture", 1, 5, mode="full", version="5.2",
                                        step=1, output_format="PNG", source_job_id="original")
                db.executemany("INSERT INTO frame_measurements VALUES ('original', ?, 'Worker', ?, ?, ?)",
                               [(1, "5.2", "CPU", 10), (2, "5.2", "CPU", 20),
                                (3, "5.2", "CPU", 50), (4, "5.0", "CPU", 100), (5, "5.2", "GPU", 1)])
                job = dict(db.execute("SELECT * FROM jobs WHERE id='replacement'").fetchone())
                executors = [("worker", "Worker", "CPU"), ("other", "Other", "CPU")]
                managed = {"manifest": {"mode": "managed"}}
                self.assertEqual(forecast_speeds(db, job, executors, "5.2", managed), {"worker": 20})
                self.assertEqual(forecast_speeds(db, job, executors, "5.2", None), {})
                (replacement / "assets.json").write_text('{"manifest": {"mode": "different"}}')
                self.assertEqual(forecast_speeds(db, job, executors, "5.2", managed), {})
