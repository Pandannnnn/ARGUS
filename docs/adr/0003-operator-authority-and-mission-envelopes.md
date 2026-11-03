---
status: accepted
---

# Bind operator approval to a versioned mission envelope

The backend derives approval authority from a local operator session/token distinct from agent and executor credentials. Approval binds the exact mission authorization revision and content hash, including permitted area, UAVs, task types and operating limits. Manual missions follow the same review and validation path. A payload claiming to be human establishes no authority.

Validated adaptations may change a separately versioned plan inside the approved envelope; expanding authorization requires fresh operator approval. Recheck current authorization and vehicle conditions before dispatch. Operator abort/return remains available independently of OpenClaw. This permits bounded agentic reconnaissance without either approving every small adjustment or granting the model flight authority.

Source: [Q16, Q27–Q28 and Q40](../decisions/grilling-record.md).
