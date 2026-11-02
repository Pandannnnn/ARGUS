# ADR 0001: Application and research scope

Status: accepted by the project owner on 2026-11-03.

Use one monorepo and one FastAPI application with vertical use-case slices. Use a minimal local React dashboard, SQLite and HTTP polling initially. Preserve a per-UAV ROS/PX4 execution interface independent of agent/model availability.

The near-term deliverable is the real supervised one-UAV workflow. The full roadmap retains three UAVs, source monitoring, interruption recovery, person observations, historical-pose memory revisions and two SLAM pipelines. VLM reasoning, training datasets and scientific conclusions are outside the first implementation.

The agent cannot authorize flight. Operator approval and backend validation are authoritative. Evaluator ground truth is isolated from online decisions. See architecture.md for detailed interfaces and consequences.
