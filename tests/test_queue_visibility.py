"""Public job and worker summaries agree on scheduling state."""
import unittest
import test_farm


class QueueVisibility(unittest.TestCase):
    def test_assignment_and_wait_reasons(self):
        f = test_farm.FarmTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.start_bars_batch(remote_only=True)
        def claim():
            return f.worker_request("/claim", identity="peer", batch=True)
        claim()
        f.request("/update-drain", "update-drain", action="drain")
        first = f.submit_bars(3)
        f.request("/queue-action", "queue", id=first, action="assign", value="peer")
        self.assertIn("draining", f.job(first)["waiting_for"])
        f.request("/update-drain", "update-drain", action="resume")
        f.until(claim)
        worker = f.request("/workers")["workers"][0]
        self.assertEqual(worker["job_id"], first)
        self.assertEqual(worker["job_name"], f.job(first)["name"])
        self.assertIn(worker["name"], f.job(first)["assigned_machines"])
        second = f.submit_bars(1)
        f.request("/queue-action", "queue", id=second, action="assign", value="peer")
        f.until(lambda: "busy" in f.job(second)["waiting_for"])
