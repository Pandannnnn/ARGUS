# Infrastructure

- `settings.py`: environment configuration (`ARGUS_DATABASE_URL`).
- `database.py`: SQLite engine with durability pragmas, declarative base, `UtcDateTime`, and `Database.unit_of_work()`.
- `migrations.py`: Alembic control and the startup schema-head check.

Planned: scoped authentication and supervised scheduling. Add only what an implemented use case needs.
