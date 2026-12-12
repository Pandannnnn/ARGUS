"""SQLite persistence, migration versioning and transaction durability on temporary files."""

import subprocess
import sys
import textwrap
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from argus_backend.app import create_app
from argus_backend.features.runs.models import ClockKind, Run
from argus_backend.features.runs.repository import DuplicateRunError, add_run, get_run
from argus_backend.infrastructure.database import Base, Database
from argus_backend.infrastructure.migrations import (
    SchemaVersionError,
    alembic_config,
    current_revision,
    head_revision,
    require_head,
    upgrade_to_head,
)
from argus_backend.infrastructure.settings import DEFAULT_DATABASE_PATH, Settings
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 11, 3, 8, 0, tzinfo=UTC)


def new_run(session, **overrides):
    """An already-ended run, so storage tests are independent of the one-active-run rule."""

    values = {
        "run_id": uuid4(),
        "clock_kind": ClockKind.SIMULATION,
        "created_at": NOW,
        "ended_at": NOW,
    }
    return add_run(session, **{**values, **overrides})


def test_new_database_upgrades_to_the_single_head(database_url):
    database = Database(database_url)
    try:
        assert current_revision(database.engine) is None
        upgrade_to_head(database_url)
        assert (
            current_revision(database.engine) == head_revision() == "0016_annotation_request_kind"
        )
        require_head(database.engine)
        with database.engine.connect() as connection:
            tables = connection.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
            assert {row[0] for row in tables} == {
                "alembic_version",
                "runs",
                "run_events",
                "model_exchanges",
                "artifacts",
                "missions",
                "mission_revisions",
                "review_decisions",
                "mission_source_reports",
                "uavs",
                "uav_telemetry",
                "route_plans",
                "approvals",
                "executions",
                "execution_events",
                "reports",
                "report_rejections",
                "report_feed_health",
                "agent_analyses",
                "operator_sessions",
                "run_profiles",
                "run_configurations",
                "run_participants",
                "memory_revisions",
                "memory_alignments",
                "memory_frame_links",
                "memory_capture_poses",
                "observations",
                "observation_estimates",
                "crop_captures",
                "semantic_annotations",
                "uav_runtime_reports",
                "frame_captures",
                "frame_annotations",
                "observation_depth_updates",
                "sync_streams",
                "sync_entries",
                "sync_artifacts",
            }
    finally:
        database.dispose()


def test_migrations_match_the_declared_models(migrated_url):
    database = Database(migrated_url)
    try:
        with database.engine.connect() as connection:
            context = MigrationContext.configure(connection)
            assert compare_metadata(context, Base.metadata) == []
    finally:
        database.dispose()


def test_migrations_downgrade_and_reapply(migrated_url):
    config = alembic_config(migrated_url)
    command.downgrade(config, "base")
    database = Database(migrated_url)
    try:
        assert current_revision(database.engine) is None
        command.upgrade(config, "head")
        assert current_revision(database.engine) == head_revision()
    finally:
        database.dispose()


