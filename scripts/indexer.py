#!/usr/bin/env python3
"""CleanRecipe indexer.

Standard-library-only ingestion for a static GitHub Pages app.  It discovers
recipes from RSS/Atom feeds and sitemaps advertised in robots.txt, extracts
schema.org Recipe data where a source permits automated access, and writes
deterministic JSON for the browser app.  A failed refresh never deletes a
recipe that was extracted successfully on an earlier run.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import json
import re
import sys
import time
import unicodedata
import urllib.error
import zlib
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable

USER_AGENT = "CleanRecipe/1.0 (+https://github.com/Shamrayev365/Recipe-Scraper)"
TRACKING_PARAMS = {
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "source",
}
FRACTIONS = {
    "¼": 0.25, "½": 0.5, "¾": 0.75, "⅐": 1 / 7, "⅑": 1 / 9,
    "⅒": 0.1, "⅓": 1 / 3, "⅔": 2 / 3, "⅕": 0.2, "⅖": 0.4,
    "⅗": 0.6, "⅘": 0.8, "⅙": 1 / 6, "⅚": 5 / 6, "⅛": 0.125,
    "⅜": 0.375, "⅝": 0.625, "⅞": 0.875,
}
CUP_GRAMS = [
    (r"\b(all[- ]purpose |plain |self[- ]raising |bread |wholemeal |whole wheat )?flour\b", 120),
    (r"\b(caster |granulated |white )?sugar\b", 200),
    (r"\bbrown sugar\b", 220),
    (r"\bicing sugar|powdered sugar|confectioners'? sugar\b", 120),
    (r"\bbutter\b", 227),
    (r"\b(uncooked |long[- ]grain |basmati |jasmine )?rice\b", 185),
    (r"\b(rolled )?oats\b", 90),
    (r"\bcocoa powder\b", 100),
    (r"\bgrated (cheddar|cheese|parmesan)\b", 100),
    (r"\b(chopped )?(walnuts|pecans|almonds|hazelnuts)\b", 120),
    (r"\b(breadcrumbs|panko)\b", 60),
    (r"\b(cooked )?(chickpeas|beans|lentils)\b", 170),
]
MEAT_WORDS = (
    "beef", "pork", "chicken", "turkey", "lamb", "bacon", "ham", "sausage",
    "salami", "pepperoni", "anchovy", "anchovies", "tuna", "salmon", "cod",
    "haddock", "prawn", "shrimp", "crab", "lobster", "mussel", "oyster",
    "fish sauce", "worcestershire sauce", "gelatine", "gelatin", "lard",
    "duck", "venison", "mince", "meatball",
)
EGG_WORDS = ("egg", "eggs", "mayonnaise", "mayo", "meringue")
DAIRY_WORDS = (
    "milk", "butter", "cheese", "cream", "yoghurt", "yogurt", "ghee",
    "parmesan", "mozzarella", "cheddar", "feta", "halloumi", "whey",
)
GLUTEN_WORDS = (
    "wheat flour", "plain flour", "self-raising flour", "bread flour",
    "pasta", "spaghetti", "noodles", "bread", "breadcrumbs", "panko",
    "barley", "rye", "couscous", "bulgur", "soy sauce", "seitan",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = " ".join(clean_text(item) for item in value)
    elif isinstance(value, dict):
        value = value.get("name") or value.get("text") or value.get("url") or ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def slugify(value: str) -> str:
    normalised = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", normalised.lower()).strip("-")
    return slug or "source"


def validate_https_url(value: str) -> str:
    """Return a normalised HTTPS URL or raise ValueError."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("URL is required")
    parsed = urllib.parse.urlsplit(value.strip())
    if parsed.scheme.lower() != "https":
        raise ValueError("Only HTTPS URLs are allowed")
    if not parsed.hostname or "." not in parsed.hostname:
        raise ValueError("URL must contain a public host name")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing credentials are not allowed")
    host = parsed.hostname.lower()
    if host in {"localhost"} or host.endswith(".local"):
        raise ValueError("Local URLs are not allowed")
    port = parsed.port
    netloc = host if port in (None, 443) else f"{host}:{port}"
    path = urllib.parse.quote(urllib.parse.unquote(parsed.path or "/"), safe="/:@&=%~+$,;-_.!*'()")
    return urllib.parse.urlunsplit(("https", netloc, path, parsed.query, ""))


def canonicalise_url(value: str) -> str:
    url = validate_https_url(value)
    parsed = urllib.parse.urlsplit(url)
    query = [
        (key, val) for key, val in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMS
    ]
    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urllib.parse.urlunsplit((
        "https", parsed.netloc.lower(), path,
        urllib.parse.urlencode(sorted(query)), "",
    ))


def recipe_id(url: str) -> str:
    return hashlib.sha256(canonicalise_url(url).encode("utf-8")).hexdigest()[:20]


DEFAULT_EXCLUDE_PATH_PATTERNS = (
    r"^/(?:about|advertisement-features|articles|author|category|collections|"
    r"competitions|contact|feed|gallery|news|page|privacy|reviews|tag|videos|"
    r"wp-admin|wp-content|wp-json)(?:/|$)",
)


def url_matches_source(url: str, source: dict[str, Any]) -> bool:
    """Apply per-source recipe URL include/exclude patterns to the path."""
    try:
        path = urllib.parse.urlsplit(canonicalise_url(url)).path or "/"
    except ValueError:
        return False
    excludes = source.get("excludePathPatterns")
    if excludes is None:
        excludes = DEFAULT_EXCLUDE_PATH_PATTERNS
    for pattern in excludes or []:
        try:
            if re.search(pattern, path, re.I):
                return False
        except re.error:
            continue
    includes = source.get("includePathPatterns") or []
    if not includes:
        return path != "/"
    for pattern in includes:
        try:
            if re.search(pattern, path, re.I):
                return True
        except re.error:
            continue
    return False


def parse_iso_datetime(value: str) -> datetime | None:
    parsed = parse_date(value or "")
    if not parsed:
        return None
    return datetime.fromisoformat(parsed.replace("Z", "+00:00"))


