import http.client
import threading
import time
import urllib.error
from collections.abc import Callable

import pytest

from envmon.ingestor import Ingestor, Rejected
from envmon.reading import Reading


class Database:
    """Stands in for InfluxDB. Fails with each of `errors` first."""

    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.lines: list[str] = []

    def write(self, lines: str) -> None:
        if self.errors:
            raise self.errors.pop(0)
        self.lines += lines.splitlines()


class Broker:
    def __init__(self) -> None:
        self.acked: list[int] = []

    def ack(self, mid: int, qos: int) -> None:
        assert qos == 1
        self.acked.append(mid)


def message(seq: int) -> bytes:
    return Reading("station-0", seq, 1000 + seq, 20.0, 50.0).to_json()


def until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "took too long"
        time.sleep(0.005)


def start(ingestor: Ingestor) -> threading.Thread:
    thread = threading.Thread(target=ingestor.run, daemon=True)
    thread.start()
    return thread


def test_acknowledges_what_it_has_stored() -> None:
    database, broker = Database(), Broker()
    ingestor = Ingestor(database.write, broker.ack)
    ingestor.on_connect()
    for mid in (1, 2, 3):
        ingestor.on_message(message(mid), mid, 1)
    start(ingestor)
    until(lambda: broker.acked == [1, 2, 3])
    ingestor.stop.set()
    assert len(database.lines) == 3


@pytest.mark.parametrize(
    "error",
    [
        ConnectionRefusedError(),
        TimeoutError(),
        http.client.BadStatusLine("half an answer"),
        urllib.error.HTTPError("", 503, "busy", None, None),  # type: ignore[arg-type]
    ],
)
def test_keeps_trying_and_acknowledges_only_after_the_write(error: Exception) -> None:
    broker = Broker()
    database = Database(error, error)
    acked_at_write: list[list[int]] = []

    def write(lines: str) -> None:
        acked_at_write.append(list(broker.acked))
        database.write(lines)

    ingestor = Ingestor(write, broker.ack, retry_seconds=0.01)
    ingestor.on_connect()
    ingestor.on_message(message(1), 1, 1)
    start(ingestor)
    until(lambda: broker.acked == [1])
    ingestor.stop.set()
    assert acked_at_write == [[], [], []]
    assert len(database.lines) == 1


def test_stopping_during_an_outage_leaves_the_reading_with_the_broker() -> None:
    broker = Broker()
    database = Database(*[ConnectionRefusedError()] * 1000)
    ingestor = Ingestor(database.write, broker.ack, retry_seconds=0.01)
    ingestor.on_connect()
    ingestor.on_message(message(1), 1, 1)
    thread = start(ingestor)
    until(lambda: not ingestor.database_ok)
    ingestor.stop.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert broker.acked == []


def test_a_message_from_an_old_connection_is_stored_but_not_acknowledged() -> None:
    database, broker = Database(), Broker()
    ingestor = Ingestor(database.write, broker.ack)
    ingestor.on_connect()
    ingestor.on_message(message(1), 1, 1)
    ingestor.on_disconnect()
    ingestor.on_connect()
    ingestor.on_message(message(2), 9, 1)
    start(ingestor)
    until(lambda: broker.acked == [9])
    ingestor.stop.set()
    assert len(database.lines) == 2


def test_rubbish_is_dropped_and_does_not_block_the_queue() -> None:
    database, broker = Database(Rejected("partial write")), Broker()
    ingestor = Ingestor(database.write, broker.ack)
    ingestor.on_connect()
    ingestor.on_message(b"hello", 1, 1)
    ingestor.on_message(message(2), 2, 1)
    start(ingestor)
    until(lambda: broker.acked == [1, 2])
    ingestor.on_message(message(3), 3, 1)
    until(lambda: broker.acked == [1, 2, 3])
    ingestor.stop.set()
    assert len(database.lines) == 1


def test_ready_only_with_broker_and_database() -> None:
    ingestor = Ingestor(Database().write, Broker().ack)
    assert ingestor.alive and not ingestor.ready
    ingestor.on_connect()
    assert ingestor.ready
    ingestor.database_ok = False
    assert not ingestor.ready
