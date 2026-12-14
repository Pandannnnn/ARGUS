# Shared contracts

Versioned Pydantic contracts shared by the backend, dashboard (through OpenAPI) and future UAV runtimes:

- `metadata`: health response and common event identity/clock metadata.
- `missions`: proposal, authorization envelope, revision and hash, approval, task plan, compiled route and survey patterns (`SurveyRequest`; the resolved `SurveySelection` in the envelope and route, MIS-PAT01). Fields added later are omitted from the serialization while null, so earlier content keeps its hash.
- `executions`: execution command, executor events and the execution state machine.
- `principals`: principal kinds, scopes and rejection results.
- `observations` (M2-OBS01, #84): estimator declarations, pose samples, pose revision batches, session events and estimator measurements (the SLAM adapter records of `docs/slam-interface.md`), immutable observations, observation estimates and, **provisionally** until #93/#94, VLM crop captures and semantic annotations. Their JSON Schemas are committed in `schemas/` (regenerate with `uv run --frozen python scripts/export_contract_schemas.py`); they are not in the backend OpenAPI until an endpoint uses them.

- `evidence` (EVD-CON, #182): atomic claims, site inspections (including failed/no-detection attempts), evidence relations and assessment versions. See [record semantics and limitations](../../docs/evidence-contracts.md). These data contracts do not implement a checker.

All models reject unknown fields and unsupported schema versions. Contracts carry data; they never grant authority. See [interface invariants](../../docs/interfaces.md) and the serialized [fixtures](../../fixtures/contracts/README.md).
