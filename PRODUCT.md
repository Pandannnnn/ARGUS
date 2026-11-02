# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

User-approved React/TypeScript/Vite dashboard with a Python/FastAPI backend. Local WSL2 development; simulation uses ROS 2/PX4/Gazebo.

## Users

A human rescuer/operator reviews reconnaissance proposals, authorizes bounded missions and supervises UAV execution. The researcher evaluates the later SLAM/spatial-memory system.

## Product Purpose

ARGUS is an undergraduate thesis system comparing SLAM effects on spatial-memory accuracy and reconnaissance while keeping agent and memory policies fixed.

## Operating Context

Initial demonstration: controlled report ingestion, real OpenClaw proposal, human approval, validated dispatch, one simulated UAV and inspectable execution. Three-UAV operation and perception arrive later.

## Capabilities and Constraints

Only backend health, shared metadata contracts and a dashboard shell exist at repository setup. Operational controls, live UAV telemetry, detection and SLAM remain planned. Approval belongs to an authenticated operator; the agent never directly controls flight.

## Evidence on Hand

The approved architecture and implementation plan are in `docs/architecture.md` and `planning/`. No real flight, model or perception integration has been demonstrated by this scaffold.
