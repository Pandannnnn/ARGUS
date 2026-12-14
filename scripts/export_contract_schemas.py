"""Write the JSON Schemas of the observation contracts (M2-OBS01, #84).

Usage: uv run --frozen python scripts/export_contract_schemas.py

The schemas are committed in packages/contracts/schemas/; a test fails when they drift.
"""

import json
import re
from pathlib import Path

from argus_contracts.evidence import EVIDENCE_CONTRACT_MODELS
from argus_contracts.observations import OBSERVATION_CONTRACT_MODELS

OUT = Path(__file__).resolve().parents[1] / "packages" / "contracts" / "schemas"


def schema_name(model: type) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", model.__name__).lower()


def render(model: type) -> str:
    return json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for model in (*OBSERVATION_CONTRACT_MODELS, *EVIDENCE_CONTRACT_MODELS):
        (OUT / f"{schema_name(model)}.schema.json").write_text(render(model), encoding="utf-8")
    print(
        f"wrote {len(OBSERVATION_CONTRACT_MODELS) + len(EVIDENCE_CONTRACT_MODELS)} schemas to {OUT}"
    )


if __name__ == "__main__":
    main()
