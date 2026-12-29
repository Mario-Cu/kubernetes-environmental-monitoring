"""The outage test has to notice a lost reading, or its zeros mean nothing."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from outage import missing, parse_csv, parse_log, state_of

LOG = "\n".join(
    [
        "connected to the broker",
        *(
            json.dumps(
                {
                    "station": "station-0",
                    "seq": s,
                    "time_ms": s * 1000,
                    "temperature": 20.5,
                    "humidity": 50,
                }
            )
            for s in range(5)
        ),
    ]
)
HEADER = "name,time,station,seq,temperature,humidity,delay_ms\n"


def test_reads_only_the_window() -> None:
    assert [seq for _, seq in parse_log(LOG, 1000, 4000)] == [1, 2, 3]


def test_finds_lost_and_altered_readings() -> None:
    taken = parse_log(LOG, 1000, 4000)
    stored = parse_csv(
        HEADER
        + "environment,1000,station-0,1,20.5,50,3\n"
        + "environment,3000,station-0,3,21.5,50,3\n"
    )
    assert missing(taken, stored) == [("station-0", 2), ("station-0", 3)]


def test_nothing_missing() -> None:
    stored = parse_csv(HEADER + "environment,1000,station-0,1,20.5,50,3\n")
    assert missing(parse_log(LOG, 1000, 2000), stored) == []


def test_state() -> None:
    ready = {"metadata": {}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}
    leaving = {"metadata": {"deletionTimestamp": "now"}, "status": ready["status"]}
    pending: dict[str, object] = {"metadata": {}, "status": {}}
    assert state_of([]) == state_of([leaving]) == "off"
    assert state_of([leaving, pending]) == "starting"
    assert state_of([leaving, ready]) == "running"
