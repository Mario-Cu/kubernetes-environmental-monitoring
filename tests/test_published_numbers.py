"""The README and the web demo must say what was recorded."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
DATA = json.loads((ROOT / "demo/data.json").read_text())
NAMES = {
    "mosquitto": "Broker",
    "ingestor": "Ingestor",
    "influxdb": "Database",
    "grafana": "Dashboard",
}


def test_the_table_in_the_readme() -> None:
    rows = re.findall(
        r"^\| (\w+) \| (\d+) \| (\d+) \| (.+?) \| \*\*(\d+)\*\* \|$",
        (ROOT / "README.md").read_text(),
        re.M,
    )
    assert rows == [
        (
            NAMES[r["component"]],
            str(r["taken"]),
            str(r["late"]),
            f"{r['longest_wait_s']} s" if r["late"] else "none",
            str(r["lost"]),
        )
        for r in DATA["runs"]
    ]


def test_the_summaries_match_the_readings() -> None:
    for run in DATA["runs"]:
        delays = [reading[4] for reading in run["readings"]]
        stored = [delay for delay in delays if delay is not None]
        assert (run["taken"], run["stored"]) == (len(delays), len(stored))
        assert run["lost"] == len(delays) - len(stored) == 0
        assert run["late"] == sum(delay > 1000 for delay in stored)
        assert run["longest_wait_s"] == round(max(stored) / 1000, 1)


def test_the_demo_can_play_every_recording() -> None:
    assert {run["component"] for run in DATA["runs"]} == set(NAMES)
    for run in DATA["runs"]:
        states = [state for _, state in run["states"]]
        assert states[0] == states[-1] == "running" and "off" in states
        assert run["length_s"] > run["states"][-1][0]
