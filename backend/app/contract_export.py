"""Write the committed contract snapshot in docs/api/ from the code (SCRUM-129, code-first).

Run from backend/ after changing any schema or route:  python -m app.contract_export
tests/test_contract_snapshot.py fails in CI when the committed files are stale.
"""

import json
from pathlib import Path
from typing import Any

from app.main import app
from app.schemas.kitchen import kitchen_event_adapter

CONTRACT_DIR = Path(__file__).resolve().parents[2] / "docs" / "api"


def kitchen_events_schema() -> dict[str, Any]:
    """JSON Schema for WebSocket messages, which OpenAPI cannot describe."""

    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "KitchenEvent",
        **kitchen_event_adapter.json_schema(mode="serialization"),
    }


def contract_files() -> dict[str, str]:
    documents = {
        "openapi.json": app.openapi(),
        "kitchen-events.schema.json": kitchen_events_schema(),
    }
    return {
        name: json.dumps(document, indent=2, ensure_ascii=False) + "\n"
        for name, document in documents.items()
    }


def main() -> None:
    CONTRACT_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in contract_files().items():
        path = CONTRACT_DIR / name
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
