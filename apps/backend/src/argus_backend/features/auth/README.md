# Auth

Status: implemented for M1-AUTH01.

- `GET /api/v1/auth/whoami`: the authenticated principal (kind, scopes, bound UAV). Never echoes the credential.

Credential storage, bearer authentication and the `require_scope` / `require_executor_for` dependencies live in `infrastructure/auth.py`; feature routes depend on them. Principals are managed with `argus-admin principals …`.
