# Contract fixtures

Serialized examples for `argus_contracts`, named `<model>__<case>.json`:

- `valid/` must parse and round-trip.
- `invalid/` must be rejected for the reason recorded in `packages/contracts/tests/test_mission_contracts.py`.
- `observations/{valid,invalid}/` hold the M2-OBS01 contracts. Their rejection reasons are in `packages/contracts/tests/test_observation_contracts.py`.

The fixtures use synthetic identifiers. A fixture is not an authorization and cannot dispatch a flight. The example zone in `../zones/` is illustrative only.

- `evidence/{valid,invalid}/` hold EVD-CON records; the separate `evidence/evaluation/expected.json` is a developer fixture oracle, never model input or independent RQ1 annotation.
