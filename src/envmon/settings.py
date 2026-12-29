"""Settings come from environment variables, set in the Kubernetes manifests."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return field(default_factory=lambda: os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    mqtt_host: str = _env("MQTT_HOST", "localhost")
    mqtt_port: str = _env("MQTT_PORT", "1883")
    influx_url: str = _env("INFLUX_URL", "http://localhost:8086")
    influx_db: str = _env("INFLUX_DB", "environment")
    station: str = _env("STATION", "station-0")
    interval: str = _env("INTERVAL_SECONDS", "1")
    day_seconds: str = _env("DAY_SECONDS", "300")
    health_port: str = _env("HEALTH_PORT", "8080")


TOPIC = "environment/{station}/reading"
ALL_READINGS = "environment/+/reading"
