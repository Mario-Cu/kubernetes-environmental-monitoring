"""A simulated weather station: measures on a fixed schedule and publishes over MQTT.

Readings are published with QoS 1. While the broker is away they wait in this
process's memory and are sent, in order, when it comes back.
"""

from __future__ import annotations

import logging
import signal
import threading
import time

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from envmon.reading import Reading
from envmon.settings import TOPIC, Settings
from envmon.weather import Weather

log = logging.getLogger("station")

# More than five hours at one reading per second, and well within the memory limit
# of the pod. Beyond this, new readings are dropped.
MAX_WAITING = 20_000


def place_of(station: str) -> int:
    """station-2 is place 2: a StatefulSet numbers its pods."""
    suffix = station.rpartition("-")[2]
    return int(suffix) if suffix.isdecimal() else 0


def make_client(station: str) -> mqtt.Client:
    client = mqtt.Client(CallbackAPIVersion.VERSION2, client_id=station)
    client.max_queued_messages_set(MAX_WAITING)
    client.reconnect_delay_set(min_delay=1, max_delay=2)
    client.on_connect = lambda *_: log.info("connected to the broker")
    client.on_disconnect = lambda *_: log.warning("broker away, keeping readings here")
    return client


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    settings = Settings()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    client = make_client(settings.station)
    client.connect_async(settings.mqtt_host, int(settings.mqtt_port), keepalive=10)
    client.loop_start()

    weather = Weather(place_of(settings.station), float(settings.day_seconds))
    topic = TOPIC.format(station=settings.station)
    interval = float(settings.interval)
    seq = 0
    due = time.time()
    while not stop.wait(max(0.0, due - time.time())):
        now = time.time()
        temperature, humidity = weather.at(now)
        reading = Reading(settings.station, seq, int(now * 1000), temperature, humidity)
        payload = reading.to_json()
        info = client.publish(topic, payload, qos=1)
        if info.rc == mqtt.MQTT_ERR_QUEUE_SIZE:
            log.error("memory full, reading %d dropped", seq)
        # The log is the reference that scripts/outage.py compares the database with.
        print(payload.decode(), flush=True)
        seq += 1
        due += interval

    client.disconnect()
    client.loop_stop()


if __name__ == "__main__":
    main()
