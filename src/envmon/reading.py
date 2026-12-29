"""One measurement: how it travels over MQTT and how it is written to InfluxDB."""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass

_STATION = re.compile(r"[A-Za-z0-9_-]{1,64}")


class BadReading(ValueError):
    """The message is not a reading. Retrying will not fix it."""


@dataclass(frozen=True)
class Reading:
    station: str
    seq: int  # counts up by one, so a hole in the numbers is a lost reading
    time_ms: int  # when it was measured, not when it was stored
    temperature: float
    humidity: float

    def to_json(self) -> bytes:
        return json.dumps(asdict(self), separators=(",", ":")).encode()

    @classmethod
    def from_json(cls, payload: bytes) -> Reading:
        try:
            data = json.loads(payload)
            reading = cls(
                station=data["station"],
                seq=int(data["seq"]),
                time_ms=int(data["time_ms"]),
                temperature=float(data["temperature"]),
                humidity=float(data["humidity"]),
            )
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            raise BadReading(f"not a reading: {error!r}") from error
        if not isinstance(reading.station, str) or not _STATION.fullmatch(reading.station):
            raise BadReading("bad station name")
        if not (math.isfinite(reading.temperature) and math.isfinite(reading.humidity)):
            raise BadReading("measurement is not a finite number")
        if not (0 <= reading.seq < 2**63 and 0 <= reading.time_ms < 2**43):
            raise BadReading("sequence number or time out of range")
        return reading

    def to_line(self, stored_ms: int) -> str:
        """InfluxDB line protocol.

        The station and the time identify a point, so writing the same reading
        twice overwrites it instead of duplicating it.
        """
        delay = max(0, stored_ms - self.time_ms)
        return (
            f"environment,station={self.station} "
            f"temperature={self.temperature},humidity={self.humidity},"
            f"seq={self.seq}i,delay_ms={delay}i {self.time_ms}"
        )
