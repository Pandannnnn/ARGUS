# Interface ownership

Read [project terms](../GLOSSARY.md), [operator authority](adr/0003-operator-authority-and-mission-envelopes.md), [OpenClaw boundaries](adr/0004-openclaw-objectives-and-scoped-tools.md) and [durable dispatch](adr/0005-durable-dispatch-and-runtime-boundary.md) for the decisions behind these contracts. M1 implements only the initial supervised one-UAV path; later observation/synchronization interfaces remain planned.

Only `GET /api/v1/health` exists now. It returns `{ "status": "ok", "mode": "scaffold" }` and is unrelated to vehicle readiness.

`argus_contracts.EventMetadata` establishes versioned event identity, run identity, producer sequence, an optional nonnegative simulation timestamp and an aware wall-clock timestamp. It confers no mission authority.

The mission/report/executor endpoints and events in docs/architecture.md are planned interfaces. Their implementation issues must specify schema versions, principal permissions, expected mission revisions, rejection reasons, acknowledgement meaning and idempotency behavior before exposing them.

Use HTTP and low-rate polling for application traffic. The executor's ROS/PX4 control loop remains independent of network/model waits. Slow inference belongs to supervised work with persistent status.

Future mission approval binds the immutable authorization revision; bounded adaptations have separately versioned plans. New authorization scope requires new approval. Duplicate execution delivery reuses one execution ID; uncertain acknowledgements require reconciliation.

Backend OpenAPI is the source for frontend transport types. Native ROS messages are translated by runtime adapters, with contract tests for frame, timestamp and identity fields.

The approved later-milestone [VLM revision](decisions/vlm-plan-revision.md) adds asynchronous crop/context descriptions, annotation status/provenance, local durability and qualified model selection. Geometry owns coordinates/association. Ground-link loss preserves local inference; replay reuses fixed visual outputs. These remain planned contracts, not implemented capabilities.