def iso_after(base: datetime, **kwargs: Any) -> str:
    return (base + timedelta(**kwargs)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def absolute_https_url(value: str, base: str) -> str:
    if not value:
        return ""
    joined = urllib.parse.urljoin(base, html.unescape(value.strip()))
    try:
        return validate_https_url(joined)
    except ValueError:
        return ""


def parse_date(value: str) -> str:
    value = clean_text(value)
    if not value:
        return ""
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except ValueError:
        return ""


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def child_text(element: ET.Element, names: Iterable[str]) -> str:
    wanted = {name.lower() for name in names}
    for child in element:
        if local_name(child.tag) in wanted:
            text = clean_text("".join(child.itertext()))
            if text:
                return text
            href = child.attrib.get("href", "")
            if href:
                return href
    return ""


def feed_image(element: ET.Element, base: str) -> str:
    for node in element.iter():
        name = local_name(node.tag)
        if name in {"content", "thumbnail", "enclosure"}:
            url = node.attrib.get("url") or node.attrib.get("href") or ""
            mime = node.attrib.get("type", "")
            medium = node.attrib.get("medium", "")
            if url and (medium == "image" or mime.startswith("image/") or name == "thumbnail"):
                return absolute_https_url(url, base)
    for node in element.iter():
        if local_name(node.tag) in {"description", "summary", "encoded", "content"}:
            raw = "".join(node.itertext())
            match = re.search(r"<img[^>]+(?:src|data-src)=[\"']([^\"']+)", raw, re.I)
            if match:
                return absolute_https_url(match.group(1), base)
    return ""


def parse_feed(data: bytes | str, source: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse RSS 2.0 or Atom into metadata records."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    root = ET.fromstring(data)
    items = [node for node in root.iter() if local_name(node.tag) in {"item", "entry"}]
    recipes: list[dict[str, Any]] = []
    for item in items:
        title = child_text(item, ["title"])
        link = ""
        # Atom commonly has several links; prefer rel=alternate/no rel.
        for child in item:
            if local_name(child.tag) != "link":
                continue
            rel = child.attrib.get("rel", "alternate")
            href = child.attrib.get("href") or clean_text("".join(child.itertext()))
            if href and rel in {"alternate", ""}:
                link = href
                break
            if href and not link:
                link = href
        if not title or not link:
            continue
        try:
            url = canonicalise_url(absolute_https_url(link, source.get("siteUrl", "")) or link)
        except ValueError:
            continue
        description = child_text(item, ["description", "summary", "subtitle"])
        categories = []
        for child in item:
            if local_name(child.tag) in {"category", "subject"}:
                category = child.attrib.get("term") or clean_text("".join(child.itertext()))
                if category and category not in categories:
                    categories.append(category)
        recipes.append({
            "id": recipe_id(url),
            "title": title,
            "description": description[:1000],
            "url": url,
            "image": feed_image(item, url),
            "sourceId": source["id"],
            "sourceName": source["name"],
            "publishedAt": parse_date(child_text(item, ["pubdate", "published", "updated", "date"])),
            "categories": categories[:20],
            "ingredients": [],
            "method": [],
            "extractionStatus": "metadata",
            "extractionMethod": "feed",
        })
    return recipes


def parse_sitemap(data: bytes | str) -> tuple[list[str], list[str]]:
    """Return (page URLs, nested sitemap URLs)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    root = ET.fromstring(data)
    pages: list[str] = []
    nested: list[str] = []
    root_name = local_name(root.tag)
    for node in root:
        loc = child_text(node, ["loc"])
        if not loc:
            continue
        try:
            url = canonicalise_url(loc)
        except ValueError:
            continue
        if root_name == "sitemapindex" or local_name(node.tag) == "sitemap":
            nested.append(url)
        else:
            pages.append(url)
    return pages, nested


def parse_robots_sitemaps(text: str, base: str) -> list[str]:
    urls = []
    for line in text.splitlines():
        match = re.match(r"\s*sitemap\s*:\s*(\S+)", line, re.I)
        if match:
            url = absolute_https_url(match.group(1), base)
            if url and url not in urls:
                urls.append(url)
    return urls


def _is_recipe_type(value: Any) -> bool:
    values = value if isinstance(value, list) else [value]
    return any(clean_text(item).rstrip("/").split("/")[-1].lower() == "recipe" for item in values)


def find_recipe_jsonld(html_text: str) -> dict[str, Any] | None:
    scripts = re.findall(
        r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
        html_text, re.I | re.S,
    )
    candidates: list[dict[str, Any]] = []

    def visit(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            if _is_recipe_type(node.get("@type")):
                candidates.append(node)
            for key in ("@graph", "mainEntity", "itemListElement", "item", "about"):
                if key in node:
                    visit(node[key])

    for script in scripts:
        text = html.unescape(script).strip()
        # Some publishers emit trailing commas; tolerate that one common flaw.
        for attempt in (text, re.sub(r",\s*([}\]])", r"\1", text)):
            try:
                visit(json.loads(attempt))
                break
            except (json.JSONDecodeError, TypeError):
                continue
    if not candidates:
        return None
    # Prefer the candidate with actual ingredients and instructions.
    return max(candidates, key=lambda item: (
        bool(item.get("recipeIngredient") or item.get("ingredients")),
        bool(item.get("recipeInstructions")),
        len(clean_text(item.get("name"))),
    ))


def duration_minutes(value: Any) -> int | None:
    text = clean_text(value)
    match = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", text, re.I)
    if match and any(match.groups()):
        days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
        return days * 1440 + hours * 60 + minutes + round(seconds / 60)
    total = 0
    found = False
    for amount, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b", text, re.I):
        found = True
        total += float(amount) * (60 if unit.lower().startswith("h") else 1)
    return round(total) if found else None


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"\r?\n|(?<=[.!?])\s+(?=[A-Z0-9])", value)
        return [clean_text(part) for part in parts if clean_text(part)]
    if isinstance(value, dict):
        if value.get("itemListElement") is not None:
            return _string_list(value["itemListElement"])
        text = clean_text(value.get("text") or value.get("name"))
        return [text] if text else []
    if isinstance(value, list):
        output: list[str] = []
        for item in value:
            # HowToSection: keep its steps, optionally prefixed by section name.
            if isinstance(item, dict) and item.get("itemListElement") is not None:
                section = clean_text(item.get("name"))
                steps = _string_list(item["itemListElement"])
                output.extend(f"{section}: {step}" if section else step for step in steps)
            else:
                output.extend(_string_list(item))
        return output
    text = clean_text(value)
    return [text] if text else []


def _image_url(value: Any, base: str) -> str:
    if isinstance(value, list):
        for item in value:
            url = _image_url(item, base)
            if url:
                return url
        return ""
    if isinstance(value, dict):
        value = value.get("url") or value.get("contentUrl") or ""
    return absolute_https_url(clean_text(value), base)


def classify_dietary(ingredients: list[str], explicit: Iterable[str] = ()) -> dict[str, bool | None]:
    labels = " ".join(clean_text(item).lower() for item in explicit)
    text = " \n ".join(ingredients).lower()
    result: dict[str, bool | None] = {
        "vegetarian": None, "vegan": None, "eggFree": None, "glutenFree": None,
    }
    if "vegan" in labels:
        result.update({"vegetarian": True, "vegan": True, "eggFree": True})
    elif "vegetarian" in labels:
        result["vegetarian"] = True
    if "gluten" in labels and "free" in labels:
        result["glutenFree"] = True
    if not ingredients:
        return result

    def contains(words: Iterable[str]) -> bool:
        return any(re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", text) for word in words)

    has_meat = contains(MEAT_WORDS)
    has_egg = contains(EGG_WORDS)
    has_dairy = contains(DAIRY_WORDS)
    has_honey = contains(("honey",))
    has_gluten = contains(GLUTEN_WORDS)
    # Explicit publisher labels win over keyword inference.
    if result["vegetarian"] is None:
        result["vegetarian"] = not has_meat
    if result["vegan"] is None:
        result["vegan"] = not (has_meat or has_egg or has_dairy or has_honey)
    if result["eggFree"] is None:
        result["eggFree"] = not has_egg
    if result["glutenFree"] is None:
        result["glutenFree"] = not has_gluten
    return result


def normalise_jsonld_recipe(data: dict[str, Any], fallback: dict[str, Any]) -> dict[str, Any]:
    url = fallback["url"]
    ingredients = _string_list(data.get("recipeIngredient") or data.get("ingredients"))
    method = _string_list(data.get("recipeInstructions"))
    categories = []
    for key in ("recipeCategory", "recipeCuisine", "keywords"):
        for item in _string_list(data.get(key)):
            for part in re.split(r"\s*,\s*", item):
                if part and part not in categories:
                    categories.append(part)
    explicit_diet = _string_list(data.get("suitableForDiet"))
    recipe = dict(fallback)
    recipe.update({
        "title": clean_text(data.get("name")) or fallback.get("title", ""),
        "description": clean_text(data.get("description"))[:1000] or fallback.get("description", ""),
        "image": _image_url(data.get("image"), url) or fallback.get("image", ""),
        "author": clean_text(data.get("author")),
        "yield": clean_text(data.get("recipeYield")),
        "prepMinutes": duration_minutes(data.get("prepTime")),
        "cookMinutes": duration_minutes(data.get("cookTime")),
        "totalMinutes": duration_minutes(data.get("totalTime")),
        "ingredients": ingredients,
        "method": method,
        "categories": categories[:30] or fallback.get("categories", []),
        "dietary": classify_dietary(ingredients, explicit_diet),
        "extractionStatus": "extracted" if ingredients and method else "partial",
        "extractionMethod": "json-ld",
    })
    return recipe


class RecipeHTMLParser(HTMLParser):
    """Collect microdata and common recipe-plugin fields without dependencies."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[dict[str, Any]] = []
        self.fields: dict[str, list[str]] = {
            "name": [], "description": [], "ingredients": [], "method": [],
            "yield": [], "image": [],
        }
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = {key.lower(): value or "" for key, value in attrs_list}
        if tag == "meta":
            key = attrs.get("property") or attrs.get("name") or attrs.get("itemprop")
            if key and attrs.get("content"):
                self.meta[key.lower()] = attrs["content"]
        field = self._field_for(attrs)
        if tag == "img" and field == "image":
            src = attrs.get("src") or attrs.get("data-src") or attrs.get("content")
            if src:
                self.fields["image"].append(src)
        if tag not in {"br", "hr", "img", "input", "link", "meta"}:
            self.stack.append({"tag": tag, "field": field, "text": []})

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if self.stack and self.stack[-1]["tag"] == tag:
            self._close_top()

    def handle_data(self, data: str) -> None:
        for frame in self.stack:
            if frame["field"]:
                frame["text"].append(data)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]["tag"] == tag:
                while len(self.stack) > index:
                    self._close_top()
                break

    def _close_top(self) -> None:
        frame = self.stack.pop()
        if frame["field"]:
            text = clean_text(" ".join(frame["text"]))
            if text and text not in self.fields[frame["field"]]:
                self.fields[frame["field"]].append(text)

    @staticmethod
    def _field_for(attrs: dict[str, str]) -> str | None:
        itemprop = attrs.get("itemprop", "").lower()
        classes = attrs.get("class", "").lower()
        if itemprop in {"recipeingredient", "ingredients"}:
            return "ingredients"
        if itemprop in {"recipeinstructions", "instructions"}:
            return "method"
        if itemprop == "name":
            return "name"
        if itemprop == "description":
            return "description"
        if itemprop in {"recipeyield", "yield"}:
            return "yield"
        if itemprop == "image":
            return "image"
        # BBC Good Food / Immediate Media recipe DOM conventions.
        if re.search(r"(recipe-ingredients__list-item|ingredients-list__item|recipe__ingredients)", classes):
            return "ingredients"
        if re.search(r"(recipe-method__list-item|method-steps__item|recipe__method)", classes):
            return "method"
        # WP Recipe Maker and Tasty Recipes class conventions.
        if re.search(r"(wprm-recipe-ingredient|tasty-recipes-ingredients)", classes):
            # Container elements can duplicate their li children; the caller
            # de-duplicates and drops very long container blobs.
            return "ingredients"
        if re.search(r"(wprm-recipe-instruction|tasty-recipes-instructions)", classes):
            return "method"
        if "wprm-recipe-name" in classes or "tasty-recipes-title" in classes:
            return "name"
        if "wprm-recipe-summary" in classes or "tasty-recipes-description" in classes:
            return "description"
        if "wprm-recipe-yield" in classes or "tasty-recipes-yield" in classes:
            return "yield"
        return None



class _RecipeCardParser(HTMLParser):
    """Collect visible text blocks in document order for card fallback.

    Some independent blogs (Lazy Cat Kitchen is the motivating example)
    render a clear Ingredients/Method recipe card but expose no extractable
    Recipe JSON-LD/microdata/plugin fields to the indexer.  The fallback
    below therefore looks only for that explicit card structure, rather
    than trying to infer a recipe from arbitrary article prose.
    """

    _BLOCK_TAGS = {
        "h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "div", "span",
        "td", "th", "dt", "dd",
    }
    _VOID_TAGS = {"br", "hr", "img", "input", "link", "meta"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[dict[str, Any]] = []
        self.blocks: list[dict[str, Any]] = []
        self._order = 0
        self._ignored_depth = 0

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "svg"}:
            self._ignored_depth += 1
        if tag in self._VOID_TAGS:
            return
        attrs = {key.lower(): value or "" for key, value in attrs_list}
        self._order += 1
        self.stack.append({
            "tag": tag,
            "order": self._order,
            "text": [],
            "ignored": self._ignored_depth > 0,
            "classes": set(attrs.get("class", "").lower().split()),
            "id": attrs.get("id", "").lower(),
            "ancestors": set().union(*(
                frame["classes"] for frame in self.stack)) if self.stack else set(),
        })

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        return

    def handle_data(self, data: str) -> None:
        if self._ignored_depth:
            return
        for frame in self.stack:
            if not frame["ignored"]:
                frame["text"].append(data)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]["tag"] == tag:
                while len(self.stack) > index:
                    self._close_top()
                break

    def _close_top(self) -> None:
        frame = self.stack.pop()
        if frame["tag"] in {"script", "style", "noscript", "svg"}:
            # Decrement here, not in handle_endtag: real Lazy Cat Kitchen
            # card markup contains a malformed ``/>/svg>`` (missing ``<``),
            # so the svg end tag never arrives and the frame is only popped
            # when an ancestor (``</a>``) closes.  Decrementing only on the
            # svg end tag leaked the ignored depth and discarded every
            # block after the print icon, including the whole recipe card.
            self._ignored_depth = max(0, self._ignored_depth - 1)
        if frame["ignored"] or frame["tag"] not in self._BLOCK_TAGS:
            return
        text = clean_text(" ".join(frame["text"]))
        if text:
            self.blocks.append({
                "tag": frame["tag"],
                "order": frame["order"],
                "text": text,
                "classes": frame.get("classes", set()),
                "id": frame.get("id", ""),
                "ancestors": frame.get("ancestors", set()),
            })

    def finish(self) -> list[dict[str, Any]]:
        while self.stack:
            self._close_top()
        return sorted(self.blocks, key=lambda block: block["order"])


def _normalised_heading(text: str) -> str:
    return re.sub(r"[^a-z]+", " ", text.lower()).strip()


def _card_context_values(context: str) -> dict[str, Any]:
    """Yield/prep/cook values from card-header context text."""
    yield_match = re.search(
        r"\b(?:serves?|servings?|makes|yield|portions?)\s*:?\s*"
        r"([0-9][^.;]{0,39}?)(?=\s*\b(?:prep|preparation|cooking|cook time|total time)\b|$)",
        context, re.I,
    )
    time_value = (
        r"([0-9]+(?:\.[0-9]+)?(?:\s*[-–]\s*[0-9]+(?:\.[0-9]+)?)?\s*"
        r"(?:hours?|hrs?|h|minutes?|mins?|m)\b"
        r"(?:\s*[0-9]+(?:\.[0-9]+)?\s*(?:minutes?|mins?|m)\b)?)"
    )
    prep_match = re.search(
        r"\b(?:prep|preparation)(?:\s+time)?\s*:?\s*" + time_value, context, re.I)
    cook_match = re.search(
        r"\b(?:cooking|cook)(?:\s+time)?\s*:?\s*" + time_value, context, re.I)
    return {
        "yield": clean_text(yield_match.group(1)) if yield_match else "",
        "prepMinutes": duration_minutes(prep_match.group(1)) if prep_match else None,
        "cookMinutes": duration_minutes(cook_match.group(1)) if cook_match else None,
    }


def _section_label(text: str) -> str:
    label_text = re.sub(r"\([^)]*\)\s*$", "", text).strip().rstrip(":")
    if (
        2 <= len(text) <= 60
        and label_text
        and ((label_text == label_text.upper()
              and any(char.isalpha() for char in label_text))
             or text.endswith(":"))
    ):
        return clean_text(label_text.title())
    return ""


