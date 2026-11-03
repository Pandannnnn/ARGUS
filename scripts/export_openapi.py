"""Write the backend OpenAPI document consumed by dashboard type generation.

Usage: uv run --frozen python scripts/export_openapi.py
Then:  npm --prefix apps/dashboard run gen:api
"""

import json
from pathlib import Path

from argus_backend.app import create_app

TARGET = Path(__file__).resolve().parents[1] / "apps/dashboard/src/shared/api/openapi.json"


def render() -> str:
    return json.dumps(create_app().openapi(), indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    TARGET.write_text(render(), encoding="utf-8")
    print(
        f"Wrote {TARGET.relative_to(Path.cwd()) if TARGET.is_relative_to(Path.cwd()) else TARGET}"
    )


if __name__ == "__main__":
    main()
