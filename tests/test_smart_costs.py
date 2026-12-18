"""Synthetic timing traces. No live queues or render assets."""
import unittest

from queuetie import SmartAllocation, smart_shares


class SmartCosts(unittest.TestCase):
    def pair(self, samples, setup=0):
        allocation = SmartAllocation([("a", range(100)), ("b", range(100))], 0)
        elapsed = setup
        for index, seconds in enumerate(samples, 1):
            elapsed += seconds
            allocation.frame_finished("a", 2, 2 * index)
            allocation.frame_finished("b", seconds, elapsed)
        return allocation

    def test_require_both_workers_and_resist_spikes(self):
        for samples in ([50, 2, 50], [2, 2, 50], [50, 2, 2], [2, 50, 2], [2, 2, 2, 2, 50]):
            pair = self.pair(samples)
            self.assertFalse(pair.should_rebalance(300, 0, {"a", "b"}))
        pair = self.pair([25])
        for now in range(4, 50, 2):
            pair.frame_finished("a", 2, now)
        self.assertFalse(pair.should_rebalance(300, 0, {"a", "b"}))

    def test_profitable_split_uses_measured_startup_and_integer_shares(self):
        pair = self.pair([25, 25, 25], setup=40)
        self.assertTrue(pair.should_rebalance(300, 0, {"a", "b"}))
        profiles = list(pair.planned.values())
        self.assertEqual(profiles, [(2, 0), (25, 40)])
        shares = list(smart_shares(profiles, 194))
        self.assertEqual(sum(shares), 194)
        self.assertLess(max(2 * shares[0], 40 + 25 * shares[1]), 97 * 25)
        self.assertFalse(pair.should_rebalance(301, 300, {"a", "b"}))

    def test_short_tail_and_unknown_worker(self):
        events = []
        for count, expected in ((8, False), (100, True)):
            a = SmartAllocation([("a", range(count))], 0,
                                trace=lambda event, **info: events.append((event, info)))
            self.assertFalse(a.should_add_workers(["new"]))
            a.frame_finished("a", 2, 42, .5)
            self.assertEqual(a.should_add_workers(["new"]), expected)
            self.assertEqual(events[-1][1]["change"], expected)
            if expected:
                self.assertEqual(a.planned["new"], (3, 40))
                self.assertTrue(a.should_add_workers(["new"], {"new": 1}))
                self.assertEqual(a.planned["new"], (1, 40))

    def test_prior_overhead_survives_fast_restart(self):
        a = SmartAllocation([("a", range(12))], 0, previous={"a": (2, 40)})
        a.frame_finished("a", 2, 3)
        self.assertFalse(a.should_add_workers(["new"]))

    def test_repeated_small_speed_changes_do_not_restart(self):
        # The previous 10% heuristic would repeatedly split these equal ranges.
        a = SmartAllocation([("a", range(500)), ("b", range(500))], 0)
        for n in range(1, 61):
            a.frame_finished("a", 2, 2 * n)
            a.frame_finished("b", 2.8, 2.8 * n)
            self.assertFalse(a.should_rebalance(2.8 * n, -1000, {"a", "b"}))

    def test_short_speed_change_over_1449_synthetic_frames(self):
        # A controlled trace, not a reconstruction of any production queue.
        # The second lane briefly takes 2.8s instead of 2s. After three
        # frames per lane both machines sustain 2s, with 20s per launch.
        a = SmartAllocation([("a", range(725)), ("b", range(724))], 0)
        for n in range(1, 4):
            a.frame_finished("a", 2, 20 + 2 * n)
            a.frame_finished("b", 2.8, 20 + 2.8 * n)
        remaining = sum(a.remaining.values())
        current = max(722 * 2, 721 * 2.8)
        ideal = remaining / (1 / 2 + 1 / 2.8)
        # Previous speed trigger and weighted dispatch after this boundary.
        self.assertGreater(current - ideal, max(20, current * .1))
        old_fast = 1 + round((remaining - 2) * (1 / 2) / (1 / 2 + 1 / 2.8))
        old_finish = 28.4 + 20 + max(old_fast, remaining - old_fast) * 2
        self.assertFalse(a.should_rebalance(28.4, -1000, {"a", "b"}))
        kept_finish = max(26 + 722 * 2, 28.4 + 721 * 2)
        self.assertLess(kept_finish, old_finish)

    def test_expensive_first_render_counts_towards_reload(self):
        a = SmartAllocation([("a", range(20))], 0)
        a.frame_finished("a", 30, 35)
        for n in range(1, 8):
            a.frame_finished("a", 2, 35 + 2 * n)
        self.assertEqual(a.reload_seconds["a"], 33)
        self.assertFalse(a.should_add_workers(["new"]))