def test_alembic_cli_uses_the_configured_database_url(database_url, tmp_path):
    result = subprocess.run(
        ["alembic", "-c", "apps/backend/alembic.ini", "upgrade", "head"],
        cwd=REPOSITORY_ROOT,
        env={"ARGUS_DATABASE_URL": database_url, "PATH": str(Path(sys.executable).parent)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    database = Database(database_url)
    try:
        assert current_revision(database.engine) == head_revision()
    finally:
        database.dispose()


def test_sqlite_connections_enforce_durability_pragmas(migrated_url):
    database = Database(migrated_url)
    try:
        with database.engine.connect() as connection:
            pragma = lambda name: connection.execute(text(f"PRAGMA {name}")).scalar()  # noqa: E731
            assert pragma("foreign_keys") == 1
            assert pragma("journal_mode") == "wal"
            assert pragma("synchronous") == 2  # FULL
            assert pragma("busy_timeout") == 5000
    finally:
        database.dispose()


def test_duplicate_run_id_is_rejected_not_overwritten(migrated_url):
    database = Database(migrated_url)
    run_id = uuid4()
    try:
        with database.unit_of_work() as session:
            new_run(session, run_id=run_id, label="first")
        with pytest.raises(DuplicateRunError), database.unit_of_work() as session:
            new_run(session, run_id=run_id, label="second")
        with database.unit_of_work() as session:
            assert get_run(session, run_id).label == "first"
    finally:
        database.dispose()


def test_duplicate_run_id_within_one_unit_of_work_is_rejected(migrated_url):
    database = Database(migrated_url)
    run_id = uuid4()
    try:
        with pytest.raises(DuplicateRunError), database.unit_of_work() as session:
            new_run(session, run_id=run_id)
            new_run(session, run_id=run_id)
        with database.unit_of_work() as session:
            assert get_run(session, run_id) is None
    finally:
        database.dispose()


def test_other_integrity_failures_are_not_reported_as_duplicates(migrated_url):
    database = Database(migrated_url)
    try:
        with pytest.raises(IntegrityError, match="CHECK constraint") as raised:
            with database.unit_of_work() as session:
                new_run(session, clock_kind="gps")
        assert not isinstance(raised.value, DuplicateRunError)
    finally:
        database.dispose()


def test_invalid_clock_kind_is_rejected_by_the_schema(migrated_url):
    database = Database(migrated_url)
    try:
        with pytest.raises(Exception, match="CHECK constraint"), database.unit_of_work() as s:
            s.execute(
                text(
                    "INSERT INTO runs (run_id, clock_kind, created_at) "
                    "VALUES (:id, 'gps', '2026-11-03 08:00:00')"
                ),
                {"id": uuid4().hex},
            )
    finally:
        database.dispose()


def test_timestamps_round_trip_as_aware_utc_and_naive_values_are_refused(migrated_url):
    database = Database(migrated_url)
    manila = timezone(timedelta(hours=8))
    try:
        with database.unit_of_work() as session:
            run = new_run(session, created_at=datetime(2026, 11, 3, 16, 0, tzinfo=manila))
            run_id = run.run_id
        with database.unit_of_work() as session:
            assert get_run(session, run_id).created_at == NOW
            assert get_run(session, run_id).created_at.tzinfo is UTC
        with pytest.raises(Exception, match="naive"), database.unit_of_work() as session:
            new_run(session, created_at=datetime(2026, 11, 3, 8, 0))
    finally:
        database.dispose()


def test_committed_state_survives_engine_restart(migrated_url):
    first = Database(migrated_url)
    with first.unit_of_work() as session:
        run_id = new_run(session, label="persisted").run_id
    first.dispose()

    reopened = Database(migrated_url)
    try:
        with reopened.unit_of_work() as session:
            run = get_run(session, run_id)
            assert (run.label, run.clock_kind, run.created_at) == ("persisted", "simulation", NOW)
            assert type(run.clock_kind) is ClockKind
    finally:
        reopened.dispose()


def test_exception_inside_unit_of_work_rolls_back(migrated_url):
    database = Database(migrated_url)
    run_id = uuid4()
    try:
        with pytest.raises(RuntimeError), database.unit_of_work() as session:
            new_run(session, run_id=run_id)
            raise RuntimeError("use case failed after writing")
        with database.unit_of_work() as session:
            assert get_run(session, run_id) is None
    finally:
        database.dispose()


def test_process_killed_mid_transaction_keeps_only_committed_state(migrated_url):
    """A separate process commits one run, then dies inside a second transaction."""

    committed, interrupted = uuid4(), uuid4()
    script = textwrap.dedent(
        f"""
        import os
        from datetime import UTC, datetime
        from uuid import UUID
        from argus_backend.features.runs.models import ClockKind
        from argus_backend.features.runs.repository import add_run
        from argus_backend.infrastructure.database import Database

        database = Database({migrated_url!r})
        now = datetime.now(UTC)
        with database.unit_of_work() as session:
            add_run(session, run_id=UUID({str(committed)!r}),
                    clock_kind=ClockKind.WALL, created_at=now, ended_at=now)
        with database.unit_of_work() as session:
            add_run(session, run_id=UUID({str(interrupted)!r}),
                    clock_kind=ClockKind.WALL, created_at=now)
            session.flush()
            os._exit(17)  # no commit, no cleanup
        """
    )
    result = subprocess.run([sys.executable, "-c", script], check=False, capture_output=True)
    assert result.returncode == 17, result.stderr.decode()

    database = Database(migrated_url)
    try:
        with database.unit_of_work() as session:
            assert get_run(session, committed) is not None
            assert get_run(session, interrupted) is None
            assert session.query(Run).count() == 1
    finally:
        database.dispose()


def test_application_refuses_an_uninitialized_database(database_url):
    with pytest.raises(SchemaVersionError, match="not initialized"):
        with TestClient(create_app(Settings(database_url=database_url))):
            pass
    assert not Path(database_url.removeprefix("sqlite:///")).exists()


def test_application_refuses_a_database_in_a_missing_directory(tmp_path):
    url = f"sqlite:///{tmp_path / 'absent' / 'argus.db'}"
    with pytest.raises(SchemaVersionError, match="not initialized"):
        with TestClient(create_app(Settings(database_url=url))):
            pass


def test_application_refuses_an_empty_database_file(migrated_url):
    config = alembic_config(migrated_url)
    command.downgrade(config, "base")
    with pytest.raises(SchemaVersionError, match="not initialized"):
        with TestClient(create_app(Settings(database_url=migrated_url))):
            pass


def test_application_refuses_an_unknown_schema_revision(migrated_url):
    database = Database(migrated_url)
    try:
        with database.unit_of_work() as session:
            session.execute(text("UPDATE alembic_version SET version_num = '9999_future'"))
    finally:
        database.dispose()
    with pytest.raises(SchemaVersionError, match="unknown revision '9999_future'"):
        with TestClient(create_app(Settings(database_url=migrated_url))):
            pass


def test_application_starts_on_a_migrated_database(settings):
    with TestClient(create_app(settings)) as client:
        assert isinstance(client.app.state.database, Database)


def test_default_database_and_sqlite_sidecars_are_git_ignored():
    relative = DEFAULT_DATABASE_PATH.relative_to(REPOSITORY_ROOT)
    paths = [str(relative), f"{relative}-wal", f"{relative}-shm", "data/runs/sim/a.sqlite"]
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", *paths],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.stdout.split() == paths
