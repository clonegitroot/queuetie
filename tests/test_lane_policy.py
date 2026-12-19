"""Recheck hard assignment constraints and preserve healthy leases."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import test_farm
from render_modules.colorbars import render_image


class LanePolicy(unittest.TestCase):
    def setUp(self):
        f = self.farm = test_farm.FarmTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        # Exercise production lane races with controlled timings and exact task sizes.
        # The farm sampling tests exercise the barrier and handoff to these lanes.
        f.start_bars_batch(remote_only=True, bootstrap="""
import queuetie
queuetie.sampling_frames = lambda job, retained: ()
queuetie.main()
""")
        f.request("/render-settings", "settings", value=-1)

    def claim(self, worker):
        return self.farm.worker_request("/claim", identity=worker, batch=True)

    def test_super_smart_step_restart_and_mid_render_toggle(self):
        f = self.farm
        f.request("/render-settings", "settings", value=-1, super_smart=1)
        self.claim("fast")
        self.claim("slow")
        job = f.submit_bars(45, step=2)
        first = f.until(lambda: self.claim("fast"))
        other = f.until(lambda: self.claim("slow"))
        self.assertEqual(sorted(first["frames"] + other["frames"]), [1, 15, 31, 45])
        folder = Path(f.environment["QUEUETIE_DATA"]) / job
        frame = first["frames"][0]
        saved = folder / f"frame_{frame:04d}.png"
        f.worker_request(f"/frame/{first['token']}/{frame}", render_image(16, 16, frame),
                         identity="fast", batch=True, seconds=2)
        f.until(saved.is_file)
        contents = saved.read_bytes(), saved.stat().st_mtime_ns
        f.stop_process(f.manager)
        f.manager = f.start_manager()
        with self.assertRaises(HTTPError) as stale:
            f.worker_request(f"/frame/{other['token']}/{other['frames'][0]}",
                             render_image(16, 16, other["frames"][0]), identity="slow", batch=True)
        self.assertEqual(stale.exception.code, 410)
        stale.exception.close()
        with closing(sqlite3.connect(folder.parent / "queue.sqlite")) as db:
            plan, budget = db.execute("SELECT sample_plan, sample_budget FROM jobs WHERE id=?", (job,)).fetchone()
            self.assertEqual(json.loads(plan), [1, 15, 31, 45])
            self.assertEqual(budget, 4)
        worker = "slow"
        claim = self.claim(worker)
        if not claim:
            claim = f.until(lambda: self.claim(worker))
        self.assertNotIn(frame, claim["frames"])
        f.request("/queue-action", "queue", id=job, action="batch", value=-1, super_smart=0)
        f.request("/queue-action", "queue", id=job, action="batch", value=-1, super_smart=1)
        f.worker_request(f"/heartbeat/{claim['token']}", identity=worker, batch=True)
        remaining = set(range(1, 46, 2)) - {frame}
        tasks = [(worker, claim)]
        deadline = time.monotonic() + 30
        while remaining and time.monotonic() < deadline:
            if not tasks:
                tasks = [(worker, task) for worker in ("fast", "slow") if (task := self.claim(worker))]
                if not tasks:
                    time.sleep(.1)
            for worker, task in tasks:
                for number in task["frames"]:
                    self.assertIn(number, remaining)
                    f.worker_request(f"/frame/{task['token']}/{number}", render_image(16, 16, number),
                                     identity=worker, batch=True)
                    remaining.remove(number)
            tasks = []
        self.assertFalse(remaining)
        f.until(lambda: f.job(job)["state"] == "Complete")
        self.assertEqual((saved.read_bytes(), saved.stat().st_mtime_ns), contents)
        for number in range(1, 46, 2):
            self.assertEqual((folder / f"frame_{number:04d}.png").read_bytes(), render_image(16, 16, number))
        self.assertNotIn("analysis", f.request("/job-progress", id=job))
        analysis = f.request("/job-progress", id=job, analysis=1)["analysis"]
        self.assertEqual([item["frame"] for item in analysis["frames"]], list(range(1, 46, 2)))
        self.assertEqual(analysis["samples"], 4)
        sampled = next(item for item in analysis["frames"] if item["frame"] == frame)
        self.assertEqual(sampled["seconds"], 2)
        self.assertEqual(sampled["evidence"], "measured")

    def test_smart_pool_change_before_claim(self):
        f = self.farm
        self.claim("peer")
        f.request("/worker-settings", "worker", id="peer", pool="red", drain=0)
        f.request("/update-drain", "update-drain", action="drain")
        job = f.submit_bars(12)
        f.request("/queue-action", "queue", id=job, action="assign", value="pool:red")
        f.request("/update-drain", "update-drain", action="resume")
        f.until(lambda: f.request("/attempts", id=job))
        f.request("/worker-settings", "worker", id="peer", pool="blue", drain=0)
        self.assertIsNone(self.claim("peer"))
        f.request("/worker-settings", "worker", id="peer", pool="red", drain=0)
        self.assertEqual(f.until(lambda: self.claim("peer"))["scene"], job)

    def test_peer_timeout_keeps_healthy_claim(self):
        f = self.farm
        for worker in ("lost", "healthy"):
            self.claim(worker)
        job = f.submit_bars(4)
        lost = f.until(lambda: self.claim("lost"))
        healthy = f.until(lambda: self.claim("healthy"))
        for _ in range(7):
            time.sleep(3)
            f.worker_request("/heartbeat/" + healthy["token"], identity="healthy", batch=True)
        def finish(task):
            for frame in task["frames"]:
                f.worker_request(f"/frame/{task['token']}/{frame}", render_image(16, 16, frame),
                                 identity="healthy", batch=True)
        finish(healthy)
        retry = f.until(lambda: self.claim("healthy"), timeout=20)
        self.assertEqual(retry["frames"], lost["frames"])
        finish(retry)
        f.until(lambda: f.job(job)["state"] == "Complete")
        folder = Path(f.environment["QUEUETIE_DATA"]) / job
        for frame in range(1, 5):
            self.assertEqual((folder / f"frame_{frame:04d}.png").read_bytes(), render_image(16, 16, frame))

    def test_idle_slot_during_multiple_claims(self):
        f = self.farm
        f.request("/render-settings", "settings", value=20)
        for worker in "abc":
            self.claim(worker)
        first = f.submit_bars(43)
        tasks = [f.until(lambda: self.claim(worker)) for worker in "abc"]
        self.assertEqual(sorted(len(t["frames"]) for t in tasks), [14, 14, 15])
        self.assertEqual(sorted(n for t in tasks for n in t["frames"]), list(range(1, 44)))
        for frame in tasks[0]["frames"]:
            f.worker_request(f"/frame/{tasks[0]['token']}/{frame}", render_image(16, 16, frame),
                             identity="a", batch=True)
        other = f.submit_bars(1)
        self.assertEqual(f.until(lambda: self.claim("a"))["scene"], other)
        self.assertEqual(f.job(first)["state"], "Rendering")
        for worker in "abc":
            self.assertIsNone(self.claim(worker))

    def test_smart_allocates_all_frames_and_replans_for_three_joiners(self):
        f = self.farm
        self.claim("first")
        job = f.submit_bars(1000)
        initial = f.until(lambda: self.claim("first"))
        self.assertEqual(initial["frames"], list(range(1, 1001)))
        for worker in ("second", "third", "fourth"):
            self.assertIsNone(self.claim(worker))
        frame = initial["frames"][0]
        expected = render_image(16, 16, frame)
        f.worker_request(f"/frame/{initial['token']}/{frame}", expected, identity="first", batch=True)
        tasks = [f.until(lambda: self.claim(worker)) for worker in ("first", "second", "third", "fourth")]
        self.assertEqual(sorted(frame for task in tasks for frame in task["frames"]), list(range(2, 1001)))
        self.assertEqual(f.request("/job-progress", id=job)["waiting"], [])
        folder = Path(f.environment["QUEUETIE_DATA"]) / job
        self.assertEqual((folder / "frame_0001.png").read_bytes(), expected)
        with self.assertRaises(HTTPError) as stale:
            f.worker_request(f"/frame/{initial['token']}/2", render_image(16, 16, 2),
                             identity="first", batch=True)
        self.assertEqual(stale.exception.code, 410)
        f.request("/queue-action", "queue", id=job, action="pause")

    def test_smart_leaves_single_frame_with_its_current_worker(self):
        f = self.farm
        self.claim("original")
        first = f.submit_bars(1)
        task = f.until(lambda: self.claim("original"))
        second = f.submit_bars(1)
        helper = f.until(lambda: self.claim("newcomer"))
        self.assertEqual(helper["scene"], second)
        self.assertEqual(f.job(first)["state"], "Rendering")
        self.assertFalse(f.job(first)["rebalancing"])
        for worker, assignment in (("original", task), ("newcomer", helper)):
            frame = assignment["frames"][0]
            f.worker_request(f"/frame/{assignment['token']}/{frame}",
                             render_image(16, 16, frame), identity=worker, batch=True)
        for job in (first, second):
            f.until(lambda: f.job(job)["state"] == "Complete")

    def test_smart_rebalances_full_ranges_after_measuring_different_speeds(self):
        f = self.farm
        self.claim("fast")
        self.claim("slow")
        job = f.submit_bars(100)
        fast = f.until(lambda: self.claim("fast"))
        slow = f.until(lambda: self.claim("slow"))
        self.assertEqual(len(fast["frames"]) + len(slow["frames"]), 100)
        self.assertEqual(f.request("/job-progress", id=job)["waiting"], [])

        def send(task, frame, worker, seconds):
            headers = {"Authorization": f"Bearer {f.key}", "X-Queuetie-Worker": worker,
                       "X-Queuetie-Seconds": str(seconds)}
            address = f"{f.worker_url}/frame/{task['token']}/{frame}"
            with urlopen(Request(address, render_image(16, 16, frame), headers), timeout=5) as response:
                self.assertEqual(response.status, 204)

        for index in range(3):
            send(slow, slow["frames"][index], "slow", 60)
            # Force the fast worker to trigger the replan. The slow worker
            # then finishes its already running fourth frame at the boundary.
            f.until(lambda: len(f.job(job)["frames"]) == index * 2 + 1)
            send(fast, fast["frames"][index], "fast", 10)
            f.until(lambda: len(f.job(job)["frames"]) >= (index + 1) * 2)
        f.until(lambda: f.job(job)["rebalancing"])
        send(slow, slow["frames"][3], "slow", 60)
        new_fast = f.until(lambda: self.claim("fast"))
        new_slow = f.until(lambda: self.claim("slow"))
        log = Path(f.environment["QUEUETIE_DATA"]) / job / "render.log"
        events = [json.loads(line.removeprefix("queuetie Smart "))
                  for line in log.read_text().splitlines() if line.startswith("queuetie Smart ")]
        decision = next(e for e in events if e["event"] == "speed" and e["change"])
        self.assertLess(decision["predicted"], decision["keep"] - decision["margin"])
        end = next(e for e in events if e["event"] == "batch_end")
        self.assertEqual(end["accepted"], 7)
        self.assertTrue(end["resize"])
        self.assertEqual(len(end["lanes"]), 2)
        self.assertEqual(len(new_fast["frames"]) + len(new_slow["frames"]), 93)
        self.assertGreater(len(new_fast["frames"]), len(new_slow["frames"]) * 3)
        f.request("/queue-action", "queue", id=job, action="pause")

    def smart_pair(self):
        for worker in ("helper", "owner"):
            self.claim(worker)
        job = self.farm.submit_bars(12)
        helper = self.farm.until(lambda: self.claim("helper"))
        owner = self.farm.until(lambda: self.claim("owner"))
        return job, helper, owner

    def finish_helper(self, task):
        for frame in task["frames"]:
            self.farm.worker_request(f"/frame/{task['token']}/{frame}",
                                     render_image(16, 16, frame), identity="helper", batch=True)

    def test_smart_helper_can_take_a_higher_priority_job(self):
        f = self.farm
        job, helper, _ = self.smart_pair()
        urgent = f.submit_bars(1)
        f.request("/queue-action", "queue", id=urgent, action="priority", value="1")
        self.finish_helper(helper)
        self.assertEqual(f.until(lambda: self.claim("helper"))["scene"], urgent)
        self.assertFalse(f.job(job)["rebalancing"])

    def test_smart_handoff_releases_a_disconnected_helper(self):
        f = self.farm
        job, helper, owner = self.smart_pair()
        self.finish_helper(helper)
        f.until(lambda: f.job(job)["rebalancing"])
        deadline = time.monotonic() + 26
        while f.job(job)["rebalancing"]:
            self.assertLess(time.monotonic(), deadline)
            f.worker_request(f"/heartbeat/{owner['token']}", identity="owner", batch=True)
            time.sleep(.5)
        for frame in owner["frames"]:
            f.worker_request(f"/frame/{owner['token']}/{frame}",
                             render_image(16, 16, frame), identity="owner", batch=True)
        f.until(lambda: f.job(job)["state"] == "Complete")

    def test_smart_finisher_helps_before_next_job_even_after_recent_replan(self):
        f = self.farm
        self.claim("fast")
        self.claim("slow")
        job = f.submit_bars(225)

        def claim_both():
            return [f.until(lambda: self.claim(worker)) for worker in ("fast", "slow")]

        def send(task, frame, worker, seconds):
            headers = {"Authorization": f"Bearer {f.key}", "X-Queuetie-Worker": worker,
                       "X-Queuetie-Seconds": str(seconds)}
            address = f"{f.worker_url}/frame/{task['token']}/{frame}"
            with urlopen(Request(address, render_image(16, 16, frame), headers), timeout=5) as response:
                self.assertEqual(response.status, 204)

        fast, slow = claim_both()
        committed = set()
        for index in range(3):
            for task, worker, seconds in ((slow, "slow", 4), (fast, "fast", 60)):
                frame = task["frames"][index]
                send(task, frame, worker, seconds)
                committed.add(frame)
                f.until(lambda: len(f.job(job)["frames"]) == len(committed))
        f.until(lambda: f.job(job)["rebalancing"])
        boundary = slow["frames"][3]
        send(slow, boundary, "slow", 4)
        committed.add(boundary)
        fast, slow = claim_both()
        self.assertGreater(len(slow["frames"]), 190)
        self.assertLess(len(fast["frames"]), 30)
        next_job = f.submit_bars(1)
        for frame in fast["frames"]:
            send(fast, frame, "fast", 3)
            committed.add(frame)
        f.until(lambda: f.job(job)["rebalancing"])
        self.assertIsNone(self.claim("fast"))
        self.assertEqual(f.job(next_job)["state"], "Queued")
        boundary = slow["frames"][0]
        send(slow, boundary, "slow", 60)
        committed.add(boundary)
        new_fast, new_slow = claim_both()
        self.assertEqual(new_fast["scene"], job)
        self.assertEqual(new_slow["scene"], job)
        self.assertEqual(sorted(new_fast["frames"] + new_slow["frames"]),
                         sorted(set(range(1, 226)) - committed))
        self.assertGreater(len(new_fast["frames"]), len(new_slow["frames"]))
        with self.assertRaises(HTTPError) as stale:
            send(slow, slow["frames"][1], "slow", 60)
        self.assertEqual(stale.exception.code, 410)
        stale.exception.close()
        folder = Path(f.environment["QUEUETIE_DATA"]) / job
        for frame in committed:
            self.assertEqual((folder / f"frame_{frame:04d}.png").read_bytes(),
                             render_image(16, 16, frame))
        f.request("/queue-action", "queue", id=job, action="pause")

    def test_resumed_local_joins_remote_smart_job(self):
        f = self.farm
        self.claim("peer")
        job = f.submit_bars(9)
        initial = f.until(lambda: self.claim("peer"))
        self.assertEqual(len(initial["frames"]), 9)
        f.request("/workstation?action=resume", "workstation")
        f.worker_request(f"/frame/{initial['token']}/1", render_image(16, 16, 1),
                         identity="peer", batch=True)
        next_task = f.until(lambda: self.claim("peer"))
        self.assertLess(len(next_task["frames"]), 8)
        for frame in next_task["frames"]:
            f.worker_request(f"/frame/{next_task['token']}/{frame}", render_image(16, 16, frame),
                             identity="peer", batch=True)
        f.until(lambda: f.job(job)["state"] == "Complete")
        self.assertIn("Manager", {a["executor"] for a in f.request("/attempts", id=job)})

    def test_smart_drained_worker_gets_no_followup(self):
        f = self.farm
        for worker in ("a", "b"):
            self.claim(worker)
        job = f.submit_bars(64)
        first = f.until(lambda: self.claim("a"))
        second = f.until(lambda: self.claim("b"))
        f.request("/worker-settings", "worker", id="a", pool="", drain=1)
        for worker, task in (("a", first), ("b", second)):
            for frame in task["frames"]:
                f.worker_request(f"/frame/{task['token']}/{frame}", render_image(16, 16, frame),
                                 identity=worker, batch=True)
        f.until(lambda: f.job(job)["state"] == "Complete")
        self.assertIsNone(self.claim("a"))


class SmartSizing(unittest.TestCase):
    def test_performance_replan_requires_samples_and_a_meaningful_gain(self):
        from queuetie import SmartAllocation
        allocation = SmartAllocation([("fast", range(100)), ("slow", range(100))], started=0)
        workers = {"fast", "slow"}
        for now in range(1, 3):
            allocation.frame_finished("fast", 1, now)
            allocation.frame_finished("slow", 10, now * 10)
        self.assertFalse(allocation.should_rebalance(20, -1000, workers))
        allocation.frame_finished("fast", 1, 3)
        allocation.frame_finished("slow", 10, 30)
        self.assertTrue(allocation.should_rebalance(30, -1000, workers))
        self.assertFalse(allocation.should_rebalance(30, 20, workers))
        for now in range(4, 9):
            allocation.frame_finished("slow", 1, 30 + now)
        self.assertFalse(allocation.should_rebalance(40, -1000, workers))

    def test_handoff_does_not_reload_for_an_expensive_short_tail(self):
        from queuetie import SmartAllocation
        allocation = SmartAllocation([("helper", [1]), ("owner", range(2, 6))],
                                     started=0, fallback={"owner": 10})
        allocation.frame_finished("helper", 1, 200)
        self.assertIsNone(allocation.handoff_offer({"helper", "owner"}, {"helper"}))

    def test_reload_cost_and_single_frame_disallow_extra_worker(self):
        from queuetie import SmartAllocation
        allocation = SmartAllocation([("solo", range(6))], started=0)
        allocation.frame_finished("solo", 1, 91)
        self.assertFalse(allocation.should_add_workers(1))
        tail = SmartAllocation([("solo", [1])], started=0)
        self.assertFalse(tail.should_add_workers(1))
