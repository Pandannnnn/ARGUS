---
status: accepted
---

# Separate deterministic CI from real system acceptance

Ordinary CI checks backend/frontend code, versioned interfaces and deterministic agent/executor substitutes without requiring personal model credentials, a simulator or a GPU. As behavior is implemented, test approval/revision enforcement, invalid requests, duplicate delivery, uncertain acknowledgements, durable synchronization and later pose reprojection. Add ROS build checks when ROS packages contain implemented code.

Real OpenClaw/provider/tool access and actual PX4/Gazebo route/landing require separate integration evidence tied to the final commit and retained run. A green foundation test or health endpoint is not vehicle readiness. Start run recording in M1 so inputs, authorization, dispatch and failures remain inspectable. This keeps CI repeatable while retaining meaningful real-system acceptance rather than substituting mocks for the demo.

For the containerized stack ([ADR 0024](0024-containerized-development-and-demo-stack.md)), CI builds the app image and runs these checks in it. The heavy simulation images are verified by hand with real-integration evidence on Windows and macOS.

Source: [Q34, Q38 and Q42](../decisions/grilling-record.md).
