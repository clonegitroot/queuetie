"""Validate and summarize a complete paired smart-trace-bench JSONL matrix."""
from collections import defaultdict
import json
from statistics import median
import sys


def summarize(lines):
    traces = defaultdict(list)
    for line in lines:
        row = json.loads(line)
        traces[row["trace"]].append(row)
    expected = {"uniform": 411, "clustered": 411, "alternating": 411, "hidden": 1449}
    if set(traces) != set(expected):
        raise ValueError("Expected uniform, clustered, alternating and hidden traces")
    for trace, count in expected.items():
        rows = traces[trace]
        if len(rows) != 14 or any(row["frames"] != count for row in rows):
            raise ValueError(f"{trace} requires seven complete pairs of {count} frames")
        if len({row["checksum"] for row in rows}) != 1:
            raise ValueError(f"{trace} has different frame checksums")
        for index, row in enumerate(rows):
            trial = index // 2
            mode = ("smart", "super")[(index + trial) % 2]
            if row["mode"] != mode or row["trial"] != trial + 1:
                raise ValueError(f"{trace} has an unexpected mode or trial at row {index + 1}")
        result = {}
        for mode in ("smart", "super"):
            group = [row for row in rows if row["mode"] == mode]
            result[mode] = {
                "wall": median(row["wall"] for row in group),
                "first_pass": median(row["first_pass"] for row in group),
                "launches": median(sum(row["launches"].values()) for row in group),
                "interruptions": median(row["interrupted"] for row in group),
                "idle": {name: median(row["idle"][name] for row in group) for name in group[0]["idle"]},
            }
        change = 100 * (result["super"]["wall"] / result["smart"]["wall"] - 1)
        limit = -10 if trace == "clustered" else 5
        yield dict(trace=trace, checksum=rows[0]["checksum"], **result,
                   change_percent=change, limit_percent=limit, passed=change <= limit)


if __name__ == "__main__":
    results = list(summarize(sys.stdin))
    print(json.dumps(results, indent=2))
    sys.exit(0 if all(row["passed"] for row in results) else 1)
