"""Measure manager capacity with disposable synthetic Blender queues."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import platform
import sqlite3
import statistics
import time

from test_farm import FarmTest
from queue_state import enqueue


def measure(operation, samples=5):
    timings = []
    for _ in range(samples):
        started = time.perf_counter()
        operation()
        timings.append((time.perf_counter() - started) * 1000)
    return round(statistics.median(timings), 2)


def rehearse(count):
    farm = FarmTest()
    gate = None
    try:
        farm.setUp()
        sample = farm.fixture_png()
        farm.stop_process(farm.manager)
        gate = farm.root / "hold-second-frame"
        gate.touch()
        renderer = Path(farm.blender)
        source = renderer.read_text()
        renderer.write_text(source.replace(
            "time.sleep(0.65)",
            f"while frame == 2 and pathlib.Path({str(gate)!r}).exists():\n    time.sleep(0.05)\ntime.sleep(0.65)",
        ))
        queue = farm.root / "queue"
        with closing(sqlite3.connect(queue / "queue.sqlite")) as db, db:
            for index in range(count):
                identifier = f"{index:032x}"
                enqueue(db, identifier, f"Fixture {index}", 1, 1, mode="full", version="5.2.3",
                        step=1, output_format="PNG")
                finished = index % 4 != 0
                db.execute("UPDATE jobs SET state = ? WHERE id = ?",
                           ("Finished" if finished else "Paused", identifier))
                folder = queue / identifier
                folder.mkdir()
                if finished:
                    (folder / "frame_0001.png").write_bytes(sample)
        started = time.perf_counter()
        farm.manager = farm.start_manager()
        startup = (time.perf_counter() - started) * 1000
        assert len(farm.request("/jobs")) == count
        identifier = "0" * 32

        def priority():
            assert farm.request("/queue-action", "queue", id=identifier, action="priority", value=1)["ok"]

        results = {"startup_ms": round(startup, 2),
                   "jobs_ms": measure(lambda: farm.request("/jobs")),
                   "workers_ms": measure(lambda: farm.request("/workers")),
                   "job_progress_ms": measure(lambda: farm.request("/job-progress", id=identifier)),
                   "priority_ms": measure(priority)}
        active = farm.submit("Restart fixture", end=6)
        farm.until(lambda: farm.job(active)["frames"], timeout=25)
        first = queue / active / "frame_0001.png"
        original = first.read_bytes(), first.stat().st_mtime_ns
        with ThreadPoolExecutor(max_workers=4) as readers:
            started = time.perf_counter()
            batch = [readers.submit(farm.request, "/jobs") for _ in range(4)]
            for response in batch:
                assert len(response.result()) == count + 1
            results["four_jobs_reads_ms"] = round((time.perf_counter() - started) * 1000, 2)
        farm.manager.kill()
        farm.manager.wait()
        gate.unlink()
        started = time.perf_counter()
        farm.manager = farm.start_manager()
        results["restart_ms"] = round((time.perf_counter() - started) * 1000, 2)
        farm.until(lambda: farm.job(active)["state"] == "Complete", timeout=25)
        results["restart_to_completion_ms"] = round((time.perf_counter() - started) * 1000, 2)
        assert (first.read_bytes(), first.stat().st_mtime_ns) == original
        frames = sorted((queue / active).glob("frame_*.png"))
        assert len(frames) == 6 and all(frame.read_bytes() == sample for frame in frames)
        assert any(attempt["state"] == "Interrupted" for attempt in farm.request("/attempts", id=active))
        return results
    finally:
        if gate is not None:
            gate.unlink(missing_ok=True)
        farm.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("counts", type=int, nargs="*", default=[100, 1000, 5000])
    args = parser.parse_args()
    if any(not 1 <= count <= 10000 for count in args.counts):
        parser.error("Use a queue size between 1 and 10,000")
    print(platform.platform(), "Python", platform.python_version(), flush=True)
    for count in args.counts:
        print(count, rehearse(count), flush=True)


if __name__ == "__main__":
    main()
