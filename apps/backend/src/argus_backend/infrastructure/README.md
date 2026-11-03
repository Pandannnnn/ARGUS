# Infrastructure

- `settings.py`: environment configuration (`ARGUS_DATABASE_URL`, `ARGUS_PRINCIPALS_FILE`).
- `database.py`: SQLite engine with durability pragmas, declarative base, `UtcDateTime`, and `Database.unit_of_work()`.
- `migrations.py`: Alembic control and the startup schema-head check.
- `auth.py`: hashed per-principal credential store, bearer authentication, `require_scope` and `require_executor_for` dependencies.
- `rejections.py`: `RejectionError` and the handler that returns `RejectionResult` bodies.

Planned: supervised scheduling. Add only what an implemented use case needs.
