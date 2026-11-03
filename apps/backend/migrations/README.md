# Database migrations

Alembic migrations for the backend-owned SQLite database. Configuration: `apps/backend/alembic.ini`; environment: `env.py` (URL from `ARGUS_DATABASE_URL`, default `data/argus.db`).

| Revision | Content |
|---|---|
| `0001_runs` | `runs` identity table (run ID, clock kind, label, UTC creation time). Manifests and events arrive with M1-RUN01. |

Each migration belongs to the issue that defines its contract. Do not add speculative tables for unimplemented slices. Keep one head; the application refuses databases that are not at it.
