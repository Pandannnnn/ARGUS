"""#175: no "database is locked" under live sync and dashboard polling.

In ``combo-live-1`` every "database is locked" came from a writer whose busy timeout (5 s) ran
out. Replaying its sync stream, writers timed out though no write transaction held the lock
longer than 2.9 s: SQLite's busy handler sleeps and retries, so live sync, which starts its
next write transaction straight after each commit, kept taking the lock first. A read-only
view also failed (``KeyError``): its queries each saw the latest commit, so a sighting
committed between two of them had no estimate.

Controlled checks on a file-backed SQLite database; each takes under a second when it passes.
"""

import threading
import time

import pytest
from argus_backend.features.spatial_memory import queries
from argus_backend.infrastructure.database import Database, WriteQueue, lock_for_write
from sqlalchemy import text
from test_dispatch import client, clock, get, tokens  # noqa: F401 (fixtures)
from test_mission_sightings import record_sightings


@pytest.fixture
def database(migrated_url):
    database = Database(migrated_url)
    yield database
    database.dispose()


def test_a_waiting_writer_goes_before_the_holders_next_transaction(database):
    """Live sync's pattern: commit, then at once the next write transaction. The writer that
    was already waiting must get the lock in between, not time out behind the next one."""

    holding, waiter_done = threading.Event(), threading.Event()
    order: list[str] = []
    errors: list[Exception] = []

    def holder() -> None:
        with database.unit_of_work() as session:
            lock_for_write(session)
            holding.set()
            time.sleep(0.5)  # the waiter is now waiting for the write lock
            order.append("holder 1")
        with database.unit_of_work() as session:
            lock_for_write(session)
            order.append("holder 2")
            waiter_done.wait(timeout=10)  # hold until the waiter has its turn or gives up

    def waiter() -> None:
        holding.wait()
        try:
            with database.unit_of_work() as session:
                lock_for_write(session)
                order.append("waiter")
        except Exception as error:  # noqa: BLE001 - reported below
            errors.append(error)
        finally:
            waiter_done.set()

    threads = [threading.Thread(target=holder), threading.Thread(target=waiter)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert errors == []
    assert order == ["holder 1", "waiter", "holder 2"]


def test_writers_without_lock_for_write_wait_their_turn_too(database):
    """An implicit writer (its first INSERT/UPDATE opens the transaction) queues the same way."""

    holding, waiter_done = threading.Event(), threading.Event()
    order: list[str] = []
    errors: list[Exception] = []
    touch = text("UPDATE alembic_version SET version_num = version_num")

    def holder() -> None:
        with database.unit_of_work() as session:
            session.execute(touch)
            holding.set()
            time.sleep(0.5)
            order.append("holder 1")
        with database.unit_of_work() as session:
            session.execute(touch)
            order.append("holder 2")
            waiter_done.wait(timeout=10)

    def waiter() -> None:
        holding.wait()
        try:
            with database.unit_of_work() as session:
                session.execute(touch)
                order.append("waiter")
        except Exception as error:  # noqa: BLE001 - reported below
            errors.append(error)
        finally:
            waiter_done.set()

    threads = [threading.Thread(target=holder), threading.Thread(target=waiter)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert errors == []
    assert order == ["holder 1", "waiter", "holder 2"]


def test_a_failed_write_transaction_gives_up_its_turn(database):
    with pytest.raises(RuntimeError), database.unit_of_work() as session:
        lock_for_write(session)
        raise RuntimeError("rejected")

    done = threading.Event()

    def other() -> None:
        with database.unit_of_work() as session:
            lock_for_write(session)
        done.set()

    threading.Thread(target=other).start()
    assert done.wait(timeout=2)


def test_one_unit_of_work_takes_its_turn_once(database):
    with database.unit_of_work() as session:
        lock_for_write(session)
        lock_for_write(session)  # e.g. dispatch, then assigning the UAV
        session.execute(text("UPDATE alembic_version SET version_num = version_num"))
    with database.unit_of_work() as session:
        lock_for_write(session)


def test_a_writer_that_waited_too_long_fails_and_leaves_the_queue():
    queue = WriteQueue(wait_s=0.1)
    queue.acquire()
    with pytest.raises(TimeoutError):
        queue.acquire()
    queue.release()  # nobody waits any more: the next writer goes at once
    queue.acquire()
    queue.release()


def test_the_sightings_list_reads_one_snapshot_while_sightings_arrive(
    client,  # noqa: F811
    tokens,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    """Sightings committed while the list is being built belong to the next poll, not to a
    half of this one (``combo-live-1``: ``GET /sightings`` answered 500, ``KeyError``)."""

    original = queries.list_observations

    def list_then_receive(session, run_id):
        estimates = original(session, run_id)
        record_sightings(client, tmp_path)  # committed by another unit of work meanwhile
        return estimates

    monkeypatch.setattr(queries, "list_observations", list_then_receive)
    assert get(client, tokens, "/api/v1/sightings") == []
    monkeypatch.setattr(queries, "list_observations", original)
    assert len(get(client, tokens, "/api/v1/sightings")) == 8
