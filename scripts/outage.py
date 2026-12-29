#!/usr/bin/env python3
"""Turn off one part of the running platform and count the readings that get lost.

    python scripts/outage.py ingestor mosquitto influxdb grafana
    python scripts/outage.py ingestor --delete          delete the pod instead
    python scripts/outage.py all --record demo/data.json

Every station logs each reading it takes. That log is compared with what ended up
in InfluxDB, reading by reading and value by value. Needs only kubectl.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import subprocess
import sys
import threading
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

NAMESPACE = "environment"
WORKLOADS = {
    "mosquitto": "statefulset/mosquitto",
    "ingestor": "deployment/ingestor",
    "influxdb": "statefulset/influxdb",
    "grafana": "deployment/grafana",
}
Key = tuple[str, int]
Point = dict[str, float]


def kubectl(*args: str) -> str:
    command = ["kubectl", "--namespace", NAMESPACE, *args]
    done = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(command)}: {done.stderr.strip()}")
    return done.stdout


def state_of(pods: list[dict[str, Any]]) -> str:
    """running, starting or off, from what Kubernetes says about the pods."""
    present = [p for p in pods if "deletionTimestamp" not in p["metadata"]]
    for pod in present:
        conditions = pod["status"].get("conditions", [])
        if any(c["type"] == "Ready" and c["status"] == "True" for c in conditions):
            return "running"
    return "starting" if present else "off"


class Watcher(threading.Thread):
    """Notes every change of state of one workload while the test runs."""

    def __init__(self, component: str) -> None:
        super().__init__(daemon=True)
        self.component = component
        self.changes: list[tuple[float, str]] = []
        self.done = threading.Event()

    def run(self) -> None:
        while not self.done.is_set():
            pods = json.loads(kubectl("get", "pods", "-l", f"app={self.component}", "-o", "json"))
            state = state_of(pods["items"])
            if not self.changes or self.changes[-1][1] != state:
                self.changes.append((time.time(), state))
            self.done.wait(0.25)


def parse_log(text: str, first_ms: int, last_ms: int) -> dict[Key, Point]:
    readings = {}
    for line in text.splitlines():
        if not line.startswith("{"):
            continue
        r = json.loads(line)
        if first_ms <= r["time_ms"] < last_ms:
            readings[(r["station"], r["seq"])] = {
                "time_ms": r["time_ms"],
                "temperature": r["temperature"],
                "humidity": r["humidity"],
            }
    return readings


def parse_csv(text: str) -> dict[Key, Point]:
    return {
        (row["station"], int(row["seq"])): {
            "time_ms": int(row["time"]),
            "temperature": float(row["temperature"]),
            "humidity": float(row["humidity"]),
            "delay_ms": int(row["delay_ms"]),
        }
        for row in csv.DictReader(io.StringIO(text))
    }


def missing(taken: dict[Key, Point], stored: dict[Key, Point]) -> list[Key]:
    """Readings that are not in the database, or are there with other values."""
    return [
        key
        for key, reading in taken.items()
        if key not in stored or any(stored[key][name] != reading[name] for name in reading)
    ]


def stations() -> list[str]:
    return kubectl("get", "pods", "-l", "app=station", "-o", "name").split()


def taken_between(first_ms: int, last_ms: int) -> dict[Key, Point]:
    since = datetime.fromtimestamp(first_ms / 1000 - 5, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    taken: dict[Key, Point] = {}
    for pod in stations():
        taken |= parse_log(kubectl("logs", pod, f"--since-time={since}"), first_ms, last_ms)
    return taken


def stored_between(first_ms: int, last_ms: int) -> dict[Key, Point]:
    query = (
        "SELECT station, seq, temperature, humidity, delay_ms FROM environment "
        f"WHERE time >= {first_ms}ms AND time < {last_ms}ms"
    )
    influx = ("influx", "-database", "environment", "-precision", "ms", "-format", "csv")
    return parse_csv(kubectl("exec", "influxdb-0", "--", *influx, "-execute", query))


def restarts() -> dict[str, str]:
    path = r"jsonpath={range .items[*]}{.metadata.uid}={.status.containerStatuses[0].restartCount} "
    return dict(
        p.split("=")
        for p in kubectl("get", "pods", "-l", "app=station", "-o", path + "{end}").split()
    )


def run(component: str, before: float, down: float, after: float, delete: bool) -> dict[str, Any]:
    workload = WORKLOADS[component]
    same_stations = restarts()
    watcher = Watcher(component)
    watcher.start()
    start = time.time()
    try:
        time.sleep(before)
        off = time.time()
        if delete:
            kubectl("delete", "pod", "-l", f"app={component}", "--wait=false")
        else:
            kubectl("scale", workload, "--replicas=0")
            time.sleep(max(0.0, off + down - time.time()))
    finally:
        if not delete:
            kubectl("scale", workload, "--replicas=1")
    on = time.time()
    kubectl("rollout", "status", workload, "--timeout=90s")
    time.sleep(after)
    end = time.time()
    watcher.done.set()
    watcher.join()

    first_ms, last_ms = int(start * 1000), int(end * 1000)
    taken = taken_between(first_ms, last_ms)
    for _ in range(20):  # the last readings may still be on their way
        stored = stored_between(first_ms, last_ms)
        lost = missing(taken, stored)
        if not lost:
            break
        time.sleep(1)
    if restarts() != same_stations:
        raise RuntimeError("a station restarted during the test, so its log is incomplete")
    if not taken:
        raise RuntimeError("the stations took no readings")

    back = [t for t, state in watcher.changes if state == "running" and t > off + 0.5]
    waited = [p["delay_ms"] for p in stored.values()]
    return {
        "component": component,
        "deleted": delete,
        "taken": len(taken),
        "stored": len(taken) - len(lost),
        "lost": len(lost),
        "late": sum(d > 1000 for d in waited),
        "longest_wait_s": round(max(waited, default=0) / 1000, 1),
        "ready_after_s": round(back[0] - (off if delete else on), 1) if back else None,
        "start_ms": first_ms,
        "length_s": round(end - start, 2),
        "states": [[round(max(0.0, t - start), 2), state] for t, state in watcher.changes],
        "readings": [
            [
                station,
                round(p["time_ms"] / 1000 - start, 2),
                p["temperature"],
                p["humidity"],
                stored.get((station, seq), {}).get("delay_ms"),
            ]
            for (station, seq), p in sorted(taken.items(), key=lambda item: item[1]["time_ms"])
        ],
    }


def table(results: Iterable[dict[str, Any]]) -> str:
    rows = [("", "Taken", "Lost", "Arrived late", "Longest wait", "Ready again in")]
    for r in results:
        ready = "?" if r["ready_after_s"] is None else f"{r['ready_after_s']} s"
        numbers = (str(r["taken"]), str(r["lost"]), str(r["late"]), f"{r['longest_wait_s']} s")
        rows.append((r["component"], *numbers, ready))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return "\n".join(
        "  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)) for row in rows
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("components", nargs="+", choices=[*WORKLOADS, "all"])
    parser.add_argument(
        "--delete", action="store_true", help="delete the pod instead of stopping it"
    )
    parser.add_argument("--before", type=float, default=8, help="seconds before the outage")
    parser.add_argument("--down", type=float, default=30, help="seconds switched off")
    parser.add_argument("--after", type=float, default=12, help="seconds after it is back")
    parser.add_argument("--record", type=Path, help="save the runs for the web demo")
    args = parser.parse_args()

    components = list(WORKLOADS) if "all" in args.components else args.components
    results = []
    for component in components:
        print(f"{'Deleting' if args.delete else 'Switching off'} {component}", file=sys.stderr)
        results.append(run(component, args.before, args.down, args.after, args.delete))
    print(table(results))
    if args.record:
        version = json.loads(kubectl("version", "-o", "json"))["serverVersion"]["gitVersion"]
        recorded = datetime.now(UTC).date().isoformat()
        data = {"recorded": recorded, "kubernetes": version, "runs": results}
        args.record.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    return 1 if any(r["lost"] for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
