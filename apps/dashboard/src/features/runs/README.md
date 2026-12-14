# runs

`RunBar`: the active or selected run, the run picker, **Quick run (unconfigured)** (an M1-style run without a profile; named so by the owner on 2026-12-10, #98), End run and the run export download (M1-UI01). A selected past run changes the lists only; flights, Abort and notifications follow the active run.

Run setup (M2-UI01, #98), `#/setup`:

- `RunSetupPage`: the guided sequence (profile → prepare launch → launch by hand → readiness → start run → the mission screen). The readiness checklist polls `launch-verification` every 5 s and on **Check now**; **Start run** is enabled only when the backend reports every component OK, and a refusal is shown with its exact reason while the page stays on the checklist.
- `ProfileEditor`, `ChoiceField`, `ProfileImport`, `profileForm.ts`: the profile form. Dropdowns come only from `GET /run-profiles/catalog`; unavailable choices stay visible, disabled, with the backend's reason. The backend checks every draft (`/run-profiles/check`) and its problems are shown at the field they name. Save, discard, rename, duplicate, export and import (always a new profile). No free-text paths and no tuning. The SLAM dropdown offers "No SLAM" first, the default for new profiles (#190), saved as `"slam": null`.
- `LaunchInstructions`: the prepared manual launch steps, each copyable. `ResolvedSettings`: the resolved snapshot as the backend returned it.
- `RunConfigurationPanel` (on the mission screen): a configured run's frozen settings and, while it is active, whether the running components still match them.
