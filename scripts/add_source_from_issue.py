#!/usr/bin/env python3
"""Add an owner-approved source from a GitHub issue body.

The app creates a prefilled issue containing a fenced JSON block.  A
collaborator approves it by applying the ``add-source-approved`` label; the
workflow then runs this script.  Plain labelled fields are also accepted so
the issue form can be used without the app.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from indexer import load_json, slugify, validate_https_url, write_json_if_changed  # noqa: E402


def parse_issue_body(body: str) -> dict[str, str]:
    json_match = re.search(r"```json\s*(\{.*?\})\s*```", body, re.I | re.S)
    if json_match:
        data = json.loads(json_match.group(1))
        return {
            "name": str(data.get("name", "")).strip(),
            "siteUrl": str(data.get("siteUrl", "")).strip(),
            "feedUrl": str(data.get("feedUrl", "")).strip(),
        }
    fields = {"name": "", "siteUrl": "", "feedUrl": ""}
    aliases = {
        "name": "name", "site name": "name", "source name": "name",
        "siteurl": "siteUrl", "site url": "siteUrl", "website": "siteUrl",
        "website url": "siteUrl", "feedurl": "feedUrl", "feed url": "feedUrl",
        "rss/atom feed url": "feedUrl", "rss feed url": "feedUrl",
    }
    current = ""
    for raw_line in body.splitlines():
        line = raw_line.strip()
        heading = re.match(r"#{1,6}\s+(.+)", line)
        if heading:
            current = aliases.get(heading.group(1).strip().lower(), "")
            continue
        labelled = re.match(r"(?:[-*]\s*)?([^:]{2,40}):\s*(.+)", line)
        if labelled and labelled.group(1).strip().lower() in aliases:
            fields[aliases[labelled.group(1).strip().lower()]] = labelled.group(2).strip()
        elif current and line and line.lower() != "_no response_":
            fields[current] = line
            current = ""
    return fields


def add_source(sources_path: Path, fields: dict[str, str]) -> tuple[bool, dict]:
    name = re.sub(r"\s+", " ", fields.get("name", "")).strip()
    if not (2 <= len(name) <= 80):
        raise ValueError("Source name must be between 2 and 80 characters")
    site_url = validate_https_url(fields["siteUrl"]) if fields.get("siteUrl") else ""
    feed_url = validate_https_url(fields["feedUrl"]) if fields.get("feedUrl") else ""
    if not site_url and not feed_url:
        raise ValueError("Provide a site URL, a feed URL, or both")
    payload = load_json(sources_path, {"schemaVersion": 1, "sources": []})
    sources = payload.setdefault("sources", [])
    source_id = slugify(name)
    existing_ids = {source.get("id") for source in sources}
    base_id, suffix = source_id, 2
    while source_id in existing_ids:
        source_id = f"{base_id}-{suffix}"
        suffix += 1
    for source in sources:
        if feed_url and feed_url in (source.get("feedUrls") or []):
            return False, source
        if site_url and site_url.rstrip("/") == str(source.get("siteUrl", "")).rstrip("/"):
            return False, source
    source = {
        "id": source_id,
        "name": name,
        "siteUrl": site_url,
        "feedUrls": [feed_url] if feed_url else [],
        "sitemapUrls": [],
        "enabled": True,
        "requestDelaySeconds": 0.5,
        "processBudget": 150,
        "sitemapUrlLimit": 5000,
        "sitemapFileLimit": 100,
        "pendingUrlLimit": 10000,
        # New sources get the full extraction cascade by default: if a
        # successfully fetched page still yields only metadata/partial
        # data, the indexer tries the public WordPress REST post (host,
        # slug and canonical link validated; never used to bypass
        # 401/403/429 blocks), and due metadata retries are prioritised
        # over unseen backfill so known recipes gain full text promptly.
        # Both are harmless no-ops on non-WordPress sites.
        "wordpressRest": True,
        "prioritiseMetadataRetries": True,
    }
    sources.append(source)
    sources.sort(key=lambda item: item.get("name", "").lower())
    write_json_if_changed(sources_path, payload)
    return True, source


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=Path("data/sources.json"))
    parser.add_argument("--body-file", type=Path)
    args = parser.parse_args()
    body = args.body_file.read_text(encoding="utf-8") if args.body_file else os.environ.get("ISSUE_BODY", "")
    if not body.strip():
        print("No issue body supplied", file=sys.stderr)
        return 2
    try:
        added, source = add_source(args.sources, parse_issue_body(body))
    except (ValueError, json.JSONDecodeError) as error:
        print(f"Could not add source: {error}", file=sys.stderr)
        return 2
    print(f"{'Added' if added else 'Already present'}: {source['name']} ({source['id']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
