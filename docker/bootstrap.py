"""Explicit, repeatable local-demo initialization; never invoked on backend startup."""

import json
import os
import subprocess
from pathlib import Path

from argus_backend.features.fleet.registry import add_uav
from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.database import Database
from argus_backend.infrastructure.settings import Settings
from argus_contracts import PrincipalKind


def main() -> None:
    os.umask(0o077)
    data = Path(os.environ.get("ARGUS_DATA_DIR", "/data"))
    backend = data / "backend"
    backend.mkdir(parents=True, exist_ok=True)
    backend.chmod(0o700)
    subprocess.run(
        [
            "uv",
            "run",
            "--frozen",
            "--no-sync",
            "alembic",
            "-c",
            "apps/backend/alembic.ini",
            "upgrade",
            "head",
        ],
        check=True,
    )
    settings = Settings.from_environment()
    store = PrincipalStore(settings.principals_file)
    setup_file = data / "setup.json"
    if setup_file.exists():
        saved = json.loads(setup_file.read_text())
        active = {str(r.principal.principal_id) for r in store.load() if r.revoked_at is None}
        if not {saved["agent_principal_id"], saved["operator_principal_id"]} <= active:
            raise RuntimeError("Saved demo identities were revoked; choose a fresh data directory.")
        if not (backend / "executor.token").is_file():
            raise RuntimeError("Executor credential is missing; choose a fresh data directory.")
        print(
            "Database migrated; existing identities, password, feed and executor journal preserved."
        )
        return

    # Never overwrite a manually managed credential store in this storage directory.
    if store.load():
        raise RuntimeError(
            "Credential store already exists without setup.json; choose a fresh directory."
        )
    operator, _ = store.add(PrincipalKind.OPERATOR)
    password = os.environ.get("ARGUS_CONSOLE_PASSWORD", "operator")
    store.set_password("operator", password, principal_id=operator.principal_id)
    agent, _ = store.add(PrincipalKind.AGENT)
    _, executor_key = store.add(PrincipalKind.EXECUTOR, uav_id="uav-1")
    (backend / "executor.token").write_text(executor_key + "\n")
    database = Database(settings.database_url)
    try:
        with database.unit_of_work() as session:
            add_uav(session, "uav-1", model="gz_x500", namespace="uav_1")
    finally:
        database.dispose()
    monitor = json.loads(Path("config/monitors/demo.json").read_text())
    monitor["feed_path"] = str(data / "feed.jsonl")
    (data / "monitor.json").write_text(json.dumps(monitor, indent=2) + "\n")
    (data / "feed.jsonl").touch()
    # qa_readback runs in the backend container, so these are container paths/URLs.
    (data / "console.json").write_text(
        json.dumps({"api_url": "http://backend:8000", "username": "operator", "password": password})
        + "\n"
    )
    setup_file.write_text(
        json.dumps(
            {
                "operator_principal_id": str(operator.principal_id),
                "agent_principal_id": str(agent.principal_id),
            }
        )
        + "\n"
    )
    print("Initialized local demo. Sign in as operator with your configured console password.")


if __name__ == "__main__":
    main()
