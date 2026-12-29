"""Moves readings from the MQTT broker to InfluxDB without losing any.

A message is acknowledged only after InfluxDB has accepted it. Until then the
broker keeps it, so this process can die at any moment: the broker delivers the
message again and the second write overwrites the first.
"""

from __future__ import annotations

import http.client
import logging
import queue
import signal
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from envmon.reading import BadReading, Reading
from envmon.settings import ALL_READINGS, Settings

log = logging.getLogger("ingestor")

CLIENT_ID = "ingestor"  # fixed: the broker keeps the queue under this name
BATCH = 500


class Rejected(Exception):
    """InfluxDB will never accept this data, so there is no point in retrying."""


def influx_writer(url: str, database: str) -> Callable[[str], None]:
    query = urllib.parse.urlencode({"db": database, "precision": "ms"})

    def write(lines: str) -> None:
        request = urllib.request.Request(f"{url}/write?{query}", data=lines.encode(), method="POST")
        try:
            with urllib.request.urlopen(request, timeout=5):
                pass
        except urllib.error.HTTPError as error:
            if error.code == 400:
                raise Rejected(error.read(300).decode(errors="replace")) from error
            raise

    return write


@dataclass(frozen=True)
class Delivery:
    payload: bytes
    mid: int
    qos: int
    connection: int


class Ingestor:
    def __init__(
        self,
        write: Callable[[str], None],
        ack: Callable[[int, int], Any],
        retry_seconds: float = 1.0,
    ) -> None:
        self.write = write
        self.ack = ack
        self.retry_seconds = retry_seconds
        self.waiting: queue.Queue[Delivery] = queue.Queue()
        self.stop = threading.Event()
        self.connection = 0  # which connection we are on; message ids only make sense within one
        self.connected = False
        self.database_ok = True
        self.last_turn = time.monotonic()

    # Called from the MQTT thread. They must return quickly, or keep-alives are missed.

    def on_connect(self) -> None:
        self.connection += 1
        self.connected = True

    def on_disconnect(self) -> None:
        self.connected = False

    def on_message(self, payload: bytes, mid: int, qos: int) -> None:
        self.waiting.put(Delivery(payload, mid, qos, self.connection))

    # The worker thread.

    def take_batch(self, timeout: float = 1.0) -> list[Delivery]:
        try:
            batch = [self.waiting.get(timeout=timeout)]
        except queue.Empty:
            return []
        while len(batch) < BATCH:
            try:
                batch.append(self.waiting.get_nowait())
            except queue.Empty:
                break
        return batch

    def store(self, batch: list[Delivery]) -> bool:
        """Write the batch, trying until it works. False if asked to stop first."""
        readings = []
        for delivery in batch:
            try:
                readings.append(Reading.from_json(delivery.payload))
            except BadReading as error:
                log.warning("message ignored: %s", error)
        while readings:
            self.last_turn = time.monotonic()
            now = int(time.time() * 1000)
            try:
                self.write("\n".join(reading.to_line(now) for reading in readings))
            except Rejected as error:
                self.database_ok = True
                log.error("InfluxDB rejected %d readings: %s", len(readings), error)
            except (OSError, http.client.HTTPException) as error:  # refused, timed out, 5xx
                if self.database_ok:
                    log.warning("database away, the broker keeps the readings: %s", error)
                self.database_ok = False
                if self.stop.wait(self.retry_seconds):
                    return False
                continue
            else:
                if not self.database_ok:
                    log.info("database back")
                self.database_ok = True
            break
        return True

    def run(self) -> None:
        while not self.stop.is_set():
            self.last_turn = time.monotonic()
            batch = self.take_batch()
            if not self.store(batch):
                return
            for delivery in batch:
                # After a reconnection the broker sends everything unacknowledged
                # again, with ids of its own. An old id could match a new message.
                if delivery.connection == self.connection:
                    self.ack(delivery.mid, delivery.qos)

    @property
    def alive(self) -> bool:
        return time.monotonic() - self.last_turn < 30

    @property
    def ready(self) -> bool:
        return self.connected and self.database_ok


def serve_health(ingestor: Ingestor, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            checks = {"/healthz": ingestor.alive, "/readyz": ingestor.ready}
            ok = checks.get(self.path)
            self.send_response(404 if ok is None else 200 if ok else 503)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def make_client() -> mqtt.Client:
    # clean_session=False: the broker keeps a queue for us while we are away.
    client = mqtt.Client(
        CallbackAPIVersion.VERSION2,
        client_id=CLIENT_ID,
        clean_session=False,
        manual_ack=True,
    )
    client.reconnect_delay_set(min_delay=1, max_delay=2)
    return client


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    settings = Settings()
    client = make_client()
    ingestor = Ingestor(influx_writer(settings.influx_url, settings.influx_db), client.ack)

    def on_connect(_c: mqtt.Client, _u: object, _f: object, reason: Any, _p: object) -> None:
        if reason.is_failure:
            log.error("the broker refused the connection: %s", reason)
            return
        ingestor.on_connect()
        client.subscribe(ALL_READINGS, qos=1)
        log.info("connected to the broker")

    def on_disconnect(*_: object) -> None:
        ingestor.on_disconnect()
        log.warning("broker away")

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = lambda _c, _u, m: ingestor.on_message(m.payload, m.mid, m.qos)
    client.connect_async(settings.mqtt_host, int(settings.mqtt_port), keepalive=10)

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: ingestor.stop.set())
    serve_health(ingestor, int(settings.health_port))
    client.loop_start()
    ingestor.run()
    client.disconnect()
    client.loop_stop()


if __name__ == "__main__":
    main()
