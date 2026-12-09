#!/usr/bin/env python3
"""Publish an aggregated shopping list as a public schema.org page.

Bring! has no public API for pushing shopping-list items.  Its deeplink
(``https://api.getbring.com/rest/bringrecipes/deeplink?url=...``) fetches a
public page and parses schema.org ``Recipe`` JSON-LD ``recipeIngredient``
lines.  The Meal Planning page therefore sends the aggregated list to a
GitHub issue (label ``bring-list``); the workflow only runs for issues
opened by the repository owner, then this script strictly validates the
payload and writes ``data/bring-shopping-list.html`` (already copied into
the Pages deployment), which the app links to via the Bring deeplink.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from pathlib import Path

MAX_ISSUE_BODY_CHARS = 200_000
MAX_ITEMS = 200
MAX_ITEM_CHARS = 200
MAX_TITLE_CHARS = 100
DEFAULT_TITLE = "CleanRecipe shopping list"


def _clean_text(value: object, limit: int, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    # Strip any markup and control characters; the page is generated from
    # this text, so nothing from the issue may reach it as HTML.
    text = re.sub(r"<[^>]*>", " ", value)
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    return text


def parse_issue_body(body: str) -> dict:
    """Extract the fenced JSON shopping-list payload from an issue body."""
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
        raise ValueError("Shopping list payload must be a JSON object")
    return payload


def validate_payload(payload: dict) -> tuple[str, list[str]]:
    """Validate/sanitise a shopping-list payload; returns (title, items)."""
    if payload.get("schemaVersion") != 1:
        raise ValueError("Shopping list payload schemaVersion must be 1")
    title = _clean_text(payload.get("title", DEFAULT_TITLE),
                        MAX_TITLE_CHARS, "title") or DEFAULT_TITLE
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("Shopping list payload must contain a non-empty items list")
    if len(raw_items) > MAX_ITEMS:
        raise ValueError(f"Shopping list has more than {MAX_ITEMS} items")
    items: list[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        item = _clean_text(raw, MAX_ITEM_CHARS, "item")
        if item.lower().endswith(", as needed"):
            item = item[: -len(", as needed")].strip()
        if not item:
            raise ValueError("Shopping list items must not be empty")
        key = item.lower()
        if key not in seen:
            seen.add(key)
            items.append(item)
    return title, items


def render_html(title: str, items: list[str]) -> str:
    """Render the public page Bring's deeplink parser fetches."""
    recipe = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": title,
        "recipeIngredient": items,
        "recipeInstructions": [{
            "@type": "HowToStep",
            "text": "Buy everything on the shopping list.",
        }],
    }
    # Escape "<" so no item text can break out of the script element.
    json_ld = json.dumps(recipe, ensure_ascii=False, indent=2).replace(
        "<", "\\u003c")
    list_items = "\n".join(
        f"      <li>{html.escape(item)}</li>" for item in items)
    return f"""<!DOCTYPE html>
<html lang="en-GB">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <script type="application/ld+json">
{json_ld}
  </script>
</head>
<body>
  <h1>{html.escape(title)}</h1>
  <p>Aggregated by CleanRecipe Meal Planning &amp; Shopping List.
     Import it into Bring from the app once this page has deployed.</p>
  <ul>
{list_items}
  </ul>
</body>
</html>
"""


def publish(output_path: Path, payload: dict) -> tuple[str, int]:
    title, items = validate_payload(payload)
    page = render_html(title, items)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not output_path.exists() or output_path.read_text(
            encoding="utf-8") != page:
        output_path.write_text(page, encoding="utf-8")
    return title, len(items)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=Path("data/bring-shopping-list.html"))
    parser.add_argument("--body-file", type=Path)
    args = parser.parse_args()
    body = (args.body_file.read_text(encoding="utf-8") if args.body_file
            else os.environ.get("ISSUE_BODY", ""))
    if not body.strip():
        print("No issue body supplied", file=sys.stderr)
        return 2
    try:
        title, count = publish(args.output, parse_issue_body(body))
    except (ValueError, json.JSONDecodeError) as error:
        print(f"Could not publish shopping list: {error}", file=sys.stderr)
        return 2
    print(f"Published '{title}' with {count} item(s) to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
