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
import hashlib
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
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


def extract_recipe_from_html(html_text: str, fallback: dict[str, Any]) -> dict[str, Any]:
    jsonld = find_recipe_jsonld(html_text)
    if jsonld:
        recipe = normalise_jsonld_recipe(jsonld, fallback)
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
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class Fetcher:
    def __init__(self, state: dict[str, Any], timeout: float = 20, max_bytes: int = 3_000_000):
        self.state = state
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.last_request_at: dict[str, float] = {}

    def fetch(self, url: str, *, accept: str, retries: int = 2, delay: float = 1.0) -> tuple[bytes, str, bool]:
        """Return (body, final URL, not_modified)."""
        url = validate_https_url(url)
        host = urllib.parse.urlsplit(url).hostname or ""
        wait = delay - (time.monotonic() - self.last_request_at.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "Accept-Language": "en-GB,en;q=0.9",
        }
        cached = self.state.get(url, {}) if isinstance(self.state.get(url), dict) else {}
        if cached.get("etag"):
            headers["If-None-Match"] = cached["etag"]
        if cached.get("lastModified"):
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
                    self.state[url] = {
                        "etag": response.headers.get("ETag", ""),
                        "lastModified": response.headers.get("Last-Modified", ""),
                    }
                    return body, final_url, False
            except urllib.error.HTTPError as error:
                if error.code == 304:
                    return b"", url, True
                last_error = FetchError(f"HTTP {error.code}", error.code)
                if error.code not in {408, 425, 429, 500, 502, 503, 504}:
                    break
                retry_after = error.headers.get("Retry-After", "") if error.headers else ""
                pause = min(float(retry_after), 30) if retry_after.isdigit() else min(2 ** attempt * 2, 20)
            except (urllib.error.URLError, TimeoutError, ValueError) as error:
                last_error = error
                pause = min(2 ** attempt * 2, 20)
            if attempt < retries:
                time.sleep(pause)
        raise FetchError(str(last_error) if last_error else "Fetch failed",
                         getattr(last_error, "status", None))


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


