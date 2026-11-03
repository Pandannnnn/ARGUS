---
status: accepted
---

# Scope interruption recovery to the ground link

Model interruption between the coordinator and a UAV executor while the executor's local PX4 connection remains available. Continue only previously approved work within its configured limits. Local executor/control-link failure remains a separate failsafe condition; ground-link recovery does not establish continued flight under every failure mode.

Later observation buffers survive executor restarts and retain stable identities, producer sequences, pose revisions and map sessions. Synchronize batches idempotently with durable contiguous acknowledgements, dependency staging and checksummed artifact receipt. Define buffer limits and storage-full behavior. Reconnection reconciles existing execution state rather than starting another flight. Persistent journals add bookkeeping but preserve observations and command identity across outages and process restarts.

Source: [Q17, Q28 and Q33](../decisions/grilling-record.md).
