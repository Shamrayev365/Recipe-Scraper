#!/usr/bin/env python3
"""Send an aggregated shopping list directly to a Bring! list.

Bring! has no public API for pushing shopping-list items.  This uses the
same unofficial API the Bring app itself uses (as documented by the
MIT-licensed ``bring-api`` package, miaucl/bring-api): log in with email
and password, load the account's lists, then batch-add items with
``PUT v2/bringlists/<listUuid>/items``.  Re-adding an existing ``itemId``
updates its specification instead of duplicating it.

Credentials come from the environment only (GitHub Actions secrets
``BRING_EMAIL`` / ``BRING_PASSWORD``, optional ``BRING_LIST_NAME``) and are
never logged.  The workflow falls back to publishing the public schema
page for the Bring deeplink if this script fails for any reason.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_bring_list_from_issue import (  # noqa: E402
    MAX_ITEMS,
    _clean_text,
    parse_issue_body,
    validate_payload,
)

API_BASE_URL = "https://api.getbring.com/rest/"
# Public client key shipped in the Bring app / bring-api package; it
# identifies the client application, not the user account.
BRING_API_KEY = "cof4Nc6D8saplXjE3h3HXqHH8m7VU2i1Gs0g85Sp"
MAX_NAME_CHARS = 100
MAX_SPEC_CHARS = 100


class BringError(Exception):
    """Direct-to-Bring failure with a user-safe message (no secrets)."""


def _default_transport(method, url, headers, body):
    request = urllib.request.Request(url, data=body, headers=headers,
                                       method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode(
                "utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise BringError(
            f"Could not reach the Bring API ({error.__class__.__name__})."
        ) from error


class BringClient:
    """Minimal unofficial Bring API client (stdlib only)."""

    def __init__(self, email, password, transport=None):
        self._email = email
        self._password = password
        self._transport = transport or _default_transport
        self._headers = {
            "Authorization": "Bearer",
            "X-BRING-API-KEY": BRING_API_KEY,
            "X-BRING-CLIENT": "android",
            "X-BRING-APPLICATION": "bring",
            "X-BRING-COUNTRY": "DE",
            "X-BRING-USER-UUID": "",
            "X-BRING-PUBLIC-USER-UUID": "",
        }
        self.uuid = ""
        self.default_list_uuid = ""

    def _call(self, method, path, body=None, content_type=None,
              headers=None):
        headers = dict(self._headers if headers is None else headers)
        if content_type:
            headers["Content-Type"] = content_type
        status, text = self._transport(
            method, API_BASE_URL + path, headers, body)
        return status, text

    @staticmethod
    def _json(text, what):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            raise BringError(
                f"Bring {what} returned an unreadable response.") from error
        if not isinstance(data, dict):
            raise BringError(f"Bring {what} returned an unexpected response.")
        return data

    @staticmethod
    def _error_detail(text):
        """Short sanitised server detail; never echoes credentials."""
        detail = ""
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            data = None
        if isinstance(data, dict):
            for key in ("message", "error", "error_description", "detail"):
                if data.get(key):
                    detail = str(data[key])
                    break
        if not detail:
            detail = re.sub(r"<[^>]+>", " ", text or "")
        detail = re.sub(r"\s+", " ", detail).strip()[:160]
        # Defence in depth: drop anything token/credential-shaped.
        detail = re.sub(r"(?i)(bearer|token|password)\S*", r"\1…", detail)
        return f" Server said: {detail}" if detail else ""

    def login(self):
        body = urllib.parse.urlencode(
            {"email": self._email, "password": self._password}).encode()
        # Match bring-api: login POST carries NO Bring client headers
        # (no Authorization/X-BRING-*); those are only sent afterwards.
        status, text = self._call(
            "POST", "v2/bringauth", body,
            "application/x-www-form-urlencoded", headers={})
        if status == 400:
            raise BringError(
                "Bring login rejected the request (HTTP 400); check "
                "BRING_EMAIL is the account email address."
                + self._error_detail(text))
        if status in (401, 403):
            raise BringError(
                f"Bring login failed (HTTP {status}): credentials "
                "rejected. Check BRING_EMAIL/BRING_PASSWORD; if the "
                "Bring account uses Google/Apple sign-in, set a Bring "
                "password in the app first."
                + self._error_detail(text))
        if status != 200:
            raise BringError(
                f"Bring login failed (HTTP {status})."
                + self._error_detail(text))
        data = self._json(text, "login")
        try:
            self.uuid = str(data["uuid"])
            public_uuid = str(data["publicUuid"])
            token = str(data["access_token"])
        except KeyError as error:
            raise BringError(
                "Bring login response was missing account details."
            ) from error
        self.default_list_uuid = str(data.get("bringListUUID") or "")
        self._headers["X-BRING-USER-UUID"] = self.uuid
        self._headers["X-BRING-PUBLIC-USER-UUID"] = public_uuid
        self._headers["Authorization"] = (
            f"{data.get('token_type') or 'Bearer'} {token}")

    def load_lists(self):
        status, text = self._call(
            "GET", f"bringusers/{self.uuid}/lists")
        if status != 200:
            raise BringError(
                f"Could not load Bring lists (HTTP {status}).")
        lists = self._json(text, "list loading").get("lists")
        if not isinstance(lists, list) or not lists:
            raise BringError("No Bring shopping lists found on the account.")
        return [entry for entry in lists
                if isinstance(entry, dict) and entry.get("listUuid")]

    def choose_list(self, lists, wanted_name=""):
        if wanted_name:
            for entry in lists:
                if str(entry.get("name") or "").strip().lower() == \
                        wanted_name.strip().lower():
                    return entry
            names = ", ".join(
                str(entry.get("name") or "(unnamed)") for entry in lists)
            raise BringError(
                f"Bring list '{wanted_name}' not found. "
                f"Available lists: {names}. "
                "Fix the BRING_LIST_NAME secret or remove it to use the "
                "default list.")
        for entry in lists:
            if entry.get("listUuid") == self.default_list_uuid:
                return entry
        return lists[0]

    def batch_add(self, list_uuid, items):
        changes = [{
            "accuracy": "0.0",
            "altitude": "0.0",
            "latitude": "0.0",
            "longitude": "0.0",
            "itemId": item["name"],
            "spec": item["spec"],
            "operation": "TO_PURCHASE",
        } for item in items]
        body = json.dumps(
            {"changes": changes, "sender": ""}).encode("utf-8")
        status, _text = self._call(
            "PUT", f"v2/bringlists/{list_uuid}/items", body,
            "application/json")
        if status not in (200, 201, 204):
            raise BringError(
                f"Bring rejected the items (HTTP {status}).")


_LINE_RE = re.compile(
    r"^(?P<spec>\d+(?:\.\d+)?\s*(?:g|kg|ml|l|tsp|tbsp|cloves?|sprigs?|"
    r"slices?|sheets?|sticks?|bunches|heads?|bulbs?|stalks?))\s+"
    r"(?P<name>.+)$", re.I)
_COUNT_RE = re.compile(r"^(?P<spec>\d+(?:\.\d+)?)\s+(?P<name>.+)$")


def _capitalise(name):
    return name[:1].upper() + name[1:] if name else name


def items_from_payload(payload):
    """Structured {name, spec} items, deriving from lines if needed."""
    _title, lines = validate_payload(payload)
    structured = payload.get("bringItems")
    items = []
    if isinstance(structured, list) and structured:
        if len(structured) > MAX_ITEMS:
            raise ValueError(f"Shopping list has more than {MAX_ITEMS} items")
        for raw in structured:
            if not isinstance(raw, dict):
                raise ValueError("bringItems entries must be objects")
            name = _clean_text(raw.get("name", ""), MAX_NAME_CHARS, "name")
            spec = _clean_text(raw.get("spec", ""), MAX_SPEC_CHARS, "spec")
            if spec.lower() == "as needed":
                spec = ""
            if not name:
                raise ValueError("bringItems names must not be empty")
            items.append({"name": _capitalise(name), "spec": spec})
    else:
        for line in lines:
            match = _LINE_RE.match(line) or _COUNT_RE.match(line)
            if match:
                name, spec = match.group("name"), match.group("spec")
            elif line.lower().endswith(", as needed"):
                name, spec = line[: -len(", as needed")], ""
            else:
                name, spec = line, ""
            items.append({"name": _capitalise(name.strip()),
                          "spec": spec.strip()})
    # Same itemId twice would just overwrite the spec in Bring; keep the
    # last occurrence so the batch is unambiguous.
    by_name = {}
    for item in items:
        by_name[item["name"].lower()] = item
    return list(by_name.values())


def send(payload, email, password, list_name="", transport=None):
    email = (email or "").strip()
    password = (password or "").strip()
    list_name = (list_name or "").strip()
    if not email or not password:
        raise BringError(
            "BRING_EMAIL / BRING_PASSWORD secrets are not set, so the "
            "list cannot be sent directly to Bring.")
    items = items_from_payload(payload)
    client = BringClient(email, password, transport=transport)
    client.login()
    chosen = client.choose_list(client.load_lists(), list_name)
    client.batch_add(chosen["listUuid"], items)
    return str(chosen.get("name") or "Bring list"), len(items)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--body-file", type=Path)
    args = parser.parse_args()
    body = (args.body_file.read_text(encoding="utf-8") if args.body_file
            else os.environ.get("ISSUE_BODY", ""))
    result_file = os.environ.get("BRING_RESULT_FILE", "")

    def record(message):
        print(message)
        if result_file:
            Path(result_file).write_text(message + "\n", encoding="utf-8")

    if not body.strip():
        record("No issue body supplied.")
        return 2
    try:
        list_name, count = send(
            parse_issue_body(body),
            os.environ.get("BRING_EMAIL", ""),
            os.environ.get("BRING_PASSWORD", ""),
            os.environ.get("BRING_LIST_NAME", ""))
    except (BringError, ValueError, json.JSONDecodeError) as error:
        record(f"Direct Bring send failed: {error}")
        return 1
    record(f"Sent {count} item(s) directly to Bring list '{list_name}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
