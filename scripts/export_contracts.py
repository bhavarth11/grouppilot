"""Write the JSON contracts to contracts/: every pydantic contract's JSON schema, the tool definitions, and the
API's OpenAPI document. CI runs this and fails if the result differs from what is committed, so a contract
change is always a visible, reviewed diff.

Run: uv run python scripts/export_contracts.py
"""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "contracts"


def models(module) -> dict[str, type[BaseModel]]:
    return {n: c for n, c in inspect.getmembers(module, inspect.isclass)
            if issubclass(c, BaseModel) and c is not BaseModel and c.__module__ == module.__name__}


def dump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def main() -> int:
    from grouppilot.contracts import change, quote, tools, trip
    from grouppilot.main import app
    from grouppilot.tools import registry

    for mod in (trip, quote, change, tools):
        name = mod.__name__.rsplit(".", 1)[-1]
        dump(OUT / f"{name}.schema.json", {n: c.model_json_schema() for n, c in sorted(models(mod).items())})
    registry.load_all()
    dump(OUT / "tools.anthropic.json", registry.anthropic_tools())
    dump(OUT / "openapi.json", app.openapi())
    print(f"Wrote contracts to {OUT.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
