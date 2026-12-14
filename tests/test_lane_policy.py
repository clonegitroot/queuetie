"""Recheck hard assignment constraints and preserve healthy leases."""
from pathlib import Path
import time
import unittest
import test_farm
from render_modules.colorbars import render_image


class LanePolicy(unittest.TestCase):
    def setUp(self):
        f = self.farm = test_farm.FarmTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.start_bars_batch(remote_only=True)
        f.request("/render-settings", "settings", value=-1)

    def claim(self, worker):
        return self.farm.worker_request("/claim", identity=worker, batch=True)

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

    def test_smart_finisher_pulls_unleased_work(self):
        f = self.farm
        for worker in ("fast", "slow"):
            self.claim(worker)
        job = f.submit_bars(80)
        fast = f.until(lambda: self.claim("fast"))
        slow = f.until(lambda: self.claim("slow"))
        seen = set()

        def deliver(worker, task):
            for frame in task["frames"]:
                self.assertNotIn(frame, seen)
                f.worker_request(f"/frame/{task['token']}/{frame}", render_image(16, 16, frame),
                                 identity=worker, batch=True)
                seen.add(frame)

        deliver("fast", fast)
        extra = f.until(lambda: self.claim("fast"))
        self.assertTrue(set(extra["frames"]).isdisjoint(slow["frames"]))
        f.worker_request("/heartbeat/" + slow["token"], identity="slow", batch=True)
        deliver("slow", slow)
        deliver("fast", extra)
        deadline = time.monotonic() + 25
        while len(seen) < 80:
            self.assertLess(time.monotonic(), deadline)
            for worker in ("fast", "slow"):
                task = self.claim(worker)
                if task:
                    deliver(worker, task)
            time.sleep(.05)
        f.until(lambda: f.job(job)["state"] == "Complete")
        self.assertEqual(seen, set(range(1, 81)))
        folder = Path(f.environment["QUEUETIE_DATA"]) / job
        for frame in seen:
            self.assertEqual((folder / f"frame_{frame:04d}.png").read_bytes(), render_image(16, 16, frame))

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
        extra = f.until(lambda: self.claim("b"))
        self.assertIsNone(self.claim("a"))
        self.assertEqual(extra["scene"], job)
        self.assertEqual(min(extra["frames"]), 17)
        f.request("/queue-action", "queue", id=job, action="pause")


class SmartSizing(unittest.TestCase):
    def test_large_startup_cost_limits_reloads(self):
        from queuetie import SmartRemainder
        remainder = SmartRemainder(list(range(936)), 2)
        first = remainder.take(32, 72, 32)
        second = remainder.take(32, 72, 32)
        self.assertEqual(len(first), 468)
        self.assertEqual(first + second, list(range(936)))
        self.assertTrue(remainder.empty())

    def test_fast_lane_grows_and_slow_lane_shrinks(self):
        from queuetie import SmartRemainder
        remainder = SmartRemainder(list(range(936)), 2)
        self.assertEqual(len(remainder.take(32, 32, 32)), 64)
        self.assertEqual(len(remainder.take(32, 480, 480)), 8)
