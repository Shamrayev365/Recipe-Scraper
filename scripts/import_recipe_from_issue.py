#!/usr/bin/env python3
"""Import browser-captured recipes from an approved GitHub issue.

The app creates a prefilled issue containing a fenced JSON capture payload
(``{"schemaVersion": 1, "recipes": [...]}``).  A collaborator approves it by
applying the ``import-recipe-approved`` label; the workflow then runs this
script, which strictly validates/sanitises the payload and merges it into
``data/imported-recipes.json`` (created if absent).  The indexer merges that
file into the catalogue on its next run and never refetches those recipes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from indexer import (  # noqa: E402
    load_imported_recipes,
    load_json,
    merge_imported_recipes,
    validate_import_payload,
    write_json_if_changed,
)

MAX_ISSUE_BODY_CHARS = 200_000


def parse_issue_body(body: str) -> dict:
    """Extract the fenced JSON capture payload from an issue body."""
    if len(body) > MAX_ISSUE_BODY_CHARS:
        raise ValueError("Issue body is too large")
    start = re.search(r"```json\s*", body, re.I)
    if not start:
        raise ValueError("No fenced JSON block found in issue body")
    end = body.rfind("```")
    if end <= start.end():
        raise ValueError("Unterminated fenced JSON block in issue body")
    payload = json.loads(body[start.end():end].strip())
    if not isinstance(payload, dict):
        raise ValueError("Import payload must be a JSON object")
    return payload


def import_recipes(
    imported_path: Path,
    payload: dict,
    sources: list[dict] | None = None,
) -> tuple[int, int]:
    """Merge a validated payload into imported-recipes.json.

    Returns (recipes in payload, total stored).  Creates the file if absent;
    never truncates existing imports.
    """
    incoming = validate_import_payload(payload, sources or ())
    existing = load_imported_recipes(imported_path, sources or ())
    merged = merge_imported_recipes(existing, incoming)
    write_json_if_changed(imported_path, {
        "schemaVersion": 1,
        "recipes": merged,
    })
    return len(incoming), len(merged)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--imported", type=Path,
                        default=Path("data/imported-recipes.json"))
    parser.add_argument("--sources", type=Path, default=Path("data/sources.json"))
    parser.add_argument("--body-file", type=Path)
    args = parser.parse_args()
    body = (args.body_file.read_text(encoding="utf-8") if args.body_file
            else os.environ.get("ISSUE_BODY", ""))
    if not body.strip():
        print("No issue body supplied", file=sys.stderr)
        return 2
    sources_payload = load_json(args.sources, {"sources": []})
    sources = sources_payload.get("sources", []) \
        if isinstance(sources_payload, dict) else []
    try:
        imported_count, total = import_recipes(
            args.imported, parse_issue_body(body), sources)
    except (ValueError, json.JSONDecodeError) as error:
        print(f"Could not import recipe: {error}", file=sys.stderr)
        return 2
    print(f"Imported {imported_count} recipe(s); {total} stored in {args.imported}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
