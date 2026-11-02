# Working in ARGUS

Read `docs/architecture.md` before changing mission authorization, flight integration, frames, spatial memory or research assumptions. Read the selected GitHub issue as the current work contract; `planning/issues.json` is the original publication snapshot.

- Implement only the selected issue's scope. The repository foundation does not implement its planned operational capabilities.
- Keep application behavior inside its capability/use-case slice. Missions owns authorization and lifecycle; Spatial Memory owns evidence projection and revisions.
- OpenClaw submits proposals through permitted tools. Operator approval and backend validation precede flight dispatch; PX4 owns flight control/failsafes.
- Preserve observation evidence and stable pose references. Keep evaluator-only ground truth outside online decisions.
- Before completion, run the relevant commands in `docs/development.md` and report the final commit, checks and actual integration evidence. Mocked checks do not establish real flight/model behavior.
- Preserve unrelated work, stage explicit paths, and keep credentials, datasets, model weights and generated run artifacts outside Git.
- Issue publication or a planning label does not start agent workers or authorize merging. Follow the user's selected implementation scope and review instructions.
