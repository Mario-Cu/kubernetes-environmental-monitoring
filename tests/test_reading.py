import json

import pytest

from envmon.reading import BadReading, Reading

GOOD = {"station": "station-0", "seq": 7, "time_ms": 1000, "temperature": 21.5, "humidity": 40.0}


def test_survives_the_trip() -> None:
    reading = Reading(**GOOD)  # type: ignore[arg-type]
    assert Reading.from_json(reading.to_json()) == reading


def test_line_carries_the_time_of_the_measurement_and_the_delay() -> None:
    line = Reading.from_json(json.dumps(GOOD).encode()).to_line(stored_ms=4500)
    assert line == (
        "environment,station=station-0 temperature=21.5,humidity=40.0,seq=7i,delay_ms=3500i 1000"
    )


def test_a_station_with_a_fast_clock_has_no_negative_delay() -> None:
    assert "delay_ms=0i" in Reading.from_json(json.dumps(GOOD).encode()).to_line(stored_ms=1)


@pytest.mark.parametrize(
    "change",
    [
        {"station": "a b"},
        {"station": "x\nenvironment,station=fake temperature=1 1"},
        {"station": 3},
        {"temperature": "warm"},
        {"temperature": float("nan")},
        {"humidity": float("inf")},
        {"humidity": None},
        {"seq": -1},
        {"seq": 2**63},
        {"time_ms": float("inf")},
        {"time_ms": 2**60},
    ],
)
def test_rejects(change: dict[str, object]) -> None:
    with pytest.raises(BadReading):
        Reading.from_json(json.dumps(GOOD | change).encode())


@pytest.mark.parametrize("payload", [b"", b"{", b"[]", b"5", b"{}", b"\xff"])
def test_rejects_what_is_not_a_reading(payload: bytes) -> None:
    with pytest.raises(BadReading):
        Reading.from_json(payload)