def index_source(
    source: dict[str, Any],
    existing_by_url: dict[str, dict[str, Any]],
    fetcher: Fetcher,
    *,
    max_recipes: int,
    max_sitemap_urls: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    started = utc_now()
    health: dict[str, Any] = {
        "sourceId": source["id"],
        "sourceName": source["name"],
        "status": "error",
        "lastCheckedAt": started,
        "lastSuccessAt": "",
        "lastError": "",
        "discovered": 0,
        "extracted": 0,
        "partial": 0,
        "metadataOnly": 0,
        "blocked": 0,
    }
    discovered: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    feed_urls = list(source.get("feedUrls") or [])
    if source.get("feedUrl"):
        feed_urls.append(source["feedUrl"])
    # If only a site URL was supplied, discover its advertised feed.
    if not feed_urls and source.get("siteUrl"):
        try:
            body, final_url, _ = fetcher.fetch(
                source["siteUrl"], accept="text/html,application/xhtml+xml",
                delay=float(source.get("requestDelaySeconds", 1)),
            )
            feed_urls = discover_feed_urls(body.decode("utf-8", "replace"), final_url)
        except Exception as error:  # source health records the failure
            errors.append(f"Feed discovery: {error}")
    for feed_url in feed_urls:
        try:
            body, _, not_modified = fetcher.fetch(
                feed_url,
                accept="application/atom+xml,application/rss+xml,application/xml,text/xml",
                delay=float(source.get("requestDelaySeconds", 1)),
            )
            if not_modified:
                continue
            for recipe in parse_feed(body, source):
                discovered[recipe["url"]] = recipe
        except Exception as error:
            errors.append(f"Feed {feed_url}: {error}")
    # Sitemaps advertised in robots.txt, plus any explicitly configured.
    sitemap_urls = list(source.get("sitemapUrls") or [])
    if source.get("siteUrl"):
        robots_url = urllib.parse.urljoin(source["siteUrl"].rstrip("/") + "/", "robots.txt")
        try:
            body, final_url, not_modified = fetcher.fetch(
                robots_url, accept="text/plain", retries=0,
                delay=float(source.get("requestDelaySeconds", 1)),
            )
            if not not_modified:
                for url in parse_robots_sitemaps(body.decode("utf-8", "replace"), final_url):
                    if url not in sitemap_urls:
                        sitemap_urls.append(url)
        except Exception:
            pass  # Robots is a discovery aid, not a reason to fail the source.
    sitemap_queue = list(sitemap_urls)
    seen_sitemaps: set[str] = set()
    sitemap_pages: list[str] = []
    while sitemap_queue and len(sitemap_pages) < max_sitemap_urls and len(seen_sitemaps) < 20:
        sitemap_url = sitemap_queue.pop(0)
        if sitemap_url in seen_sitemaps:
            continue
        seen_sitemaps.add(sitemap_url)
        try:
            body, _, not_modified = fetcher.fetch(
                sitemap_url, accept="application/xml,text/xml", retries=1,
                delay=float(source.get("requestDelaySeconds", 1)),
            )
            if not_modified:
                continue
            pages, nested = parse_sitemap(body)
            sitemap_pages.extend(pages)
            sitemap_queue.extend(url for url in nested if url not in seen_sitemaps)
        except Exception as error:
            errors.append(f"Sitemap {sitemap_url}: {error}")
    # Prefer feed items (they carry metadata), then fill from sitemap URLs
    # that look like recipe/post pages rather than category archives.
    for url in sitemap_pages:
        if len(discovered) >= max_recipes:
            break
        path = urllib.parse.urlsplit(url).path.lower()
        if any(part in path for part in ("/tag/", "/category/", "/author/", "/page/")):
            continue
        if url not in discovered:
            discovered[url] = {
                "id": recipe_id(url),
                "title": slugify(urllib.parse.urlsplit(url).path.strip("/").split("/")[-1]).replace("-", " ").title(),
                "description": "",
                "url": url,
                "image": "",
                "sourceId": source["id"],
                "sourceName": source["name"],
                "publishedAt": "",
                "categories": [],
                "ingredients": [],
                "method": [],
                "extractionStatus": "metadata",
                "extractionMethod": "sitemap",
            }
    selected = list(discovered.values())[:max_recipes]
    health["discovered"] = len(selected)
    output: list[dict[str, Any]] = []
    for metadata in selected:
        previous = existing_by_url.get(metadata["url"])
        recipe = dict(metadata)
        recipe["lastCheckedAt"] = started
        # Re-extract metadata/partial records and stale extracted records;
        # fresh extracted records are kept without another page request.
        should_fetch = True
        if previous and previous.get("extractionStatus") == "extracted":
            checked = parse_date(previous.get("lastCheckedAt", ""))
            if checked:
                age_days = (datetime.now(timezone.utc) - datetime.fromisoformat(checked.replace("Z", "+00:00"))).days
                should_fetch = age_days >= 30
        if should_fetch:
            try:
                body, final_url, not_modified = fetcher.fetch(
                    metadata["url"], accept="text/html,application/xhtml+xml",
                    delay=float(source.get("requestDelaySeconds", 1)),
                )
                if not_modified and previous:
                    recipe = dict(previous)
                else:
                    fallback = dict(metadata)
                    fallback["url"] = canonicalise_url(final_url)
                    fallback["id"] = recipe_id(fallback["url"])
                    recipe = extract_recipe_from_html(body.decode("utf-8", "replace"), fallback)
                recipe["lastCheckedAt"] = started
                recipe.pop("lastError", None)
            except Exception as error:
                status = getattr(error, "status", None)
                if status in {401, 403, 429}:
                    health["blocked"] += 1
                recipe["lastError"] = str(error)
                errors.append(f"{metadata['url']}: {error}")
        elif previous:
            recipe = {**previous, **{key: value for key, value in metadata.items() if value}}
            recipe["ingredients"] = previous.get("ingredients", [])
            recipe["method"] = previous.get("method", [])
            recipe["extractionStatus"] = previous.get("extractionStatus", "metadata")
            recipe["extractionMethod"] = previous.get("extractionMethod", "")
            recipe["lastCheckedAt"] = started
        recipe.setdefault("dietary", classify_dietary(recipe.get("ingredients", [])))
        output.append(recipe)
    health["extracted"] = sum(item.get("extractionStatus") == "extracted" for item in output)
    health["partial"] = sum(item.get("extractionStatus") == "partial" for item in output)
    health["metadataOnly"] = sum(item.get("extractionStatus") == "metadata" for item in output)
    if output and (health["extracted"] or health["partial"]):
        health["status"] = "ok" if not errors else "degraded"
        health["lastSuccessAt"] = started
    elif output:
        health["status"] = "degraded"
        health["lastSuccessAt"] = started
    elif discovered:
        health["status"] = "degraded"
    if errors:
        health["lastError"] = "; ".join(errors[:5])[:1000]
    return output, health


def run_index(args: argparse.Namespace) -> int:
    sources_payload = load_json(args.sources, {"sources": []})
    sources = [source for source in sources_payload.get("sources", []) if source.get("enabled", True)]
    existing_payload = load_json(args.recipes, {"recipes": [], "sourceHealth": []})
    existing = existing_payload.get("recipes", [])
    existing_by_url = {}
    for recipe in existing:
        try:
            existing_by_url[canonicalise_url(recipe.get("url", ""))] = recipe
        except ValueError:
            continue
    state = load_json(args.state, {})
    fetcher = Fetcher(state, timeout=args.timeout, max_bytes=args.max_bytes)
    incoming: list[dict[str, Any]] = []
    health_records: list[dict[str, Any]] = []
    for source in sources:
        print(f"Indexing {source['name']}…", flush=True)
        recipes, health = index_source(
            source, existing_by_url, fetcher,
            max_recipes=args.max_recipes_per_source,
            max_sitemap_urls=args.max_sitemap_urls,
        )
        print(
            f"  discovered={health['discovered']} extracted={health['extracted']} "
            f"partial={health['partial']} metadata={health['metadataOnly']} status={health['status']}",
            flush=True,
        )
        incoming.extend(recipes)
        health_records.append(health)
    merged = merge_recipes(existing, incoming)
    payload = {
        "schemaVersion": 1,
        "generatedAt": existing_payload.get("generatedAt", ""),
        "recipes": merged,
        "sourceHealth": health_records,
    }
    comparable_old = {**existing_payload, "generatedAt": ""}
    comparable_new = {**payload, "generatedAt": ""}
    if comparable_old != comparable_new:
        payload["generatedAt"] = utc_now()
    changed_recipes = write_json_if_changed(args.recipes, payload)
    changed_state = write_json_if_changed(args.state, state)
    print(f"Recipes: {len(merged)}; data changed: {changed_recipes}; fetch state changed: {changed_state}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=Path("data/sources.json"))
    parser.add_argument("--recipes", type=Path, default=Path("data/recipes.json"))
    parser.add_argument("--state", type=Path, default=Path("data/fetch-state.json"))
    parser.add_argument("--max-recipes-per-source", type=int,
                        default=int(os.environ.get("MAX_RECIPES_PER_SOURCE", "80")))
    parser.add_argument("--max-sitemap-urls", type=int,
                        default=int(os.environ.get("MAX_SITEMAP_URLS", "300")))
    parser.add_argument("--timeout", type=float, default=20)
    parser.add_argument("--max-bytes", type=int, default=3_000_000)
    return parser


if __name__ == "__main__":
    sys.exit(run_index(build_parser().parse_args()))
