"""Synthetic timing traces. No live queues or render assets."""
import unittest

from queuetie import (FrameCosts, SmartAllocation, complexity_batches, grouped_sample_batches,
                      smart_shares, super_smart_sample_plan)


class SmartCosts(unittest.TestCase):
    def test_analysis_skips_short_test_and_single_worker_jobs(self):
        full = dict(start=1, end=45, frame_step=1, mode="full", batch_size=-1, super_smart=True)
        for job, lanes in ((dict(full, end=10), 2), (dict(full, mode="test"), 2), (full, 1)):
            with self.subTest(job=job, lanes=lanes):
                self.assertIsNone(super_smart_sample_plan(job, range(1, job["end"] + 1), {}, lanes))

    def test_calibration_discounts_cut_and_detects_reversed_worker_order(self):
        gpu, cpu = ("A", "GPU"), ("B", "CPU")
        observations = {frame: (*worker, seconds)
                        for start, left, right in ((1, 8, 4), (31, 6, 3), (61, 2, 1), (91, 4, 30))
                        for frame, worker, seconds in ((start, gpu, left), (start + 1, cpu, right))}
        costs = FrameCosts(range(1, 120), observations, {gpu: 2, cpu: 8})
        self.assertEqual(costs.speeds, {gpu: 1, cpu: 2})
        self.assertEqual(costs.estimate(32), (6, "measured", 1.0))
        ambiguous = FrameCosts(range(1, 120), dict(list(observations.items())[:4]), {gpu: 2, cpu: 8})
        self.assertFalse(ambiguous.reliable)

    def test_reversed_pairs_reject_alternating_complexity_as_worker_speed(self):
        workers = [("a", "A", "CPU"), ("b", "B", "CPU")]
        selected = [frame for start in range(1, 81, 10) for frame in (start, start + 1)]
        observations = {
            frame: (worker.upper(), "CPU", (6 if frame % 2 else 1) / (2 if worker == "a" else 1))
            for worker, frames in grouped_sample_batches(selected, workers, 1)
            for frame in frames
        }
        costs = FrameCosts(range(1, 100), observations)
        self.assertFalse(costs.reliable)

    def test_alternation_compares_like_positions_on_stepped_ranges(self):
        frames = range(7, 829, 2)
        workers = [("a", "A", "CPU"), ("b", "B", "CPU")]
        selected = [frames[i] for i in (0, 1, 136, 137, 205, 273, 274, 409, 410)]
        for speed in ({"a": 1, "b": 2}, {"a": 2, "b": 1}):
            observations = {
                f: (key.upper(), "CPU", (3 if frames.index(f) % 2 == 0 else 1) / speed[key])
                for key, batch in grouped_sample_batches(selected, workers, 2) for f in batch
            }
            costs = FrameCosts(frames, observations)
            self.assertEqual(costs.pattern, "alternating")
            self.assertEqual(costs.speeds["B", "CPU"], speed["b"] / speed["a"])
            self.assertEqual(costs.estimate(frames[20])[0], 3 / speed["a"])
            self.assertEqual(costs.estimate(frames[21])[0], 1 / speed["a"])
            self.assertFalse(costs.reliable)
            # Later ordinary production no longer alternates.
            for f in frames[10:30]:
                observations[f] = ("A", "CPU", 1)
            self.assertNotEqual(FrameCosts(frames, observations).pattern, "alternating")

    def test_alternation_needs_multiple_workers_and_consistent_contrast(self):
        frames = range(1, 100)
        one = {i: ("A", "CPU", 3 if i % 2 else 1) for i in range(1, 9)}
        self.assertEqual(FrameCosts(frames, one).pattern, "uncertain")
        one.update({i: ("B", "CPU", 1 if i % 2 else 3) for i in range(21, 29)})
        self.assertNotEqual(FrameCosts(frames, one).pattern, "alternating")

    def test_cycle_profile_separates_setup_and_limits_delivery_outliers(self):
        frames = range(1, 21)
        batches = [("a", [1, 4, 5, 8]), ("b", [2, 3, 6, 7])]
        executors = [("a", "A", "CPU"), ("b", "B", "CPU")]
        wave = SmartAllocation(batches, 0, executors=executors)
        for key, batch in batches:
            now = 40
            for index, frame in enumerate(batch):
                seconds = (3 if frame % 2 else 1) / (2 if key == "b" else 1)
                now += seconds + (0, .5, 20, .5)[index]
                wave.frame_finished(key, seconds, now, frame=frame)
        profiles = wave.sample_profiles(frames)
        self.assertEqual(profiles["a"], (2.5, 40))
        self.assertEqual(profiles["b"], (1.5, 40))

    def test_eta_tracks_the_longest_assigned_tail_and_live_opt_out(self):
        frames = range(1, 21)
        observations = {i: ("A", "CPU", 1) if i % 2 else ("B", "CPU", 2) for i in range(1, 9)}
        lanes = [("fast", [9, 10]), ("slow", list(range(11, 21)))]
        allocation = SmartAllocation(lanes, 0, costs=FrameCosts(frames, observations),
                                     executors=[("fast", "A", "CPU"), ("slow", "B", "CPU")])
        self.assertEqual(allocation.predicted_tail(12), 20)
        self.assertIsNone(allocation.predicted_tail(11))
        for i in range(3):
            allocation.frame_finished("slow", 2, 3 * (i + 1), frame=11 + i)
        self.assertEqual(allocation.predicted_tail(9), 21)
        allocation.set_analysis_active(False)
        self.assertIsNone(allocation.predicted_tail(9))
        allocation.set_analysis_active(True)
        allocation.worker_lost("slow")
        self.assertIsNone(allocation.predicted_tail(9))

    def test_cost_aware_batches_use_calibrated_worker_for_cluster(self):
        fast, slow = ("A", "GPU"), ("B", "CPU")
        executors = [("fast", *fast), ("slow", *slow)]
        frames = range(1, 181)
        observations = {frame: (*fast, 2.0) if frame % 2 else (*slow, 4.0)
                        for frame in (1, 2, 11, 12, 31, 32, 59, 60)}
        observations.update({frame: (*fast, .5) for frame in (61, 90, 120, 150, 180)})
        costs = FrameCosts(frames, observations)
        available = [frame for frame in frames if frame not in observations]
        regular = [("fast", available[:112]), ("slow", available[112:])]
        plan = dict(complexity_batches(costs, available, executors, regular, {"fast": 3, "slow": 3}))
        self.assertEqual(sorted(plan["fast"] + plan["slow"]), available)
        def end_time(batches):
            return 3 + max(sum((4 if frame <= 60 else 1) / speed for frame in batches[worker])
                           for worker, speed in (("fast", 2), ("slow", 1)))
        self.assertLess(end_time(plan), end_time(dict(regular)) * .90)
        delayed = dict(complexity_batches(costs, available, executors, regular, {}, {"fast": 5}))
        self.assertLess(len(delayed["fast"]), len(plan["fast"]))
        self.assertEqual(sorted(delayed["fast"] + delayed["slow"]), available)
        uniform = FrameCosts(frames, {frame: (*fast, 1) if frame % 2 else (*slow, 2)
                                     for frame in (1, 2, 11, 12, 31, 32, 59, 60)})
        self.assertEqual(complexity_batches(uniform, available, executors, regular, {}), regular)

    def test_heavy_production_frames_preserve_the_fast_workers_ranking(self):
        fast, slow = ("A", "GPU"), ("B", "CPU")
        observations = {frame: (*worker, seconds)
                        for start, work in ((1, 1), (20, 1), (40, 4), (60, 4))
                        for frame, worker, seconds in ((start, fast, work), (start + 1, slow, 2 * work))}
        costs = FrameCosts(range(1, 90), observations)
        lanes = [("fast", range(42, 59)), ("slow", range(12, 19))]
        allocation = SmartAllocation(lanes, 0, costs=costs, executors=[("fast", *fast), ("slow", *slow)])
        forecasts = allocation.forecasts("fast", [42, 43, 44])
        for number in range(3):
            allocation.frame_finished("fast", 4, 20 + 4 * number, frame=42 + number)
            allocation.frame_finished("slow", 2, 20 + 2 * number, frame=12 + number)
        self.assertEqual(forecasts, [(42, 4), (43, 4), (44, 4)])
        self.assertLess(max(allocation.samples["fast"]), min(allocation.samples["slow"]))
        self.assertEqual(allocation.remaining_count(), 18)

    def test_later_production_observation_reveals_hidden_1449_frame_spike(self):
        frames = range(1, 1450)
        fast, slow = ("A", "GPU"), ("B", "CPU")
        observations = {frame: (*fast, 1) for frame in (1, 484, 966, 1449)}
        costs = FrameCosts(frames, observations)
        self.assertEqual(costs.estimate(400)[0], 1)
        costs.observe(400, fast, 5)
        self.assertGreater(costs.estimate(401)[0], 4)
        lanes = grouped_sample_batches([1, 3, 151, 153, 301, 303, 449],
                                       [("fast", *fast), ("slow", *slow)], 2)
        self.assertEqual(lanes, [("fast", [1, 153, 301, 449]), ("slow", [3, 151, 303])])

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
