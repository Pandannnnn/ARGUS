---
status: accepted
---

# Give OpenClaw structured objectives and narrow tools

OpenClaw analyzes reports and structured state, reads permitted context and submits mission objectives or bounded adaptation requests. ARGUS-owned deterministic code compiles routes and enforces authorization and validation. The agent cannot approve, dispatch or directly control flight. Configure narrow client tools and explicit restrictions on unnecessary native shell, file and network capabilities; defining client tools alone does not establish that restriction.

Start with the owner's existing Codex/ChatGPT provider route, keeping the provider configurable and recording actual requests/responses. CLI sign-in does not prove that OpenClaw authentication, provider calls or tool policies work; M1 must demonstrate them. This trades unrestricted model flexibility for inspectable behavior and limits competition with simulation for local compute. Image interpretation and model training are outside M1; see [ADR 0013](0013-pretrained-perception-and-deferred-vlm.md).

With the containerized stack ([ADR 0024](0024-containerized-development-and-demo-stack.md)), OpenClaw stays on each person's own computer with their own provider account. Containers reach it at `host.docker.internal`. The gateway stays loopback-only where that works; otherwise it may also listen on the Docker network only, never the LAN or internet, with its token still required.

Source: [Q5, Q7, Q10, Q22, Q24 and Q27](../decisions/grilling-record.md).
