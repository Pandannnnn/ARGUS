# Shared contracts

Versioned Pydantic contracts shared by the backend, dashboard (through OpenAPI) and future UAV runtimes:

- `metadata`: health response and common event identity/clock metadata.
- `missions`: proposal, authorization envelope, revision and hash, approval and task plan.
- `executions`: execution command, executor events and the execution state machine.
- `principals`: principal kinds, scopes and rejection results.

All models reject unknown fields and unsupported schema versions. Contracts carry data; they never grant authority. See [interface invariants](../../docs/interfaces.md) and the serialized [fixtures](../../fixtures/contracts/README.md). Observation/pose contracts arrive with their own issues.
