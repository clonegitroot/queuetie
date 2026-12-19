"""Loopback queue benchmark with generated PNGs and controlled render delay.

Run with PYTHONPATH=.:tests from the manager source directory.
Arguments are smart|super|paired, uniform|clustered|alternating|hidden, and repeat count.
"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import sys
import threading
import time
from urllib.error import HTTPError

from render_modules.colorbars import render_image
from test_farm import FarmTest

requested_mode = sys.argv[1]
case = sys.argv[2]
repeats = int(sys.argv[3])
total = 1449 if case == "hidden" else 411
expected = {f: render_image(16, 16, f) for f in range(1, total + 1)}
def complexity(f):
    if case == "clustered":
        return 6 if 104 <= f <= 220 else 1
    if case == "alternating":
        return 3 if f % 2 else 1
    if case == "hidden":
        return 9 if 362 <= f <= 437 else 1
    return 1

paired = requested_mode == "paired"
for run in range(repeats * (2 if paired else 1)):
    trial = run // 2 if paired else run
    mode = ("smart", "super")[(run + trial) % 2] if paired else requested_mode
    farm = FarmTest()
    done = threading.Event()
    release = threading.Event()
    try:
        farm.setUp()
        farm.start_bars_batch(remote_only=True)
        args = {"super_smart": 1} if mode == "super" else {}
        farm.request("/render-settings", "settings", value=-1, **args)
        names = {"trace-a": 1, "trace-b": 2}
        if trial % 2:
            names = dict(zip(names, reversed(list(names.values()))))
        for name in names:
            farm.worker_request("/claim", identity=name, batch=True)

        def worker(name, speed):
            launches = []
            rejected = 0
            idle = 0
            release.wait()
            last = time.monotonic()
            while not done.is_set():
                claim = farm.worker_request("/claim", identity=name, batch=True)
                if not claim:
                    done.wait(.018)
                    continue
                launched = time.monotonic()
                idle += launched - last
                launches.append((launched, len(claim["frames"])))
                time.sleep(.045)
                for frame in claim["frames"]:
                    work = complexity(frame) * .014 / speed
                    time.sleep(work)
                    try:
                        farm.worker_request(f"/frame/{claim['token']}/{frame}", expected[frame],
                                            identity=name, batch=True, seconds=work)
                    except HTTPError as exc:
                        if exc.code != 410:
                            raise
                        rejected += 1
                        break
                last = time.monotonic()
            return launches, rejected, idle + time.monotonic() - last

        with ThreadPoolExecutor(2) as pool:
            lanes = {name: pool.submit(worker, name, speed) for name, speed in names.items()}
            try:
                job = farm.submit_bars(total)
                release.set()
                record = farm.until(lambda: (current := farm.job(job))["state"] == "Complete" and current, timeout=110)
            finally:
                done.set()
                release.set()
            metrics = {name: future.result() for name, future in lanes.items()}
        folder = Path(farm.environment["QUEUETIE_DATA"]) / job
        digest = sha256()
        for f, original in expected.items():
            output = (folder / f"frame_{f:04d}.png").read_bytes()
            assert output == original, f
            digest.update(output)
        logs = [json.loads(line.split("queuetie Smart ", 1)[1]) for line in (folder / "render.log").read_text().splitlines()
                if line.startswith("queuetie Smart ")]
        initial_elapsed = next((entry["elapsed"] for entry in logs if entry["event"] == "batch_end"), None)
        print(json.dumps(dict(mode=mode, trace=case, trial=trial + 1, frames=total, checksum=digest.hexdigest(),
                         workloads=[entry for entry in logs if entry["event"] == "workload"],
                         wall=record["render_ended_at"] - record["render_started_at"], first_pass=initial_elapsed,
                         idle={name: data[2] for name, data in metrics.items()},
                         launches={name: len(data[0]) for name, data in metrics.items()},
                         interrupted=sum(item.get("resize", False) for item in logs if item["event"] == "batch_end"),
                         stale=sum(data[1] for data in metrics.values()))), flush=True)
    finally:
        farm.doCleanups()
