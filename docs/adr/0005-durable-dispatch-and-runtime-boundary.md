---
status: accepted
---

# Persist execution identity and keep flight loops local

Persist an execution ID and dispatch record before delivery. Retries reuse that identity; the assigned executor durably recognizes duplicates. Lost acknowledgement produces an explicit uncertain state and reconciliation rather than a new execution. Receipt, execution start and completion are distinct events. This provides duplicate suppression, not an exactly-once physical-execution guarantee across arbitrary failures.

Use HTTP/REST and low-rate polling for application traffic, task retrieval and telemetry summaries. Keep ROS 2/PX4 control and heartbeat loops inside the UAV runtime, independent of model calls or HTTP availability. This accepts polling latency and persistent recovery bookkeeping in exchange for a smaller integration surface and protection against retry-induced duplicate missions.

Source: [Q28–Q29 and Q34](../decisions/grilling-record.md).