def _class_recipe_card(blocks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Extract by recipe-card class names, independent of heading text.

    Lazy Cat Kitchen's card uses ``ingredients-section`` /
    ``method-section`` containers with ``ingredients-header`` /
    ``method-header`` headings.  Keying on those classes survives heading
    text being decorated (rating/print labels) or rendered differently to
    automated fetches, while the paired-section requirement still rejects
    roundups and article lists.
    """
    def in_section(block: dict[str, Any], names: set[str]) -> bool:
        return bool((block.get("classes", set()) | block.get("ancestors", set())) & names)

    has_headers = (
        any("ingredients-header" in block.get("classes", set()) for block in blocks)
        and any("method-header" in block.get("classes", set()) for block in blocks)
    )
    ingredients: list[str] = []
    method: list[str] = []
    ingredient_section = ""
    method_section = ""
    first_ingredient_index: int | None = None
    for index, block in enumerate(blocks):
        if in_section(block, {"ingredients-section", "recipe-ingredients"}) \
                and not in_section(block, {"method-section"}):
            if block["tag"] == "li" and 0 < len(block["text"]) < 500:
                if first_ingredient_index is None:
                    first_ingredient_index = index
                text = (f"{ingredient_section}: {block['text']}"
                        if ingredient_section else block["text"])
                if text not in ingredients:
                    ingredients.append(text)
            elif block["tag"] in {"h2", "h3", "h4", "h5", "h6", "p", "div", "span"} \
                    and "ingredients-header" not in block.get("classes", set()):
                label = _section_label(block["text"])
                if label and _normalised_heading(block["text"]) not in {
                        "ingredients", "ingredient", "method"}:
                    ingredient_section = label
        elif in_section(block, {"method-section"}):
            if block["tag"] == "li" and 0 < len(block["text"]) < 2500:
                text = (f"{method_section}: {block['text']}"
                        if method_section else block["text"])
                if text not in method:
                    method.append(text)
            elif block["tag"] in {"h2", "h3", "h4", "h5", "h6", "p", "div", "span"} \
                    and "method-header" not in block.get("classes", set()):
                label = _section_label(block["text"])
                if label and _normalised_heading(block["text"]) not in {
                        "method", "notes", "note"}:
                    method_section = label
    if not has_headers or len(ingredients) < 2 or not method:
        return None
    context = ""
    if first_ingredient_index is not None:
        context = " ".join(
            item["text"]
            for item in blocks[max(0, first_ingredient_index - 80):first_ingredient_index])
    return {
        "ingredients": ingredients,
        "method": method,
        **_card_context_values(context),
    }


def _card_blocks(html_text: str) -> list[dict[str, Any]]:
    parser = _RecipeCardParser()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        pass
    return parser.finish()


def dom_card_diagnostics(html_text: str) -> dict[str, int]:
    """Counts explaining a DOM-card miss, without logging recipe content."""
    blocks = _card_blocks(html_text)
    headings = [_normalised_heading(block["text"]) for block in blocks]
    ingredients_heading = any(h in {"ingredients", "ingredient"} for h in headings)
    method_heading = any(h in {"method", "instructions", "directions"} for h in headings)
    context_ok = False
    for start, heading in enumerate(headings):
        if heading not in {"ingredients", "ingredient"}:
            continue
        context = " ".join(
            item["text"] for item in blocks[max(0, start - 60):start]).lower()
        has_yield = bool(re.search(r"\b(?:serves?|servings?|makes|yield|portions?)\b", context))
        has_prep = bool(re.search(r"\b(?:prep|preparation)\b", context))
        has_cook = bool(re.search(r"\b(?:cooking|cook time|cook)\b", context))
        has_total = bool(re.search(r"\b(?:total time|ready in)\b", context))
        if (has_yield and (has_prep or has_cook or has_total)) or (has_prep and has_cook):
            context_ok = True
            break
    def section_items(names: set[str]) -> int:
        return sum(
            1 for block in blocks
            if block["tag"] == "li"
            and (block.get("classes", set()) | block.get("ancestors", set())) & names)
    return {
        "pages": 1,
        "ingredientsHeading": int(ingredients_heading),
        "methodHeading": int(method_heading),
        "cardContext": int(context_ok),
        "ingredientSectionItems": section_items({"ingredients-section", "recipe-ingredients"}),
        "methodSectionItems": section_items({"method-section"}),
        "classCard": int(_class_recipe_card(blocks) is not None),
        "listItems": sum(1 for block in blocks if block["tag"] == "li"),
        "replacementChars": html_text.count("\ufffd"),
    }


def extract_dom_recipe_card(html_text: str) -> dict[str, Any] | None:
    """Extract an explicit Ingredients/Method card, or return None.

    Guards against roundups/articles: both exact section headings must be
    present, ingredients and method must be list items, and the card must
    carry nearby yield/prep/cooking context (Lazy Cat Kitchen cards show
    serves/makes plus PREP/PREPARATION and COOKING times immediately before
    INGREDIENTS, in duplicated mobile/desktop headers with pin/print blocks
    between the times and the heading).  JSON-LD, embedded JSON and plugin
    markup are tried before this fallback by the caller.
    """
    blocks = _card_blocks(html_text)
    class_card = _class_recipe_card(blocks)
    if class_card:
        return class_card

    ingredient_headings = {"ingredients", "ingredient"}
    method_headings = {
        "method", "instructions", "directions", "preparation method",
        "how to make", "how to make it",
    }
    end_headings = {
        "notes", "note", "nutritional info", "nutrition", "nutrition information",
        "share", "recipe notes", "equipment", "special equipment",
        "you may also like", "related recipes", "comments", "leave a reply",
    }

    best: dict[str, Any] | None = None
    for start, block in enumerate(blocks):
        if _normalised_heading(block["text"]) not in ingredient_headings:
            continue
        # Card context before the ingredients heading.  Parent container
        # blocks repeat the same text and Lazy Cat Kitchen duplicates the
        # whole yield/times header (mobile + desktop) with pin/print blocks
        # after it, so a narrow window can miss the nearest header; search
        # a wider one.  The exact headings + list items below remain the
        # main guard against roundups.
        context = " ".join(item["text"] for item in blocks[max(0, start - 60):start])
        context_lower = context.lower()
        has_yield = bool(re.search(
            r"\b(?:serves?|servings?|makes|yield|portions?)\b", context_lower))
        has_prep = bool(re.search(r"\b(?:prep|preparation)\b", context_lower))
        has_cook = bool(re.search(r"\b(?:cooking|cook time|cook)\b", context_lower))
        has_total = bool(re.search(r"\b(?:total time|ready in)\b", context_lower))
        if not ((has_yield and (has_prep or has_cook or has_total))
                or (has_prep and has_cook)):
            continue

        ingredients: list[str] = []
        method: list[str] = []
        section = "ingredients"
        ingredient_section = ""
        method_section = ""
        for item in blocks[start + 1:]:
            heading = _normalised_heading(item["text"])
            if section == "ingredients" and heading in method_headings:
                section = "method"
                continue
            if heading in end_headings:
                break
            if heading in ingredient_headings and section == "method":
                break
            if item["tag"] == "li":
                text = item["text"]
                if section == "ingredients" and 0 < len(text) < 500:
                    if ingredient_section:
                        text = f"{ingredient_section}: {text}"
                    if text not in ingredients:
                        ingredients.append(text)
                elif section == "method" and 0 < len(text) < 2500:
                    if method_section:
                        text = f"{method_section}: {text}"
                    if text not in method:
                        method.append(text)
                continue
            # Short heading-like blocks inside the card are section labels
            # (for example a sauce or assembly subsection), not items.
            # Lazy Cat Kitchen labels are usually all-caps, sometimes with a
            # lower-case parenthetical ("TOPPINGS (optional)") or a colon.
            label_text = re.sub(r"\([^)]*\)\s*$", "", item["text"]).strip().rstrip(":")
            if (
                item["tag"] in {"h2", "h3", "h4", "h5", "h6", "p", "div", "span"}
                and 2 <= len(item["text"]) <= 60
                and (
                    (label_text and label_text == label_text.upper()
                     and any(char.isalpha() for char in label_text))
                    or item["text"].endswith(":")
                )
                and heading not in ingredient_headings
                and heading not in method_headings
                and heading not in end_headings
            ):
                if section == "ingredients":
                    ingredient_section = clean_text(label_text.title())
                else:
                    method_section = clean_text(label_text.title())

        if len(ingredients) < 2 or not method:
            continue
        candidate = {
            "ingredients": ingredients,
            "method": method,
            **_card_context_values(context),
        }
        if best is None or (len(candidate["ingredients"]) + len(candidate["method"])) > (
            len(best["ingredients"]) + len(best["method"])
        ):
            best = candidate
    return best


def _embedded_ingredient_list(value: Any) -> list[str]:
    output: list[str] = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                parts = [
                    clean_text(item.get(key))
                    for key in ("quantity", "amount", "unit", "ingredient", "name", "text", "description", "note")
                ]
                # Avoid repeating a full text field alongside its components.
                text = clean_text(item.get("text") or item.get("description"))
                if text and not item.get("ingredient") and not item.get("name"):
                    output.append(text)
                else:
                    joined = clean_text(" ".join(part for part in parts if part))
                    if joined:
                        output.append(joined)
            else:
                output.extend(_string_list(item))
    elif value is not None:
        output.extend(_string_list(value))
    return [item for item in output if item]


def find_embedded_recipe(html_text: str) -> dict[str, Any] | None:
    """Find Recipe data in __NEXT_DATA__/application-json embedded state."""
    scripts = re.findall(
        r"<script[^>]*(?:id=[\"']__NEXT_DATA__[\"']|type=[\"']application/json[\"'])[^>]*>(.*?)</script>",
        html_text, re.I | re.S,
    )
    candidates: list[dict[str, Any]] = []

    def visit(node: Any, depth: int = 0) -> None:
        if depth > 14:
            return
        if isinstance(node, list):
            for item in node[:200]:
                visit(item, depth + 1)
        elif isinstance(node, dict):
            ingredients = node.get("recipeIngredient") or node.get("ingredients")
            method = (
                node.get("recipeInstructions") or node.get("instructions")
                or node.get("method") or node.get("steps")
            )
            if _is_recipe_type(node.get("@type")) or (ingredients and method):
                candidates.append(node)
            for value in node.values():
                if isinstance(value, (dict, list)):
                    visit(value, depth + 1)

    for script in scripts:
        try:
            visit(json.loads(html.unescape(script).strip()))
        except (json.JSONDecodeError, TypeError):
            continue
    if not candidates:
        return None
    return max(candidates, key=lambda item: (
        bool(item.get("recipeIngredient") or item.get("ingredients")),
        bool(item.get("recipeInstructions") or item.get("instructions") or item.get("method") or item.get("steps")),
        len(clean_text(item.get("name") or item.get("title"))),
    ))


def normalise_embedded_recipe(data: dict[str, Any], fallback: dict[str, Any]) -> dict[str, Any]:
    if _is_recipe_type(data.get("@type")) and (data.get("recipeIngredient") or data.get("recipeInstructions")):
        recipe = normalise_jsonld_recipe(data, fallback)
        recipe["extractionMethod"] = "embedded-json"
        return recipe
    ingredients = _embedded_ingredient_list(data.get("recipeIngredient") or data.get("ingredients"))
    method = _string_list(
        data.get("recipeInstructions") or data.get("instructions")
        or data.get("method") or data.get("steps")
    )
    recipe = dict(fallback)
    recipe.update({
        "title": clean_text(data.get("name") or data.get("title")) or fallback.get("title", ""),
        "description": clean_text(data.get("description") or data.get("summary"))[:1000] or fallback.get("description", ""),
        "image": _image_url(data.get("image") or data.get("imageUrl"), fallback["url"]) or fallback.get("image", ""),
        "author": clean_text(data.get("author")),
        "yield": clean_text(data.get("recipeYield") or data.get("yield") or data.get("servings")),
        "prepMinutes": duration_minutes(data.get("prepTime")),
        "cookMinutes": duration_minutes(data.get("cookTime")),
        "totalMinutes": duration_minutes(data.get("totalTime")),
        "ingredients": ingredients,
        "method": method,
        "dietary": classify_dietary(ingredients, _string_list(data.get("suitableForDiet"))),
        "extractionStatus": "extracted" if ingredients and method else "partial",
        "extractionMethod": "embedded-json",
    })
    return recipe


def extract_recipe_from_html(html_text: str, fallback: dict[str, Any]) -> dict[str, Any]:
    jsonld = find_recipe_jsonld(html_text)
    if jsonld:
        recipe = normalise_jsonld_recipe(jsonld, fallback)
        if recipe["ingredients"] or recipe["method"]:
            return recipe
    embedded = find_embedded_recipe(html_text)
    if embedded:
        recipe = normalise_embedded_recipe(embedded, fallback)
        if recipe["ingredients"] or recipe["method"]:
            return recipe
    parser = RecipeHTMLParser()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        pass
    while parser.stack:
        parser._close_top()
    fields = parser.fields
    ingredients = [item for item in fields["ingredients"] if len(item) < 500]
    method = [item for item in fields["method"] if len(item) < 3000]
    # Plugin containers sometimes appear as one long concatenation.  If li
    # children were also captured, prefer the shorter individual entries.
    if len(ingredients) > 2:
        ingredients = [item for item in ingredients if len(item) < 250] or ingredients
    if len(method) > 2:
        method = [item for item in method if len(item) < 1200] or method
    dom_card = extract_dom_recipe_card(html_text)
    if dom_card and (
        not (ingredients and method)
        or len(dom_card["ingredients"]) + len(dom_card["method"]) > len(ingredients) + len(method)
    ):
        recipe = dict(fallback)
        recipe.update({
            "title": parser.meta.get("og:title", "") or fallback.get("title", ""),
            "description": parser.meta.get("og:description", "") or fallback.get("description", ""),
            "image": absolute_https_url(parser.meta.get("og:image", ""), fallback["url"]) or fallback.get("image", ""),
            "yield": dom_card["yield"] or fallback.get("yield", ""),
            "prepMinutes": dom_card["prepMinutes"],
            "cookMinutes": dom_card["cookMinutes"],
            "ingredients": dom_card["ingredients"],
            "method": dom_card["method"],
            "dietary": classify_dietary(dom_card["ingredients"]),
            "extractionStatus": "extracted",
            "extractionMethod": "dom-recipe-card",
        })
        return recipe
    if ingredients or method:
        recipe = dict(fallback)
        recipe.update({
            "title": (fields["name"][0] if fields["name"] else "") or parser.meta.get("og:title", "") or fallback.get("title", ""),
            "description": (fields["description"][0] if fields["description"] else "") or parser.meta.get("og:description", "") or fallback.get("description", ""),
            "image": absolute_https_url(fields["image"][0], fallback["url"]) if fields["image"] else absolute_https_url(parser.meta.get("og:image", ""), fallback["url"]) or fallback.get("image", ""),
            "yield": fields["yield"][0] if fields["yield"] else fallback.get("yield", ""),
            "ingredients": ingredients,
            "method": method,
            "dietary": classify_dietary(ingredients),
            "extractionStatus": "extracted" if ingredients and method else "partial",
            "extractionMethod": "microdata-or-plugin",
        })
        return recipe
    recipe = dict(fallback)
    recipe.update({
        "title": parser.meta.get("og:title") or fallback.get("title", ""),
        "description": parser.meta.get("og:description") or fallback.get("description", ""),
        "image": absolute_https_url(parser.meta.get("og:image", ""), fallback["url"]) or fallback.get("image", ""),
        "dietary": classify_dietary([]),
        "extractionStatus": "metadata",
        "extractionMethod": "metadata",
    })
    return recipe


WORDPRESS_REST_MAX_CONTENT_CHARS = 2_000_000
WORDPRESS_REST_SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,199}$")


def _normalised_host(value: str) -> str:
    host = (urllib.parse.urlsplit(value).hostname or "").lower()
    return host.removeprefix("www.")


def wordpress_rest_slug(url: str, source: dict[str, Any]) -> str:
    """Return the validated post slug for an opt-in WordPress source.

    The recipe URL must be on the configured site host (ignoring a leading
    ``www.``) and every path segment must be a plain WordPress slug; the
    slug itself is the final segment.
    Anything else returns ``""`` so the caller simply skips the fallback.
    """
    try:
        recipe_url = canonicalise_url(url)
        site_url = validate_https_url(str(source.get("siteUrl") or ""))
    except ValueError:
        return ""
    if _normalised_host(recipe_url) != _normalised_host(site_url):
        return ""
    path = urllib.parse.urlsplit(recipe_url).path.strip("/")
    if not path:
        return ""
    segments = [urllib.parse.unquote(segment).lower()
                for segment in path.split("/")]
    # Recipes may sit under a permalink prefix (School Night Vegan uses
    # /home/<slug>), so the slug is the final segment.  Every segment must
    # look like a plain slug, and the REST post's canonical link must still
    # match the full recipe path exactly before anything is adopted, so a
    # wrong guess can only ever be a no-match.
    if any(not WORDPRESS_REST_SLUG_PATTERN.fullmatch(segment)
           for segment in segments):
        return ""
    return segments[-1]


def wordpress_rest_url(url: str, source: dict[str, Any]) -> str:
    """Build the public WP REST posts-by-slug URL, or ``""`` if unsafe."""
    slug = wordpress_rest_slug(url, source)
    if not slug:
        return ""
    site_url = validate_https_url(str(source.get("siteUrl") or ""))
    parsed = urllib.parse.urlsplit(site_url)
    query = urllib.parse.urlencode({
        "slug": slug,
        "_fields": (
            "id,date_gmt,slug,link,title,excerpt,content,"
            "featured_media,categories,tags,class_list"
        ),
    })
    return urllib.parse.urlunsplit((
        "https", parsed.netloc, "/wp-json/wp/v2/posts", query, "",
    ))


def _wordpress_rendered_text(value: Any, limit: int) -> str:
    if isinstance(value, dict):
        value = value.get("rendered") or ""
    return clean_text(value)[:limit].strip()


def _wordpress_link_matches(link: str, url: str) -> bool:
    """True when a WP post link is the recipe URL, ignoring ``www.``.

    Recipe URLs and WP ``link`` values can disagree on the ``www.`` prefix
    (for example after a redirect to the bare host), so compare the
    normalised host and the exact canonical path instead of the raw
    canonical URL.  Scheme, port and path must still match exactly.
    """
    try:
        link_url = canonicalise_url(link)
        recipe_url = canonicalise_url(url)
    except ValueError:
        return False
    link_parts = urllib.parse.urlsplit(link_url)
    recipe_parts = urllib.parse.urlsplit(recipe_url)
    return (
        _normalised_host(link_url) == _normalised_host(recipe_url)
        and link_parts.port == recipe_parts.port
        and link_parts.path == recipe_parts.path
        and link_parts.query == recipe_parts.query
    )


# Reasons a WordPress REST attempt can end as a no-match.  Counts only;
# recorded in source health so a systematic failure is diagnosable.
WORDPRESS_REST_NO_MATCH_REASONS = (
    "empty", "slugMismatch", "linkMismatch", "noContent",
    "extractionMetadata",
)


def parse_wordpress_rest_post_with_reason(
    body: bytes | str,
    source: dict[str, Any],
    url: str,
    fallback: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None, dict[str, int] | None]:
    """Parse a WP REST posts response.

    Returns (recipe, no-match reason, content diagnostics).  Only an exact
    slug match whose ``link`` is the recipe URL (ignoring a ``www.`` host
    prefix) is accepted.  ``content.rendered`` is size-capped and run
    through the same extractors as a normal page, so the guarded DOM/class
    recipe-card fallback applies unchanged.  A recipe that still extracts
    as metadata-only is reported as ``extractionMetadata`` rather than
    returned, so the caller does not count it as a match.  Diagnostics are
    ``dom_card_diagnostics`` counts over the REST content (headings,
    sections, class card, list items), so source health proves the shape
    of the content Actions actually received.
    """
    slug = wordpress_rest_slug(url, source)
    if not slug:
        return None, "slugMismatch", None
    try:
        payload = json.loads(body.decode("utf-8", "replace")
                             if isinstance(body, bytes) else body)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None, "empty", None
    posts = payload if isinstance(payload, list) else [payload]
    posts = [item for item in posts[:5] if isinstance(item, dict)]
    if not posts:
        return None, "empty", None
    post = next((
        item for item in posts
        if str(item.get("slug") or "").lower() == slug
    ), None)
    if post is None:
        return None, "slugMismatch", None
    if not _wordpress_link_matches(str(post.get("link") or ""), url):
        return None, "linkMismatch", None
    content = post.get("content")
    content_html = content.get("rendered") if isinstance(content, dict) else ""
    if not isinstance(content_html, str) or not content_html:
        return None, "noContent", None
    if len(content_html) > WORDPRESS_REST_MAX_CONTENT_CHARS:
        return None, "noContent", None
    diagnostics = dom_card_diagnostics(content_html)

    enriched = dict(fallback)
    title = _wordpress_rendered_text(post.get("title"), 300)
    if title:
        enriched["title"] = title
    description = _wordpress_rendered_text(post.get("excerpt"), 1000)
    if description:
        enriched["description"] = description
    date_gmt = str(post.get("date_gmt") or "").strip()
    if date_gmt and not re.search(r"(?:Z|[+-]\d{2}:?\d{2})$", date_gmt):
        date_gmt += "Z"
    published = parse_date(date_gmt)
    if published:
        enriched["publishedAt"] = published
    categories: list[str] = []
    for item in post.get("class_list") or []:
        match = re.fullmatch(r"(?:category|tag)-([a-z0-9][a-z0-9-]*)", str(item))
        if match:
            label = match.group(1).replace("-", " ").title()
            if label not in categories:
                categories.append(label)
    if categories:
        enriched["categories"] = categories[:30]
    if not enriched.get("image"):
        image_match = re.search(
            r"<img\b[^>]+(?:src|data-src)=[\"']([^\"']+)", content_html, re.I)
        if image_match:
            enriched["image"] = absolute_https_url(image_match.group(1), url)

    recipe = extract_recipe_from_html(content_html, enriched)
    method = str(recipe.get("extractionMethod") or "metadata")
    recipe["extractionMethod"] = (
        method if method.startswith("wordpress-rest")
        else f"wordpress-rest-{method}"
    )
    if recipe.get("extractionStatus") not in {"extracted", "partial"}:
        return None, "extractionMetadata", diagnostics
    return recipe, None, diagnostics


def parse_wordpress_rest_post(
    body: bytes | str,
    source: dict[str, Any],
    url: str,
    fallback: dict[str, Any],
) -> dict[str, Any] | None:
    """Parse a WP REST posts response into a recipe, or return None."""
    recipe, _reason, _diagnostics = parse_wordpress_rest_post_with_reason(
        body, source, url, fallback)
    return recipe


def fetch_wordpress_rest_recipe(
    fetcher: Fetcher,
    source: dict[str, Any],
    url: str,
    fallback: dict[str, Any],
    *,
    delay: float,
) -> tuple[dict[str, Any] | None, str | None, dict[str, int] | None]:
    """Fetch one public WP REST post by slug; FetchError propagates.

    Returns (recipe, no-match reason, content diagnostics).  No
    authentication and the normal CleanRecipe user-agent are used.  The
    shared fetcher enforces the per-host request delay and response-size
    cap; the caller handles 429/backoff exactly as for a page fetch.
    """
    rest_url = wordpress_rest_url(url, source)
    if not rest_url:
        return None, "slugMismatch", None
    body, final_url, not_modified = fetcher.fetch(
        rest_url, accept="application/json", retries=1, delay=delay,
        conditional=False,
    )
    if not_modified:
        return None, "empty", None
    if _normalised_host(final_url) != _normalised_host(rest_url):
        return None, "linkMismatch", None
    return parse_wordpress_rest_post_with_reason(body, source, url, fallback)


QUANTITY_PATTERN = re.compile(
    r"(?P<first>\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?|[¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞])"
    r"(?:\s*(?:-|–|—|to)\s*"
    r"(?P<second>\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?|[¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞]))?"
    r"(?:\s*(?P<unit>fluid\s+ounces?|fl\.?\s*oz\.?|ounces?|oz\.?|pounds?|lbs?\.?|"
    r"cups?|tablespoons?|tbsp\.?|teaspoons?|tsp\.?|pints?|quarts?|gallons?|"
    r"kilograms?|kg|grams?|g|millilitres?|milliliters?|ml|litres?|liters?|l))?\b",
    re.I,
)


def parse_quantity(value: str) -> float:
    value = value.strip()
    if value in FRACTIONS:
        return FRACTIONS[value]
    if " " in value:
        whole, fraction = value.split(None, 1)
        return float(whole) + parse_quantity(fraction)
    if "/" in value:
        numerator, denominator = value.split("/", 1)
        return float(numerator) / float(denominator)
    return float(value)


def format_number(value: float) -> str:
    if value >= 100:
        return str(round(value))
    if value >= 10:
        return f"{value:.0f}" if abs(value - round(value)) < 0.05 else f"{value:.1f}".rstrip("0").rstrip(".")
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _metric_value(amount: float, unit: str, ingredient: str) -> tuple[float, str] | None:
    unit = re.sub(r"\s+", " ", unit.lower().replace(".", "")).strip()
    if unit in {"oz", "ounce", "ounces"}:
        return amount * 28.349523125, "g"
    if unit in {"lb", "lbs", "pound", "pounds"}:
        return amount * 453.59237, "g"
    if unit in {"fl oz", "fluid ounce", "fluid ounces"}:
        return amount * 29.5735, "ml"
    if unit in {"cup", "cups"}:
        for pattern, grams in CUP_GRAMS:
            if re.search(pattern, ingredient, re.I):
                return amount * grams, "g"
        return amount * 240, "ml"
    if unit in {"tbsp", "tablespoon", "tablespoons"}:
        return amount * 15, "ml"
    if unit in {"tsp", "teaspoon", "teaspoons"}:
        return amount * 5, "ml"
    if unit in {"pint", "pints"}:
        return amount * 568, "ml"
    if unit in {"quart", "quarts"}:
        return amount * 946, "ml"
    if unit in {"gallon", "gallons"}:
        return amount * 3785, "ml"
    if unit in {"kg", "kilogram", "kilograms"}:
        return amount * 1000, "g"
    if unit in {"g", "gram", "grams"}:
        return amount, "g"
    if unit in {"l", "litre", "litres", "liter", "liters"}:
        return amount * 1000, "ml"
    if unit in {"ml", "millilitre", "millilitres", "milliliter", "milliliters"}:
        return amount, "ml"
    return None


def convert_ingredient(text: str, multiplier: float = 1.0) -> str:
    """Convert the leading quantity in an ingredient to metric and scale it."""
    match = QUANTITY_PATTERN.search(text)
    if not match:
        return text
    # Avoid treating temperatures, tin sizes later in a line, etc. as the
    # ingredient quantity: only convert a quantity near the start, allowing
    # bullets and words such as "about".
    prefix = text[:match.start()].strip().lower()
    if prefix not in {"", "-", "•", "about", "approx", "approx.", "approximately", "around"}:
        return text
    first = parse_quantity(match.group("first")) * multiplier
    second = parse_quantity(match.group("second")) * multiplier if match.group("second") else None
    unit = match.group("unit") or ""
    if unit:
        converted_first = _metric_value(first, unit, text)
        converted_second = _metric_value(second, unit, text) if second is not None else None
        if converted_first:
            amount, metric_unit = converted_first
            if metric_unit == "g" and amount >= 1000 and (converted_second is None or converted_second[0] >= 1000):
                amount /= 1000
                metric_unit = "kg"
                if converted_second:
                    converted_second = (converted_second[0] / 1000, "kg")
            elif metric_unit == "ml" and amount >= 1000 and (converted_second is None or converted_second[0] >= 1000):
                amount /= 1000
                metric_unit = "l"
                if converted_second:
                    converted_second = (converted_second[0] / 1000, "l")
            quantity = format_number(amount)
            if converted_second:
                quantity += f"–{format_number(converted_second[0])}"
            replacement = f"{quantity} {metric_unit}"
        else:
            replacement = match.group(0)
    else:
        quantity = format_number(first)
        if second is not None:
            quantity += f"–{format_number(second)}"
        replacement = quantity
    return text[:match.start()] + replacement + text[match.end():]


def convert_method_temperature(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        fahrenheit = float(match.group(1))
        celsius = round((fahrenheit - 32) * 5 / 9)
        return f"{celsius}°C"
    return re.sub(r"\b(\d{2,3})\s*(?:°\s*)?(?:F|fahrenheit)\b", replace, text, flags=re.I)


class FetchError(RuntimeError):
    def __init__(
        self, message: str, status: int | None = None,
        retry_after: float | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def parse_retry_after(value: str, *, now: datetime | None = None) -> float | None:
    """Parse a Retry-After header as seconds (delta or HTTP date)."""
    value = (value or "").strip()
    if not value:
        return None
    if value.isdigit():
        return float(value)
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    return max(0.0, (parsed - current).total_seconds())


class Fetcher:
    def __init__(self, state: dict[str, Any], timeout: float = 20, max_bytes: int = 3_000_000):
        self.state = state
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.last_request_at: dict[str, float] = {}

    def fetch(
        self, url: str, *, accept: str, retries: int = 2, delay: float = 1.0,
        conditional: bool = True,
    ) -> tuple[bytes, str, bool]:
        """Return (body, final URL, not_modified).

        Discovery fetches pass ``conditional=False``: a 304 for robots.txt or
        a sitemap index contains no URLs, so honouring validators there can
        permanently strand an empty backfill queue after a state migration.
        """
        url = validate_https_url(url)
        host = urllib.parse.urlsplit(url).hostname or ""
        wait = delay - (time.monotonic() - self.last_request_at.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "Accept-Language": "en-GB,en;q=0.9",
            # urllib does not decompress automatically.  Advertise only
            # encodings we can decode, and decode below even if a CDN
            # compresses without being asked: a gzipped body decoded as
            # text yields metadata-only records with no fetch error.
            "Accept-Encoding": "gzip, deflate",
        }
        cached = self.state.get(url, {}) if isinstance(self.state.get(url), dict) else {}
        if conditional and cached.get("etag"):
            headers["If-None-Match"] = cached["etag"]
        if conditional and cached.get("lastModified"):
            headers["If-Modified-Since"] = cached["lastModified"]
        last_error: Exception | None = None
        for attempt in range(retries + 1):
            self.last_request_at[host] = time.monotonic()
            request = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    final_url = validate_https_url(response.geturl())
                    body = response.read(self.max_bytes + 1)
                    if len(body) > self.max_bytes:
                        raise FetchError(f"Response exceeded {self.max_bytes} bytes")
                    encoding = (response.headers.get("Content-Encoding", "")
                                if response.headers else "").lower()
                    try:
                        if "gzip" in encoding or body[:2] == b"\x1f\x8b":
                            body = gzip.decompress(body)
                        elif "deflate" in encoding:
                            try:
                                body = zlib.decompress(body)
                            except zlib.error:
                                body = zlib.decompress(body, -zlib.MAX_WBITS)
                    except (OSError, EOFError, zlib.error) as error:
                        raise FetchError(f"Could not decompress response: {error}") from error
                    if len(body) > self.max_bytes:
                        raise FetchError(f"Response exceeded {self.max_bytes} bytes")
                    self.state[url] = {
                        "etag": response.headers.get("ETag", ""),
                        "lastModified": response.headers.get("Last-Modified", ""),
                    }
                    return body, final_url, False
            except urllib.error.HTTPError as error:
                if error.code == 304:
                    if conditional:
                        return b"", url, True
                    raise FetchError("HTTP 304 to unconditional request", 304)
                retry_after = parse_retry_after(
                    error.headers.get("Retry-After", "") if error.headers else ""
                )
                last_error = FetchError(
                    f"HTTP {error.code}", error.code, retry_after=retry_after,
                )
                # A 429 is an explicit instruction to slow down.  Do not
                # retry it inside this fetch (and never cap a longer
                # Retry-After to a shorter pause); the source loop records
                # the backoff and stops after repeated 429s.
                if error.code == 429 or error.code not in {408, 425, 500, 502, 503, 504}:
                    break
                pause = min(retry_after, 30) if retry_after is not None else min(2 ** attempt * 2, 20)
            except (urllib.error.URLError, TimeoutError, ValueError) as error:
                last_error = error
                pause = min(2 ** attempt * 2, 20)
            if attempt < retries:
                time.sleep(pause)
        raise FetchError(
            str(last_error) if last_error else "Fetch failed",
            getattr(last_error, "status", None),
            retry_after=getattr(last_error, "retry_after", None),
        )


def richness(recipe: dict[str, Any]) -> tuple[int, int, int]:
    return (
        2 if recipe.get("extractionStatus") == "extracted" else 1 if recipe.get("extractionStatus") == "partial" else 0,
        len(recipe.get("ingredients") or []),
        len(recipe.get("method") or []),
    )


def merge_recipes(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge by canonical URL, preserving richer previously extracted data."""
    by_url: dict[str, dict[str, Any]] = {}
    for recipe in existing + incoming:
        try:
            url = canonicalise_url(recipe.get("url", ""))
        except ValueError:
            continue
        candidate = dict(recipe)
        candidate["url"] = url
        candidate["id"] = recipe_id(url)
        current = by_url.get(url)
        if current is None:
            by_url[url] = candidate
            continue
        # Incoming metadata can refresh title/image, but must not erase a
        # successful extraction when a later fetch is blocked.
        if richness(candidate) >= richness(current):
            merged = {**current, **candidate}
        else:
            merged = {**candidate, **current}
            for key in ("title", "description", "image", "publishedAt", "categories"):
                if candidate.get(key):
                    merged[key] = candidate[key]
            merged["lastCheckedAt"] = candidate.get("lastCheckedAt") or current.get("lastCheckedAt", "")
            if candidate.get("lastError"):
                merged["lastError"] = candidate["lastError"]
        by_url[url] = merged
    # Secondary de-duplication: same source + normalised title.  Keep richer.
    by_title: dict[tuple[str, str], dict[str, Any]] = {}
    for recipe in by_url.values():
        key = (recipe.get("sourceId", ""), re.sub(r"[^a-z0-9]+", " ", recipe.get("title", "").lower()).strip())
        if not key[1]:
            by_title[(recipe["id"], "")] = recipe
        elif key not in by_title or richness(recipe) > richness(by_title[key]):
            by_title[key] = recipe
    return sorted(by_title.values(), key=lambda item: (
        item.get("publishedAt") or "", item.get("title", "").lower(),
    ), reverse=True)


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def write_json_if_changed(path: Path, payload: Any) -> bool:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


# --- Browser-captured (imported) recipes ---------------------------------
# Allrecipes and Serious Eats block automated access, so the reliable route
# is capture in the user's own browser (bookmarklet) followed by import.
# Imported payloads are untrusted input: validate and sanitise strictly,
# whitelist fields, derive the source from the URL host (never trust a
# supplied sourceId/sourceName), and cap every length and count.

IMPORT_SCHEMA_VERSION = 1
MAX_IMPORTED_RECIPES = 50
MAX_INGREDIENTS = 200
MAX_METHOD_STEPS = 200
MAX_CATEGORIES = 30
KNOWN_SOURCE_HOSTS = {
    "allrecipes.com": ("allrecipes", "Allrecipes"),
    "seriouseats.com": ("serious-eats", "Serious Eats"),
    "bbcgoodfood.com": ("bbc-good-food", "BBC Good Food"),
    "thecozycook.com": ("the-cozy-cook", "The Cozy Cook"),
    "connoisseurusveg.com": ("connoisseurus-veg", "Connoisseurus Veg"),
}


def source_for_host(host: str, sources: Iterable[dict[str, Any]] = ()) -> tuple[str, str]:
    """Map a recipe URL host to (sourceId, sourceName)."""
    host = (host or "").lower().removeprefix("www.")
    for source in sources or ():
        site_host = urllib.parse.urlsplit(str(source.get("siteUrl", ""))).hostname or ""
        if site_host.lower().removeprefix("www.") == host and source.get("id"):
            return str(source["id"]), str(source.get("name") or source["id"])
    if host in KNOWN_SOURCE_HOSTS:
        return KNOWN_SOURCE_HOSTS[host]
    label = host.split(".")[0] if host else "imported"
    return slugify(label), label.replace("-", " ").title() or "Imported"


def _capped_text(value: Any, limit: int) -> str:
    return clean_text(value)[:limit].strip()


def _capped_string_list(value: Any, *, max_items: int, max_length: int, field: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list of strings")
    if len(value) > max_items:
        raise ValueError(f"{field} has more than {max_items} items")
    output = []
    for item in value:
        if not isinstance(item, (str, int, float)):
            raise ValueError(f"{field} must contain only strings")
        text = _capped_text(item, max_length)
        if text:
            output.append(text)
    return output


def _capped_minutes(value: Any, field: str) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{field} must be a number of minutes")
    try:
        minutes = int(round(float(value)))
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a number of minutes") from None
    if not 0 <= minutes <= 7 * 24 * 60:
        raise ValueError(f"{field} is out of range")
    return minutes or None


def sanitise_imported_recipe(
    raw: Any,
    sources: Iterable[dict[str, Any]] = (),
    *,
    captured_at: str = "",
) -> dict[str, Any]:
    """Validate one browser-captured recipe; raise ValueError if unsafe."""
    if not isinstance(raw, dict):
        raise ValueError("Each imported recipe must be an object")
    title = _capped_text(raw.get("title") or raw.get("name"), 300)
    if not title:
        raise ValueError("Imported recipe is missing a title")
    url = canonicalise_url(str(raw.get("url") or ""))  # HTTPS only
    image = ""
    if raw.get("image"):
        try:
            image = canonicalise_url(str(raw["image"]))
        except ValueError:
            image = ""  # drop unsafe/non-HTTPS images rather than reject
    ingredients = _capped_string_list(
        raw.get("ingredients"), max_items=MAX_INGREDIENTS, max_length=500,
        field="ingredients")
    method = _capped_string_list(
        raw.get("method"), max_items=MAX_METHOD_STEPS, max_length=2000,
        field="method")
    categories: list[str] = []
    for item in _capped_string_list(
            raw.get("categories"), max_items=MAX_CATEGORIES, max_length=80,
            field="categories"):
        if item not in categories:
            categories.append(item)
    explicit_diet = _capped_string_list(
        raw.get("explicitDiet") or raw.get("suitableForDiet"),
        max_items=10, max_length=120, field="explicitDiet")
    host = urllib.parse.urlsplit(url).hostname or ""
    source_id, source_name = source_for_host(host, sources)
    captured = parse_date(str(raw.get("capturedAt") or captured_at or ""))
    status = ("extracted" if ingredients and method
              else "partial" if ingredients or method else "metadata")
    return {
        "id": recipe_id(url),
        "title": title,
        "description": _capped_text(raw.get("description"), 2000),
        "url": url,
        "image": image,
        "author": _capped_text(raw.get("author"), 200),
        "sourceId": source_id,
        "sourceName": source_name,
        "publishedAt": parse_date(str(raw.get("publishedAt") or "")),
        "categories": categories,
        "yield": _capped_text(raw.get("yield"), 100),
        "prepMinutes": _capped_minutes(raw.get("prepMinutes"), "prepMinutes"),
        "cookMinutes": _capped_minutes(raw.get("cookMinutes"), "cookMinutes"),
        "totalMinutes": _capped_minutes(raw.get("totalMinutes"), "totalMinutes"),
        "ingredients": ingredients,
        "method": method,
        "dietary": classify_dietary(ingredients, explicit_diet),
        "extractionStatus": status,
        "extractionMethod": "browser-capture",
        "browserImported": True,
        "capturedAt": captured,
        "lastCheckedAt": captured,
    }


def validate_import_payload(
    payload: Any,
    sources: Iterable[dict[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Validate a {schemaVersion: 1, recipes: [...]} capture payload."""
    if not isinstance(payload, dict):
        raise ValueError("Import payload must be a JSON object")
    if payload.get("schemaVersion") != IMPORT_SCHEMA_VERSION:
        raise ValueError("Import payload schemaVersion must be 1")
    recipes = payload.get("recipes")
    if not isinstance(recipes, list) or not recipes:
        raise ValueError("Import payload must contain a non-empty recipes list")
    if len(recipes) > MAX_IMPORTED_RECIPES:
        raise ValueError(f"Import payload has more than {MAX_IMPORTED_RECIPES} recipes")
    captured_at = str(payload.get("capturedAt") or "")
    sanitised = [
        sanitise_imported_recipe(item, sources, captured_at=captured_at)
        for item in recipes
    ]
    # Dedupe within the payload by canonical URL, keeping the richer record.
    by_url: dict[str, dict[str, Any]] = {}
    for recipe in sanitised:
        current = by_url.get(recipe["url"])
        if current is None or richness(recipe) >= richness(current):
            by_url[recipe["url"]] = recipe
    return list(by_url.values())


def load_imported_recipes(
    path: Path,
    sources: Iterable[dict[str, Any]] = (),
) -> list[dict[str, Any]]:
    """Load data/imported-recipes.json; absence is normal, not an error."""
    if not path.exists():
        return []
    payload = load_json(path, {})
    if isinstance(payload, dict) and isinstance(payload.get("recipes"), list) \
            and not payload["recipes"]:
        return []
    return validate_import_payload(payload, sources)


def merge_imported_recipes(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge imported recipes by canonical URL, preferring richer records."""
    by_url: dict[str, dict[str, Any]] = {}
    for recipe in existing + incoming:
        url = recipe["url"]
        current = by_url.get(url)
        if current is None or richness(recipe) >= richness(current):
            by_url[url] = recipe
    return sorted(by_url.values(), key=lambda item: item["url"])


def apply_imported_health(
    health_records: list[dict[str, Any]],
    catalogue: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Recompute per-source counts from the final catalogue.

    This makes browser-imported recipes count towards source health even
    when their source is not a configured indexer source, and adds a health
    record for imported-only sources.
    """
    by_source: dict[str, list[dict[str, Any]]] = {}
    for recipe in catalogue:
        by_source.setdefault(str(recipe.get("sourceId", "")), []).append(recipe)
    known = set()
    for record in health_records:
        source_id = str(record.get("sourceId", ""))
        known.add(source_id)
        recipes = by_source.get(source_id, [])
        record["extracted"] = sum(r.get("extractionStatus") == "extracted" for r in recipes)
        record["partial"] = sum(r.get("extractionStatus") == "partial" for r in recipes)
        record["metadataOnly"] = sum(r.get("extractionStatus") == "metadata" for r in recipes)
        record["browserImported"] = sum(bool(r.get("browserImported")) for r in recipes)
    for source_id, recipes in sorted(by_source.items()):
        if source_id in known or not any(r.get("browserImported") for r in recipes):
            continue
        health_records.append({
            "sourceId": source_id,
            "sourceName": recipes[0].get("sourceName") or source_id,
            "status": "ok",
            "lastCheckedAt": "",
            "lastSuccessAt": "",
            "lastError": "",
            "errors": [],
            "candidatesDiscovered": len(recipes),
            "filteredOut": 0,
            "queuedRemaining": 0,
            "processedThisRun": 0,
            "unseenProcessed": 0,
            "retryProcessed": 0,
            "discovered": len(recipes),
            "extracted": sum(r.get("extractionStatus") == "extracted" for r in recipes),
            "partial": sum(r.get("extractionStatus") == "partial" for r in recipes),
            "metadataOnly": sum(r.get("extractionStatus") == "metadata" for r in recipes),
            "browserImported": sum(bool(r.get("browserImported")) for r in recipes),
            "blocked": 0,
            "processBudget": 0,
            "sitemapFilesFetched": 0,
            "sitemapFilesQueued": 0,
            "sitemapFilesFilteredOut": 0,
            "sitemapUrlsDiscovered": 0,
        })
    return health_records


def discover_feed_urls(html_text: str, base: str) -> list[str]:
    urls = []
    for tag in re.findall(r"<link\b[^>]*>", html_text, re.I):
        attrs = dict(re.findall(r"([\w-]+)\s*=\s*[\"']([^\"']*)[\"']", tag))
        if "alternate" in attrs.get("rel", "").lower() and any(
            kind in attrs.get("type", "").lower() for kind in ("rss", "atom", "xml")
        ):
            url = absolute_https_url(attrs.get("href", ""), base)
            if url and url not in urls:
                urls.append(url)
    return urls


def _source_budget(source: dict[str, Any], key: str, default: int, override: int | None) -> int:
    try:
        value = int(source.get(key, default))
    except (TypeError, ValueError):
        value = default
    if override is not None:
        value = min(value, override)
    return max(0, value)



def sitemap_url_matches(url: str, source: dict[str, Any], *, root: bool = False) -> bool:
    """Apply child-sitemap include/exclude patterns.

    Configured/robots-discovered roots bypass include patterns (they are
    indexes, e.g. BBC's /sitemap.xml), while nested children must match
    ``sitemapIncludePatterns`` when configured (BBC: only *-recipe.xml).
    Exclude patterns apply to roots and children alike.
    """
    try:
        path = urllib.parse.urlsplit(canonicalise_url(url)).path or "/"
    except ValueError:
        return False
    for pattern in source.get("sitemapExcludePatterns") or []:
        try:
            if re.search(pattern, path, re.I):
                return False
        except re.error:
            continue
    if root:
        return True
    includes = source.get("sitemapIncludePatterns") or []
    if not includes:
        return True
    for pattern in includes:
        try:
            if re.search(pattern, path, re.I):
                return True
        except re.error:
            continue
    return False


def _sitemap_child_sort_key(url: str) -> tuple[int, int, str]:
    """Newest dated child sitemap first (e.g. 2026-Q4 before 2008-Q1)."""
    path = urllib.parse.urlsplit(url).path
    match = re.search(r"(\d{4})-Q([1-4])", path, re.I)
    if match:
        return (-int(match.group(1)), -int(match.group(2)), url)
    match = re.search(r"(\d{4})[-_/](\d{1,2})", path)
    if match:
        return (-int(match.group(1)), -int(match.group(2)), url)
    return (0, 0, url)


def _initial_source_state(
    source: dict[str, Any],
    existing_by_url: dict[str, dict[str, Any]],
    saved: dict[str, Any] | None,
    now: datetime,
) -> dict[str, Any]:
    state = dict(saved or {})
    urls = dict(state.get("urls") or {})
    # Migration: every recipe already in recipes.json/shards is known, so the
    # first Phase 1 run backfills unseen URLs instead of repeating batch one.
    for url, recipe in existing_by_url.items():
        if recipe.get("sourceId") != source["id"] or url in urls:
            continue
        status = recipe.get("extractionStatus") or "metadata"
        checked = parse_iso_datetime(recipe.get("lastCheckedAt", "")) or now
        if recipe.get("browserImported") and status == "extracted":
            # Browser-captured recipes are not refetched: the source blocks
            # automated access, which is why they were captured manually.
            next_retry = checked + timedelta(days=3650)
        elif status == "extracted":
            next_retry = checked + timedelta(days=30)
        elif recipe.get("lastError"):
            next_retry = checked + timedelta(days=7)
        elif status == "partial":
            next_retry = checked + timedelta(days=7)
        else:
            next_retry = checked + timedelta(days=14)
        urls[url] = {
            "status": status,
            "attempts": 1,
            "lastAttemptAt": recipe.get("lastCheckedAt", ""),
            "lastSuccessAt": recipe.get("lastCheckedAt", "") if status == "extracted" else "",
            "nextRetryAt": iso_after(next_retry),
            "lastError": recipe.get("lastError", ""),
        }
    state["urls"] = urls
    state["pendingUrls"] = list(dict.fromkeys(state.get("pendingUrls") or []))
    sitemap = dict(state.get("sitemap") or {})
    sitemap.setdefault("queue", [])
    sitemap.setdefault("seen", [])
    sitemap.setdefault("complete", False)
    state["sitemap"] = sitemap
    return state


def _retry_delay_days(status: str, attempts: int, http_status: int | None) -> int:
    if status == "extracted":
        return 30
    if http_status in {401, 403, 429}:
        return min(30, 7 * (2 ** max(0, attempts - 1)))
    if status == "partial":
        return 7
    if status == "metadata":
        return 14
    return min(14, 2 ** max(0, attempts - 1))


def index_source(
    source: dict[str, Any],
    existing_by_url: dict[str, dict[str, Any]],
    fetcher: Fetcher,
    *,
    max_recipes: int | None = None,
    max_sitemap_urls: int | None = None,
    source_state: dict[str, Any] | None = None,
    now: datetime | None = None,
    clock: Any = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    started = iso_after(now)
    process_budget = _source_budget(source, "processBudget", 80, max_recipes)
    try:
        time_budget = float(source.get("timeBudgetSeconds", 900))
    except (TypeError, ValueError):
        time_budget = 900.0
    time_budget = max(1.0, time_budget)
    try:
        blocked_stop_after = int(source.get("blockedStopAfter", 10))
    except (TypeError, ValueError):
        blocked_stop_after = 10
    blocked_stop_after = max(1, blocked_stop_after)
    clock = clock or time.monotonic
    source_started_at = clock()
    def time_budget_exceeded() -> bool:
        return clock() - source_started_at >= time_budget
    sitemap_url_limit = _source_budget(source, "sitemapUrlLimit", 300, max_sitemap_urls)
    sitemap_file_limit = _source_budget(source, "sitemapFileLimit", 20, None)
    # Cap stored pending URLs so a suddenly accessible huge sitemap cannot
    # bloat index state unboundedly.  queuedRemaining still reports the
    # honest total; unstored candidates are rediscovered next run.
    pending_limit = _source_budget(source, "pendingUrlLimit", 10000, None)
    state = _initial_source_state(source, existing_by_url, source_state, now)
    state["pendingUrls"] = state["pendingUrls"][:pending_limit]
    health: dict[str, Any] = {
        "sourceId": source["id"],
        "sourceName": source["name"],
        "status": "error",
        "lastCheckedAt": started,
        "lastSuccessAt": "",
        "lastError": "",
        "errors": [],
        "candidatesDiscovered": 0,
        "filteredOut": 0,
        "queuedRemaining": 0,
        "processedThisRun": 0,
        "unseenProcessed": 0,
        "retryProcessed": 0,
        "discovered": 0,
        "extracted": 0,
        "partial": 0,
        "metadataOnly": 0,
        "blocked": 0,
        "processBudget": process_budget,
        "sitemapFilesFetched": 0,
        "sitemapFilesQueued": 0,
        "sitemapFilesFilteredOut": 0,
        "sitemapUrlsDiscovered": 0,
        "pendingUrlLimit": pending_limit,
        "pendingStored": 0,
        "browserImported": 0,
        "rateLimited": False,
        "rateLimitStopped": False,
        "rateLimitRetryAfterSeconds": None,
        "timeBudgetSeconds": time_budget,
        "elapsedSeconds": 0,
        "timeBudgetExceeded": False,
        "blockedStopAfter": blocked_stop_after,
        "blockedStopped": False,
        # Why DOM-card extraction missed, aggregated over pages that ended
        # metadata/partial this run.  Counts only; no recipe content.
        "domCardDiagnostics": {
            "pages": 0, "ingredientsHeading": 0, "methodHeading": 0,
            "cardContext": 0, "ingredientSectionItems": 0,
            "methodSectionItems": 0, "classCard": 0, "listItems": 0,
            "replacementChars": 0,
        },
        # Opt-in WordPress REST fallback outcomes (counts only).
        "wordpressRest": {
            "attempts": 0, "extracted": 0, "partial": 0,
            "noMatch": 0, "errors": 0,
            "noMatchReasons": {
                reason: 0 for reason in WORDPRESS_REST_NO_MATCH_REASONS
            },
            # DOM-card shape of the REST content.rendered actually
            # received, aggregated over attempts with content.  Counts
            # only; proves whether the card was present in REST content.
            "contentDiagnostics": {
                "pages": 0, "ingredientsHeading": 0, "methodHeading": 0,
                "cardContext": 0, "ingredientSectionItems": 0,
                "methodSectionItems": 0, "classCard": 0, "listItems": 0,
                "replacementChars": 0,
            },
        },
    }
    errors: list[str] = []
    delay = float(source.get("requestDelaySeconds", 1))

    # Candidate pool: pending backfill URLs first as stubs, feed metadata
    # replaces stubs, then newly discovered sitemap URLs are appended.
    candidates: dict[str, dict[str, Any]] = {}
    candidate_order: dict[str, int] = {}
    filtered_urls: set[str] = set()

    def add_candidate(recipe: dict[str, Any], *, front: bool = False) -> None:
        url = recipe.get("url", "")
        try:
            url = canonicalise_url(url)
        except ValueError:
            return
        if not url_matches_source(url, source):
            filtered_urls.add(url)
            return
        recipe = dict(recipe)
        recipe["url"] = url
        recipe["id"] = recipe_id(url)
        if url not in candidates:
            candidate_order[url] = len(candidate_order)
            candidates[url] = recipe
        elif richness(recipe) > richness(candidates[url]) or recipe.get("description"):
            candidates[url] = {**candidates[url], **recipe}
        if front:
            candidate_order[url] = -1000000 + len(candidate_order)

    for url in state["pendingUrls"]:
        add_candidate({
            "id": recipe_id(url) if url else "",
            "title": slugify(urllib.parse.urlsplit(url).path.strip("/").split("/")[-1]).replace("-", " ").title(),
            "description": "", "url": url, "image": "",
            "sourceId": source["id"], "sourceName": source["name"],
            "publishedAt": "", "categories": [], "ingredients": [], "method": [],
            "extractionStatus": "metadata", "extractionMethod": "pending",
        })

    feed_urls = list(source.get("feedUrls") or [])
    if source.get("feedUrl"):
        feed_urls.append(source["feedUrl"])
    # An explicit empty feedUrls list disables feed discovery (e.g. a feed
    # that redirects to plain HTTP); discovery only fills an absent config.
    if not feed_urls and "feedUrls" not in source and source.get("siteUrl"):
        try:
            body, final_url, _ = fetcher.fetch(
                source["siteUrl"], accept="text/html,application/xhtml+xml", delay=delay,
            )
            feed_urls = discover_feed_urls(body.decode("utf-8", "replace"), final_url)
        except Exception as error:
            errors.append(f"Feed discovery: {error}")
    for feed_url in feed_urls:
        if time_budget_exceeded():
            health["timeBudgetExceeded"] = True
            errors.append(f"Time budget {time_budget:g}s exceeded during discovery")
            break
        try:
            body, _, not_modified = fetcher.fetch(
                feed_url,
                accept="application/atom+xml,application/rss+xml,application/xml,text/xml",
                delay=delay,
            )
            if not_modified:
                continue
            for recipe in parse_feed(body, source):
                add_candidate(recipe, front=True)
        except Exception as error:
            errors.append(f"Feed {feed_url}: {error}")

    # Sitemap traversal resumes from the saved queue.  Discovery is always
    # unconditional: robots.txt and sitemap indexes carry no candidate URLs
    # in a 304 response, and honouring ETag/Last-Modified there stranded BBC
    # with an empty queue after the Phase 1 state migration (the old fetch
    # state already held validators for those URLs).  An empty queue is
    # therefore reseeded from configured roots, or robots.txt, regardless of
    # the saved seen set.
    sitemap_state = state["sitemap"]
    if sitemap_state.get("complete"):
        sitemap_state["queue"] = []
        sitemap_state["seen"] = []
        sitemap_state["complete"] = False
    configured: list[str] = []
    for raw_url in source.get("sitemapUrls") or []:
        try:
            url = canonicalise_url(raw_url)
        except ValueError:
            continue
        if url not in configured:
            configured.append(url)
    sitemap_filtered = 0
    queue: list[str] = []
    for raw_url in dict.fromkeys(sitemap_state.get("queue") or []):
        try:
            url = canonicalise_url(raw_url)
        except ValueError:
            sitemap_filtered += 1
            continue
        if url in configured or sitemap_url_matches(url, source):
            if url not in queue:
                queue.append(url)
        else:
            # Drop stale non-recipe children saved by an earlier traversal
            # (e.g. BBC post/editorialList/page/review/glossary sitemaps).
            sitemap_filtered += 1
    seen_sitemaps: set[str] = set()
    for raw_url in sitemap_state.get("seen") or []:
        try:
            seen_sitemaps.add(canonicalise_url(raw_url))
        except ValueError:
            continue
    if not queue:
        # Fresh, completed, or broken/migrated state: forget seen files so
        # the root index and its recipe children are traversed again.
        seen_sitemaps = set()
        roots = list(configured)
        if not roots and source.get("siteUrl"):
            robots_url = urllib.parse.urljoin(source["siteUrl"].rstrip("/") + "/", "robots.txt")
            try:
                body, final_url, not_modified = fetcher.fetch(
                    robots_url, accept="text/plain", retries=0, delay=delay,
                    conditional=False,
                )
                if not not_modified:
                    roots = parse_robots_sitemaps(body.decode("utf-8", "replace"), final_url)
            except Exception as error:
                errors.append(f"Robots {robots_url}: {error}")
        for url in roots:
            if sitemap_url_matches(url, source, root=True):
                if url not in queue:
                    queue.append(url)
            else:
                sitemap_filtered += 1
    else:
        # A newly configured root (BBC sitemap.xml) must be traversed even
        # if an older queue still holds child files.
        for url in reversed(configured):
            if url not in queue and url not in seen_sitemaps:
                queue.insert(0, url)
    sitemap_pages_seen = 0
    files_fetched = 0
    attempted: set[str] = set()
    failed: list[str] = []
    while queue and files_fetched < sitemap_file_limit and sitemap_pages_seen < sitemap_url_limit:
        if time_budget_exceeded():
            health["timeBudgetExceeded"] = True
            errors.append(f"Time budget {time_budget:g}s exceeded during sitemap discovery")
            break
        sitemap_url = queue.pop(0)
        if sitemap_url in seen_sitemaps or sitemap_url in attempted:
            continue
        attempted.add(sitemap_url)
        files_fetched += 1
        try:
            body, _, not_modified = fetcher.fetch(
                sitemap_url, accept="application/xml,text/xml", retries=1,
                delay=delay, conditional=False,
            )
            if not_modified:
                raise FetchError("Sitemap returned 304 to unconditional request", 304)
            pages, nested = parse_sitemap(body)
            allowed_nested: list[str] = []
            for url in nested:
                if sitemap_url_matches(url, source):
                    if url not in seen_sitemaps and url not in queue and url not in attempted:
                        allowed_nested.append(url)
                else:
                    sitemap_filtered += 1
            # Newest recipe shards first, so a bounded run backfills recent
            # historical recipes before decades-old ones.
            for url in sorted(dict.fromkeys(allowed_nested), key=_sitemap_child_sort_key):
                queue.append(url)
            consumed = True
            for url in pages:
                if sitemap_pages_seen >= sitemap_url_limit:
                    # Keep the remainder discoverable next run by not
                    # marking this sitemap as fully consumed.
                    consumed = False
                    if sitemap_url not in queue:
                        queue.insert(0, sitemap_url)
                    break
                sitemap_pages_seen += 1
                add_candidate({
                    "id": recipe_id(url),
                    "title": slugify(urllib.parse.urlsplit(url).path.strip("/").split("/")[-1]).replace("-", " ").title(),
                    "description": "", "url": url, "image": "",
                    "sourceId": source["id"], "sourceName": source["name"],
                    "publishedAt": "", "categories": [], "ingredients": [], "method": [],
                    "extractionStatus": "metadata", "extractionMethod": "sitemap",
                })
            if consumed:
                seen_sitemaps.add(sitemap_url)
        except Exception as error:
            errors.append(f"Sitemap {sitemap_url}: {error}")
            # Retry next run rather than marking a failed file as seen.
            if sitemap_url not in failed:
                failed.append(sitemap_url)
    for url in failed:
        if url not in queue:
            queue.append(url)
    sitemap_state["queue"] = queue
    sitemap_state["seen"] = sorted(seen_sitemaps)
    sitemap_state["complete"] = not queue
    sitemap_state["lastTraversalAt"] = started
    health["sitemapFilesFetched"] = files_fetched
    health["sitemapFilesQueued"] = len(queue)
    health["sitemapFilesFilteredOut"] = sitemap_filtered
    health["sitemapUrlsDiscovered"] = sitemap_pages_seen

    health["candidatesDiscovered"] = len(candidates)
    health["filteredOut"] = len(filtered_urls)
    health["discovered"] = len(candidates)

    existing_for_source = {
        url: recipe for url, recipe in existing_by_url.items()
        if recipe.get("sourceId") == source["id"]
        and (url_matches_source(url, source) or recipe.get("browserImported"))
    }
    # Also queue due retries for known recipes even if they no longer appear
    # in this run's feed/sitemap discovery window.
    for url, recipe in existing_for_source.items():
        if recipe.get("browserImported") and recipe.get("extractionStatus") == "extracted":
            continue  # never refetch browser-captured recipes
        if url not in candidates:
            add_candidate({
                "id": recipe.get("id") or recipe_id(url),
                "title": recipe.get("title", ""), "description": recipe.get("description", ""),
                "url": url, "image": recipe.get("image", ""),
                "sourceId": source["id"], "sourceName": source["name"],
                "publishedAt": recipe.get("publishedAt", ""),
                "categories": recipe.get("categories", []),
                "ingredients": [], "method": [],
                "extractionStatus": "metadata", "extractionMethod": "retry",
            })
    health["candidatesDiscovered"] = len(candidates)
    health["discovered"] = len(candidates)

    unseen: list[str] = []
    retries: list[str] = []
    stale_extracted: list[str] = []
    for url in sorted(candidates, key=lambda item: candidate_order.get(item, 0)):
        record = state["urls"].get(url)
        previous = existing_for_source.get(url)
        if previous and previous.get("browserImported") \
                and previous.get("extractionStatus") == "extracted":
            continue  # captured in the browser; do not refetch or queue
        if url not in existing_for_source and not record:
            unseen.append(url)
            continue
        status = (previous or {}).get("extractionStatus") or (record or {}).get("status") or "metadata"
        next_retry = parse_iso_datetime((record or {}).get("nextRetryAt", ""))
        if next_retry is None:
            checked = parse_iso_datetime((previous or {}).get("lastCheckedAt", ""))
            next_retry = (checked + timedelta(days=30)) if checked and status == "extracted" else now
        # An extractor-fix source may force metadata-only records due now;
        # otherwise they would wait out the normal 14-day metadata backoff.
        forced_metadata_retry = bool(
            source.get("prioritiseMetadataRetries")
            and previous
            and previous.get("extractionStatus") == "metadata"
            and not previous.get("lastError")
        )
        if next_retry <= now or forced_metadata_retry:
            if status == "extracted":
                stale_extracted.append(url)
            else:
                retries.append(url)
    retries.sort(key=lambda url: (state["urls"].get(url) or {}).get("nextRetryAt", ""))
    if source.get("prioritiseMetadataRetries"):
        # Used after an extractor fix (Lazy Cat Kitchen DOM card): reprocess
        # due metadata-only records before unseen backfill so already-known
        # recipes gain ingredients/method promptly instead of waiting for
        # the whole unseen queue to drain.
        metadata_retries = [
            url for url in retries
            if ((existing_for_source.get(url) or {}).get("extractionStatus") == "metadata")
        ]
        other_retries = [url for url in retries if url not in set(metadata_retries)]
        selected_urls = (metadata_retries + unseen + other_retries + stale_extracted)[:process_budget]
    else:
        selected_urls = (unseen + retries + stale_extracted)[:process_budget]
    selected_set = set(selected_urls)
    # Provisional counts; corrected below to attempted URLs if a rate-limit
    # stop leaves part of the selected batch untouched.
    health["queuedRemaining"] = max(
        0, len(unseen) + len(retries) + len(stale_extracted) - len(selected_urls)
    )
    health["processedThisRun"] = len(selected_urls)
    health["unseenProcessed"] = sum(url in set(unseen) for url in selected_urls)
    health["retryProcessed"] = len(selected_urls) - health["unseenProcessed"]
    try:
        rate_limit_stop_after = int(source.get("rateLimitStopAfter", 3))
    except (TypeError, ValueError):
        rate_limit_stop_after = 3
    rate_limit_stop_after = max(1, rate_limit_stop_after)
    consecutive_429 = 0
    consecutive_blocked = 0
    attempted_urls: list[str] = []

    output: list[dict[str, Any]] = []
    for url in selected_urls:
        if time_budget_exceeded():
            health["timeBudgetExceeded"] = True
            errors.append(
                f"Time budget {time_budget:g}s exceeded; stopping this "
                "source for the run and keeping remaining candidates queued")
            break
        attempted_urls.append(url)
        metadata = candidates[url]
        previous = existing_for_source.get(url)
        recipe = dict(metadata)
        recipe["lastCheckedAt"] = started
        http_status: int | None = None
        retry_after_seconds: float | None = None
        # Conditional requests are only safe when the previous record is
        # already extracted: a 304 reuses it verbatim.  For metadata-only
        # or partial records (including prioritised metadata retries after
        # an extractor fix) a 304 would strand the record forever, because
        # the improved extractor never sees a body for an unchanged page.
        # That is what happened to Lazy Cat Kitchen: its 75 prioritised
        # retries mostly returned 304 and stayed metadata-only despite the
        # new DOM-card fallback.  Fetch those unconditionally; the request
        # count and per-source budget/delay are unchanged.
        conditional = bool(
            previous and previous.get("extractionStatus") == "extracted")
        fetched_html = ""
        try:
            body, final_url, not_modified = fetcher.fetch(
                url, accept="text/html,application/xhtml+xml", delay=delay,
                conditional=conditional,
            )
            if not_modified and previous:
                recipe = dict(previous)
            else:
                fallback = dict(metadata)
                fallback["url"] = canonicalise_url(final_url)
                fallback["id"] = recipe_id(fallback["url"])
                if not url_matches_source(fallback["url"], source):
                    recipe = dict(metadata)
                    recipe["extractionStatus"] = "metadata"
                    recipe["lastError"] = "Redirected outside recipe URL pattern"
                    errors.append(f"{url}: redirected outside recipe URL pattern")
                else:
                    fetched_html = body.decode("utf-8", "replace")
                    recipe = extract_recipe_from_html(fetched_html, fallback)
                    if (
                        source.get("wordpressRest")
                        and recipe.get("extractionStatus") != "extracted"
                        and wordpress_rest_url(fallback["url"], source)
                    ):
                        # Some WordPress themes serve automated page fetches
                        # without the recipe card (Lazy Cat Kitchen in
                        # GitHub Actions: real pages, zero card headings),
                        # while the public REST post content contains it.
                        # This opt-in fallback runs inside the same selected
                        # candidate, with the same per-host delay and the
                        # same 429 stop/backoff handling as a page fetch.
                        rest_health = health["wordpressRest"]
                        rest_health["attempts"] += 1

                        def record_no_match(reason: str | None) -> None:
                            rest_health["noMatch"] += 1
                            reasons = rest_health.setdefault(
                                "noMatchReasons", {})
                            key = reason if reason in (
                                WORDPRESS_REST_NO_MATCH_REASONS) else "empty"
                            reasons[key] = reasons.get(key, 0) + 1

                        try:
                            rest_recipe, rest_reason, rest_diagnostics = (
                                fetch_wordpress_rest_recipe(
                                    fetcher, source, fallback["url"],
                                    {**fallback, **recipe}, delay=delay,
                                ))
                            if rest_diagnostics:
                                content_diagnostics = rest_health.setdefault(
                                    "contentDiagnostics", {})
                                for key, value in rest_diagnostics.items():
                                    content_diagnostics[key] = (
                                        content_diagnostics.get(key, 0) + value)
                        except Exception as rest_error:
                            rest_status = getattr(rest_error, "status", None)
                            if rest_status == 404:
                                record_no_match("empty")
                            elif rest_status in {401, 403, 429}:
                                rest_health["errors"] += 1
                                http_status = rest_status
                                retry_after_seconds = getattr(
                                    rest_error, "retry_after", None)
                                health["blocked"] += 1
                                if rest_status == 429:
                                    consecutive_429 += 1
                                    health["rateLimited"] = True
                                    if retry_after_seconds is not None:
                                        current = health.get(
                                            "rateLimitRetryAfterSeconds")
                                        health["rateLimitRetryAfterSeconds"] = (
                                            retry_after_seconds if current is None
                                            else max(float(current),
                                                     retry_after_seconds)
                                        )
                                recipe["lastError"] = str(rest_error)
                                errors.append(
                                    f"{url}: WordPress REST {rest_error}")
                            else:
                                rest_health["errors"] += 1
                                errors.append(
                                    f"{url}: WordPress REST {rest_error}")
                        else:
                            if rest_recipe and richness(rest_recipe) > richness(recipe):
                                recipe = rest_recipe
                                status_key = (
                                    "extracted"
                                    if recipe.get("extractionStatus") == "extracted"
                                    else "partial"
                                )
                                rest_health[status_key] += 1
                            elif rest_recipe:
                                # Extracted/partial but no richer than the
                                # page record, so it was not adopted.
                                record_no_match("extractionMetadata")
                            else:
                                record_no_match(rest_reason)
            recipe["lastCheckedAt"] = started
            if not recipe.get("lastError"):
                recipe.pop("lastError", None)
        except Exception as error:
            http_status = getattr(error, "status", None)
            retry_after_seconds = getattr(error, "retry_after", None)
            if http_status in {401, 403, 429}:
                health["blocked"] += 1
            if http_status == 429:
                consecutive_429 += 1
                health["rateLimited"] = True
                if retry_after_seconds is not None:
                    current = health.get("rateLimitRetryAfterSeconds")
                    health["rateLimitRetryAfterSeconds"] = (
                        retry_after_seconds if current is None
                        else max(float(current), retry_after_seconds)
                    )
            else:
                consecutive_429 = 0
            recipe["lastError"] = str(error)
            if previous and richness(previous) > richness(recipe):
                recipe = {**recipe, **previous, "lastCheckedAt": started, "lastError": str(error)}
            errors.append(f"{url}: {error}")
        if http_status is None:
            consecutive_429 = 0
            consecutive_blocked = 0
        elif http_status in {401, 403}:
            consecutive_blocked += 1
        else:
            consecutive_blocked = 0
        if fetched_html and recipe.get("extractionStatus") != "extracted":
            diagnostics = health["domCardDiagnostics"]
            for key, value in dom_card_diagnostics(fetched_html).items():
                diagnostics[key] = diagnostics.get(key, 0) + value
        recipe.setdefault("dietary", classify_dietary(recipe.get("ingredients", [])))
        output.append(recipe)

        record = dict(state["urls"].get(url) or {})
        attempts = int(record.get("attempts") or 0) + 1
        status = recipe.get("extractionStatus") or "metadata"
        if recipe.get("lastError") and status != "extracted":
            status = "blocked" if http_status in {401, 403, 429} else "error"
        next_retry = now + timedelta(days=_retry_delay_days(status, attempts, http_status))
        if http_status == 429 and retry_after_seconds is not None:
            next_retry = max(next_retry, now + timedelta(seconds=retry_after_seconds))
        record.update({
            "status": status,
            "attempts": attempts,
            "lastAttemptAt": started,
            "nextRetryAt": iso_after(next_retry),
            "lastError": recipe.get("lastError", ""),
        })
        if http_status == 429:
            record["retryAfterSeconds"] = retry_after_seconds
        if recipe.get("extractionStatus") == "extracted" and not recipe.get("lastError"):
            record["lastSuccessAt"] = started
        state["urls"][recipe.get("url", url)] = record
        if recipe.get("url") != url:
            state["urls"][url] = record
        if consecutive_429 >= rate_limit_stop_after:
            health["rateLimitStopped"] = True
            errors.append(
                f"Rate limited (HTTP 429) {consecutive_429} times in a row; "
                "stopping this source for the run and keeping remaining "
                "candidates queued"
            )
            break
        if consecutive_blocked >= blocked_stop_after:
            health["blockedStopped"] = True
            errors.append(
                f"Blocked (HTTP 401/403) {consecutive_blocked} times in a row; "
                "stopping this source for the run and keeping remaining "
                "candidates queued")
            break

    attempted_set = set(attempted_urls)
    health["processedThisRun"] = len(attempted_urls)
    health["unseenProcessed"] = sum(url in set(unseen) for url in attempted_urls)
    health["retryProcessed"] = len(attempted_urls) - health["unseenProcessed"]
    health["queuedRemaining"] = max(
        0,
        len(unseen) + len(retries) + len(stale_extracted) - len(attempted_urls),
    )
    # Pending = unseen candidates not attempted this run, including any
    # selected batch left untouched by a rate-limit stop.  Known retry URLs
    # are tracked in urls/nextRetryAt rather than pendingUrls.
    pending = [url for url in unseen if url not in attempted_set]
    state["pendingUrls"] = pending[:pending_limit]
    health["pendingStored"] = len(state["pendingUrls"])

    health["elapsedSeconds"] = round(max(0.0, clock() - source_started_at), 3)
    catalogue = merge_recipes(list(existing_for_source.values()), output)
    health["extracted"] = sum(item.get("extractionStatus") == "extracted" for item in catalogue)
    health["partial"] = sum(item.get("extractionStatus") == "partial" for item in catalogue)
    health["metadataOnly"] = sum(item.get("extractionStatus") == "metadata" for item in catalogue)
    health["browserImported"] = sum(bool(item.get("browserImported")) for item in catalogue)
    if catalogue and (health["extracted"] or health["partial"]):
        health["status"] = "ok" if not errors else "degraded"
        health["lastSuccessAt"] = started
    elif catalogue or candidates:
        health["status"] = "degraded"
        health["lastSuccessAt"] = started
    if errors:
        health["errors"] = errors[:10]
        health["lastError"] = "; ".join(errors[:5])[:1000]
    return output, health, state


SHARD_SIZE = 250
SEARCH_FIELDS = (
    "id", "title", "description", "url", "image", "sourceId", "sourceName",
    "publishedAt", "categories", "dietary", "extractionStatus",
    "extractionMethod", "totalMinutes", "prepMinutes", "cookMinutes", "yield",
    "browserImported", "capturedAt",
)


def load_existing_recipes(recipes_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load full legacy recipes.json or a Phase 1 manifest plus shards."""
    payload = load_json(recipes_path, {"recipes": [], "sourceHealth": []})
    if not isinstance(payload, dict):
        return {}, []
    recipes = payload.get("recipes")
    if isinstance(recipes, list) and recipes:
        return payload, recipes
    shard_paths = payload.get("shards") or []
    loaded: list[dict[str, Any]] = []
    for shard in shard_paths:
        shard_text = str(shard)
        relative = shard_text[5:] if shard_text.startswith("data/") else shard_text
        candidates = [
            recipes_path.parent / relative,
            recipes_path.parent.parent / shard_text,
            recipes_path.parent / Path(shard_text).name,
        ]
        shard_path = next((path for path in candidates if path.exists()), candidates[0])
        shard_payload = load_json(shard_path, {})
        shard_recipes = shard_payload.get("recipes") if isinstance(shard_payload, dict) else None
        if isinstance(shard_recipes, dict):
            loaded.extend(shard_recipes.values())
        elif isinstance(shard_recipes, list):
            loaded.extend(shard_recipes)
    if loaded:
        return payload, loaded
    return payload, recipes if isinstance(recipes, list) else []


def build_shards(
    recipes: list[dict[str, Any]],
    *,
    generated_at: str,
    source_health: list[dict[str, Any]],
    shard_size: int = SHARD_SIZE,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, dict[str, Any]]]:
    """Return (manifest, search index, {relative shard path: payload})."""
    ordered = sorted(recipes, key=lambda item: item.get("id", ""))
    shards: dict[str, dict[str, Any]] = {}
    search_recipes: list[dict[str, Any]] = []
    for offset in range(0, max(len(ordered), 1), shard_size):
        chunk = ordered[offset:offset + shard_size]
        shard_name = f"recipe-shards/shard-{offset // shard_size:03d}.json"
        shards[shard_name] = {
            "schemaVersion": 2,
            "generatedAt": generated_at,
            "recipes": {recipe["id"]: recipe for recipe in chunk},
        }
        for recipe in chunk:
            record = {field: recipe.get(field) for field in SEARCH_FIELDS}
            record["ingredientText"] = " ".join(recipe.get("ingredients") or [])
            record["shard"] = f"data/{shard_name}"
            search_recipes.append(record)
    # Preserve catalogue order (newest first) in the search index.
    by_id = {record["id"]: record for record in search_recipes}
    search_recipes = [by_id[recipe["id"]] for recipe in recipes if recipe.get("id") in by_id]
    shard_paths = [f"data/{name}" for name in shards]
    manifest = {
        "schemaVersion": 2,
        "generatedAt": generated_at,
        "seed": not recipes,
        "searchIndex": "data/search-index.json",
        "shards": shard_paths,
        "recipeCount": len(recipes),
        "sourceHealth": source_health,
    }
    search_index = {
        "schemaVersion": 2,
        "generatedAt": generated_at,
        "seed": not recipes,
        "shards": shard_paths,
        "recipeCount": len(recipes),
        "recipes": search_recipes,
        "sourceHealth": source_health,
    }
    return manifest, search_index, shards


def write_sharded_data(
    recipes_path: Path,
    recipes: list[dict[str, Any]],
    *,
    generated_at: str,
    source_health: list[dict[str, Any]],
) -> bool:
    manifest, search_index, shards = build_shards(
        recipes, generated_at=generated_at, source_health=source_health)
    data_dir = recipes_path.parent
    changed = False
    changed |= write_json_if_changed(data_dir / "search-index.json", search_index)
    for relative, payload in shards.items():
        changed |= write_json_if_changed(data_dir / relative, payload)
    shard_dir = data_dir / "recipe-shards"
    if shard_dir.exists():
        expected = {Path(name).name for name in shards}
        for existing in shard_dir.glob("shard-*.json"):
            if existing.name not in expected:
                existing.unlink()
                changed = True
    changed |= write_json_if_changed(recipes_path, manifest)
    return changed


def prune_non_matching(
    recipes: list[dict[str, Any]],
    sources_by_id: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    kept: list[dict[str, Any]] = []
    pruned = 0
    for recipe in recipes:
        source = sources_by_id.get(recipe.get("sourceId", ""))
        if source is None and recipe.get("sourceId") and not recipe.get("browserImported"):
            # Source removed from config (e.g. blocked/metadata-only):
            # drop its non-extracted records, keep any full extraction.
            if recipe.get("extractionStatus") != "extracted":
                pruned += 1
                continue
        if source and not url_matches_source(recipe.get("url", ""), source):
            if recipe.get("extractionStatus") != "extracted":
                pruned += 1
                continue
        kept.append(recipe)
    return kept, pruned


def run_index(args: argparse.Namespace) -> int:
    sources_payload = load_json(args.sources, {"sources": []})
    all_sources = sources_payload.get("sources", [])
    sources = [source for source in all_sources if source.get("enabled", True)]
    sources_by_id = {source["id"]: source for source in all_sources if source.get("id")}
    existing_payload, existing = load_existing_recipes(args.recipes)
    existing, pruned = prune_non_matching(existing, sources_by_id)
    # Browser-captured recipes for blocked sources.  The file is created by
    # the approved import workflow; its absence is normal.
    try:
        imported = load_imported_recipes(args.imported, all_sources)
    except (ValueError, json.JSONDecodeError) as error:
        print(f"Ignoring invalid imported recipes file: {error}")
        imported = []
    if imported:
        print(f"Merging {len(imported)} browser-imported recipes.")
        existing = merge_recipes(existing, imported)
        existing, pruned_imported = prune_non_matching(existing, sources_by_id)
        pruned += pruned_imported
    if pruned:
        print(f"Pruned {pruned} non-matching metadata records.")
    existing_by_url = {}
    for recipe in existing:
        try:
            existing_by_url[canonicalise_url(recipe.get("url", ""))] = recipe
        except ValueError:
            continue
    fetch_state = load_json(args.state, {})
    fetcher = Fetcher(fetch_state, timeout=args.timeout, max_bytes=args.max_bytes)
    index_state = load_json(args.index_state, {"schemaVersion": 1, "sources": {}})
    if not isinstance(index_state, dict):
        index_state = {"schemaVersion": 1, "sources": {}}
    index_state["schemaVersion"] = 1
    index_state.setdefault("sources", {})
    incoming: list[dict[str, Any]] = []
    health_records: list[dict[str, Any]] = []
    for source in sources:
        print(f"Indexing {source['name']}…", flush=True)
        recipes, health, source_state = index_source(
            source, existing_by_url, fetcher,
            max_recipes=args.max_recipes_per_source,
            max_sitemap_urls=args.max_sitemap_urls,
            source_state=index_state["sources"].get(source["id"]),
        )
        index_state["sources"][source["id"]] = source_state
        print(
            f"  candidates={health['candidatesDiscovered']} filtered={health['filteredOut']} "
            f"sitemaps={health['sitemapFilesFetched']}/{health['sitemapFilesQueued']}queued/"
            f"{health['sitemapFilesFilteredOut']}filtered/{health['sitemapUrlsDiscovered']}urls "
            f"processed={health['processedThisRun']} queued={health['queuedRemaining']} "
            f"extracted={health['extracted']} partial={health['partial']} "
            f"metadata={health['metadataOnly']} status={health['status']}",
            flush=True,
        )
        incoming.extend(recipes)
        health_records.append(health)
    merged = merge_recipes(existing, incoming)
    merged, pruned_after = prune_non_matching(merged, sources_by_id)
    health_records = apply_imported_health(health_records, merged)
    generated_at = existing_payload.get("generatedAt", "") if isinstance(existing_payload, dict) else ""
    # Decide generatedAt by comparing the would-be manifest/search content
    # without timestamps; only advance it when catalogue/health changes.
    manifest, search_index, _shards = build_shards(
        merged, generated_at="", source_health=health_records)
    old_manifest = load_json(args.recipes, {})
    old_search = load_json(args.recipes.parent / "search-index.json", {})
    comparable_manifest = {**manifest, "generatedAt": ""}
    comparable_old_manifest = {**old_manifest, "generatedAt": ""} if isinstance(old_manifest, dict) else {}
    comparable_search = {**search_index, "generatedAt": ""}
    comparable_old_search = {**old_search, "generatedAt": ""} if isinstance(old_search, dict) else {}
    if comparable_manifest != comparable_old_manifest or comparable_search != comparable_old_search or pruned or pruned_after:
        generated_at = utc_now()
    changed_recipes = write_sharded_data(
        args.recipes, merged, generated_at=generated_at, source_health=health_records)
    changed_state = write_json_if_changed(args.state, fetch_state)
    changed_index_state = write_json_if_changed(args.index_state, index_state)
    print(
        f"Recipes: {len(merged)}; data changed: {changed_recipes}; "
        f"fetch state changed: {changed_state}; index state changed: {changed_index_state}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=Path("data/sources.json"))
    parser.add_argument("--recipes", type=Path, default=Path("data/recipes.json"))
    parser.add_argument("--state", type=Path, default=Path("data/fetch-state.json"))
    parser.add_argument("--index-state", type=Path, default=Path("data/index-state.json"))
    parser.add_argument("--imported", type=Path, default=Path("data/imported-recipes.json"))
    # Optional manual caps only.  Per-source budgets in sources.json are the
    # normal limits; environment variables deliberately do not override them.
    parser.add_argument("--max-recipes-per-source", type=int, default=None)
    parser.add_argument("--max-sitemap-urls", type=int, default=None)
    parser.add_argument("--timeout", type=float, default=20)
    parser.add_argument("--max-bytes", type=int, default=3_000_000)
    return parser


if __name__ == "__main__":
    sys.exit(run_index(build_parser().parse_args()))
