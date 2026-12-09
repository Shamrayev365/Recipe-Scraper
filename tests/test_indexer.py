import gzip
import json
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from add_source_from_issue import add_source, parse_issue_body  # noqa: E402
from import_recipe_from_issue import import_recipes, parse_issue_body as parse_import_issue_body  # noqa: E402
from send_to_bring_from_issue import (  # noqa: E402
    BringClient,
    BringError,
    items_from_payload as bring_items_from_payload,
    send as send_to_bring,
)
from publish_bring_list_from_issue import (  # noqa: E402
    parse_issue_body as parse_bring_issue_body,
    publish as publish_bring_list,
    render_html as render_bring_html,
    validate_payload as validate_bring_payload,
)
from indexer import (  # noqa: E402
    Fetcher,
    apply_imported_health,
    FetchError,
    build_shards,
    canonicalise_url,
    classify_dietary,
    convert_ingredient,
    convert_method_temperature,
    dom_card_diagnostics,
    extract_recipe_from_html,
    index_source,
    load_existing_recipes,
    load_imported_recipes,
    merge_recipes,
    parse_feed,
    parse_retry_after,
    parse_sitemap,
    prune_non_matching,
    sanitise_imported_recipe,
    sitemap_url_matches,
    url_matches_source,
    parse_wordpress_rest_post,
    parse_wordpress_rest_post_with_reason,
    validate_import_payload,
    validate_https_url,
    wordpress_rest_slug,
    wordpress_rest_url,
    write_sharded_data,
)
from datetime import datetime, timezone  # noqa: E402

SOURCE = {
    "id": "example",
    "name": "Example Kitchen",
    "siteUrl": "https://example.com",
    "feedUrls": ["https://example.com/feed"],
}
FALLBACK = {
    "id": "abc",
    "title": "Fallback title",
    "description": "Fallback description",
    "url": "https://example.com/recipes/soup",
    "image": "",
    "sourceId": "example",
    "sourceName": "Example Kitchen",
    "categories": [],
    "ingredients": [],
    "method": [],
    "extractionStatus": "metadata",
}


class FeedTests(unittest.TestCase):
    def test_rss_feed(self):
        feed = """<?xml version="1.0"?>
        <rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>
          <item><title>Chickpea soup</title>
          <link>https://example.com/recipes/soup/?utm_source=feed</link>
          <description>A warming soup.</description>
          <pubDate>Tue, 08 Dec 2026 10:00:00 GMT</pubDate>
          <category>Soup</category>
          <media:content url="https://example.com/soup.jpg" medium="image"/>
          </item></channel></rss>"""
        recipes = parse_feed(feed, SOURCE)
        self.assertEqual(len(recipes), 1)
        self.assertEqual(recipes[0]["url"], "https://example.com/recipes/soup")
        self.assertEqual(recipes[0]["image"], "https://example.com/soup.jpg")
        self.assertEqual(recipes[0]["categories"], ["Soup"])

    def test_atom_feed(self):
        feed = """<?xml version="1.0"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry><title>Bean chilli</title>
          <link rel="self" href="https://example.com/feed"/>
          <link rel="alternate" href="https://example.com/recipes/chilli"/>
          <summary>Beans and spices.</summary>
          <published>2026-12-08T10:00:00Z</published>
          <category term="Dinner"/></entry></feed>"""
        recipes = parse_feed(feed, SOURCE)
        self.assertEqual(recipes[0]["url"], "https://example.com/recipes/chilli")
        self.assertEqual(recipes[0]["publishedAt"], "2026-12-08T10:00:00Z")

    def test_sitemap_and_index(self):
        pages, nested = parse_sitemap(
            "<urlset><url><loc>https://example.com/recipes/soup/</loc></url></urlset>")
        self.assertEqual(pages, ["https://example.com/recipes/soup"])
        self.assertEqual(nested, [])
        pages, nested = parse_sitemap(
            "<sitemapindex><sitemap><loc>https://example.com/post-sitemap.xml</loc></sitemap></sitemapindex>")
        self.assertEqual(pages, [])
        self.assertEqual(nested, ["https://example.com/post-sitemap.xml"])


class ExtractionTests(unittest.TestCase):
    def test_jsonld_graph_and_sections(self):
        page = """<script type="application/ld+json">
        {"@context":"https://schema.org","@graph":[
          {"@type":"WebPage","name":"Soup page"},
          {"@type":"Recipe","name":"Chickpea soup","image":{"url":"/soup.jpg"},
           "recipeYield":"Serves 4","prepTime":"PT15M","cookTime":"PT1H30M",
           "recipeIngredient":["400 g chickpeas","1 onion"],
           "recipeInstructions":[{"@type":"HowToSection","name":"Cook",
             "itemListElement":[{"@type":"HowToStep","text":"Simmer gently."}]}],
           "suitableForDiet":"https://schema.org/VeganDiet"}
        ]}</script>"""
        recipe = extract_recipe_from_html(page, FALLBACK)
        self.assertEqual(recipe["extractionStatus"], "extracted")
        self.assertEqual(recipe["image"], "https://example.com/soup.jpg")
        self.assertEqual(recipe["cookMinutes"], 90)
        self.assertEqual(recipe["method"], ["Cook: Simmer gently."])
        self.assertTrue(recipe["dietary"]["vegan"])

    def test_jsonld_main_entity_array_type(self):
        page = """<script type="application/ld+json">
        {"@type":"WebPage","mainEntity":{"@type":["Thing","Recipe"],
        "name":"Toast","recipeIngredient":["1 slice bread"],
        "recipeInstructions":"Toast it."}}</script>"""
        recipe = extract_recipe_from_html(page, FALLBACK)
        self.assertEqual(recipe["title"], "Toast")
        self.assertEqual(recipe["method"], ["Toast it."])

    def test_microdata_fallback(self):
        page = """<div itemscope itemtype="https://schema.org/Recipe">
          <h1 itemprop="name">Bean stew</h1>
          <span itemprop="recipeYield">Serves 2</span>
          <li itemprop="recipeIngredient">400 g beans</li>
          <li itemprop="recipeIngredient">1 onion</li>
          <p itemprop="recipeInstructions">Cook until tender.</p></div>"""
        recipe = extract_recipe_from_html(page, FALLBACK)
        self.assertEqual(recipe["extractionMethod"], "microdata-or-plugin")
        self.assertEqual(recipe["ingredients"], ["400 g beans", "1 onion"])

    def test_plugin_fallback(self):
        page = """<div class="wprm-recipe">
          <h2 class="wprm-recipe-name">Lentil curry</h2>
          <ul><li class="wprm-recipe-ingredient">200 g lentils</li>
          <li class="wprm-recipe-ingredient">1 tsp turmeric</li></ul>
          <ol><li class="wprm-recipe-instruction">Simmer for 25 minutes.</li></ol></div>"""
        recipe = extract_recipe_from_html(page, FALLBACK)
        self.assertEqual(recipe["title"], "Lentil curry")
        self.assertEqual(len(recipe["ingredients"]), 2)
        self.assertEqual(recipe["method"], ["Simmer for 25 minutes."])

    def test_dom_recipe_card_fallback_lazy_cat_style(self):
        # Invented fixture modelling the visible card structure only:
        # yield/prep/cooking context, exact headings, list items, sections.
        page = """<meta property="og:title" content="Invented bean bake">
        <meta property="og:image" content="/bean-bake.jpg">
        <article><p>Intro prose with a list that is not the recipe.</p>
        <ul><li>Shopping reminder</li></ul>
        <div class="card">
          <div><span>serves</span> <strong>4</strong></div>
          <div>PREP 15 min</div><div>COOKING 35 min</div>
          <h3>INGREDIENTS</h3>
          <h4>SAUCE</h4>
          <ul><li>200 g invented beans</li><li>1 invented onion</li></ul>
          <h4>TOPPING</h4>
          <ul><li>50 g invented crumbs</li></ul>
          <h3>METHOD</h3>
          <h4>BAKE</h4>
          <ol><li>Mix everything in a dish.</li><li>Bake until bubbling.</li></ol>
          <h3>NOTES</h3><p>Invented note.</p>
        </div></article>"""
        recipe = extract_recipe_from_html(page, FALLBACK)
        self.assertEqual(recipe["extractionMethod"], "dom-recipe-card")
        self.assertEqual(recipe["extractionStatus"], "extracted")
        self.assertEqual(recipe["yield"], "4")
        self.assertEqual(recipe["prepMinutes"], 15)
        self.assertEqual(recipe["cookMinutes"], 35)
        self.assertEqual(recipe["ingredients"], [
            "Sauce: 200 g invented beans",
            "Sauce: 1 invented onion",
            "Topping: 50 g invented crumbs",
        ])
        self.assertEqual(recipe["method"], [
            "Bake: Mix everything in a dish.",
            "Bake: Bake until bubbling.",
        ])

    def test_dom_recipe_card_live_lazy_cat_structure(self):
        # Invented fixture matching the live card nesting: duplicated
        # mobile/desktop yield/times headers with SVG icons and pin/print
        # blocks, div (not heading) INGREDIENTS/METHOD headers, section
        # labels as bare text / paragraphs, NOTES header div.
        def header(prep_label, malformed_svg=False):
            # Real content.rendered has a malformed print-icon close,
            # ``/>/svg>`` (missing ``<``), in the mobile header.  The
            # parser must recover when the enclosing link closes instead
            # of ignoring every block after it, card included.
            svg_close = "/svg>" if malformed_svg else "</svg>"
            return f"""<div class="recipe-header">
              <div class="yield"><div class="cooking-icon">
                <svg><path d="M1 2"/></svg></div>
                <div><div class="heading-line">makes</div>
                <div class="value">2 lb cake</div></div></div>
              <div class="times"><div class="cooking-icon">
                <svg><path d="M1 2"/></svg></div>
                <div class="heading-group">
                  <div class="prep-time"><div class="heading-line">{prep_label}</div>
                  <div class="value">20 min</div></div>
                  <div class="cooking-time"><div class="heading-line">COOKING</div>
                  <div class="value">60 min</div></div>
                </div></div>
              <div class="pinterest-pin strong"><a href="#">
                <svg><path d="M1"/></svg><div>PIN</div></a></div>
              <div class="print strong"><a href="?print-version=true">
                <svg><path d="M1"/>{svg_close}<div> PRINT</div></a></div>
            </div>"""
        page = f"""<article><p>Intro prose.</p>
        <h4>MORE ABOUT THE INGREDIENTS</h4><p>Notes on invented ingredients.</p>
        <p><div id="recipe-start" class="recipe-inner">
        {header("PREP", malformed_svg=True)}{header("PREPARATION")}
        <div class="spacer-bar"></div>
        <div class="mobile-pinterest"><div class="pinterest-pin">
          <a href="#"><svg><path d="M1"/></svg><div>PIN THIS RECIPE</div></a>
        </div></div>
        <div class="recipe-ingredients">
          <div class="ingredients-header ingredients-or-method">INGREDIENTS</div>
        </div>
        <div class="ingredients-section"><br/>DRY INGREDIENTS</p>
        <ul><li>200 g invented flour</li><li>1 tsp invented spice</li></ul>
        <p>WET INGREDIENTS</p>
        <ul><li>300 ml invented plant milk</li></ul>
        <p>TOPPINGS (optional)</p>
        <ul><li>invented seeds</li></ul>
        </div><div class="method-section">
        <div class="method-header ingredients-or-method">METHOD</div>
        <ol><li>Mix the invented dry ingredients.</li>
        <li>Bake the invented cake.</li></ol>
        <p>TOPPING</p>
        <ol><li>Scatter invented seeds.</li></ol>
        <p></div><div class="recipe-notes-header">NOTES</div>
        <div class="recipe-notes">Invented note.</div>
        <div>SHARE</div><div>NUTRITIONAL INFO</div>
        </div></article>"""
        recipe = extract_recipe_from_html(page, FALLBACK)
        self.assertEqual(recipe["extractionMethod"], "dom-recipe-card")
        self.assertEqual(recipe["extractionStatus"], "extracted")
        self.assertEqual(recipe["yield"], "2 lb cake")
        self.assertEqual(recipe["prepMinutes"], 20)
        self.assertEqual(recipe["cookMinutes"], 60)
        self.assertEqual(recipe["ingredients"], [
            "Dry Ingredients: 200 g invented flour",
            "Dry Ingredients: 1 tsp invented spice",
            "Wet Ingredients: 300 ml invented plant milk",
            "Toppings: invented seeds",
        ])
        self.assertEqual(recipe["method"], [
            "Mix the invented dry ingredients.",
            "Bake the invented cake.",
            "Topping: Scatter invented seeds.",
        ])

    def test_dom_recipe_card_rejects_roundup_without_card_context(self):
        page = """<h2>Ingredients</h2><ul><li>Links to other posts</li>
        <li>More links</li></ul><h2>Method</h2>
        <ol><li>Choose a recipe from the roundup.</li></ol>"""
        recipe = extract_recipe_from_html(page, FALLBACK)
        self.assertEqual(recipe["extractionStatus"], "metadata")
        self.assertEqual(recipe["ingredients"], [])

    def test_dom_recipe_card_by_class_despite_decorated_headings(self):
        # Invented fixture: heading text is decorated and yield/time labels
        # are absent, but the paired card section classes are present.
        page = """<article><p>Intro prose.</p>
        <div class="recipe-ingredients">
          <div class="ingredients-header ingredients-or-method">INGREDIENTS PRINT</div>
        </div>
        <div class="ingredients-section">
          <p>DRY INGREDIENTS</p>
          <ul><li>200 g invented flour</li><li>1 tsp invented spice</li></ul>
        </div>
        <div class="method-section">
          <div class="method-header ingredients-or-method">METHOD SHARE</div>
          <ol><li>Mix invented ingredients.</li><li>Bake invented cake.</li></ol>
        </div></article>"""
        recipe = extract_recipe_from_html(page, FALLBACK)
        self.assertEqual(recipe["extractionMethod"], "dom-recipe-card")
        self.assertEqual(recipe["ingredients"], [
            "Dry Ingredients: 200 g invented flour",
            "Dry Ingredients: 1 tsp invented spice",
        ])
        self.assertEqual(len(recipe["method"]), 2)
        diagnostics = dom_card_diagnostics(page)
        self.assertEqual(diagnostics["ingredientsHeading"], 0)
        self.assertEqual(diagnostics["ingredientSectionItems"], 2)
        self.assertEqual(diagnostics["methodSectionItems"], 2)
        self.assertEqual(diagnostics["classCard"], 1)

    def test_dom_card_diagnostics_for_consent_like_page(self):
        diagnostics = dom_card_diagnostics(
            "<html><head><title>Invented</title></head>"
            "<body><p>Please enable cookies.</p></body></html>")
        self.assertEqual(diagnostics["pages"], 1)
        self.assertEqual(diagnostics["ingredientsHeading"], 0)
        self.assertEqual(diagnostics["methodHeading"], 0)
        self.assertEqual(diagnostics["listItems"], 0)

    def test_metadata_fallback(self):
        page = """<meta property="og:title" content="Mystery dish">
        <meta property="og:description" content="No structured recipe.">
        <meta property="og:image" content="/dish.jpg">"""
        recipe = extract_recipe_from_html(page, FALLBACK)
        self.assertEqual(recipe["extractionStatus"], "metadata")
        self.assertEqual(recipe["title"], "Mystery dish")


class ConversionTests(unittest.TestCase):
    def test_weight_and_volume_conversion(self):
        self.assertEqual(convert_ingredient("8 oz cheese"), "227 g cheese")
        self.assertEqual(convert_ingredient("1 lb potatoes"), "454 g potatoes")
        self.assertEqual(convert_ingredient("2 tbsp olive oil"), "30 ml olive oil")
        self.assertEqual(convert_ingredient("1/2 tsp salt"), "2.5 ml salt")
        self.assertEqual(convert_ingredient("1 cup milk"), "240 ml milk")

    def test_cup_density(self):
        self.assertEqual(convert_ingredient("2 cups plain flour"), "240 g plain flour")
        self.assertEqual(convert_ingredient("1 cup granulated sugar"), "200 g granulated sugar")
        self.assertEqual(convert_ingredient("½ cup butter"), "114 g butter")

    def test_scaling_ranges_and_counts(self):
        self.assertEqual(convert_ingredient("1-2 tbsp oil", 2), "30–60 ml oil")
        self.assertEqual(convert_ingredient("1 1/2 cups rice", 2), "555 g rice")
        self.assertEqual(convert_ingredient("2 onions", 3), "6 onions")
        self.assertEqual(convert_ingredient("400 g chickpeas", 0.5), "200 g chickpeas")

    def test_temperature(self):
        self.assertEqual(convert_method_temperature("Bake at 350°F."), "Bake at 177°C.")


class ClassificationAndMergeTests(unittest.TestCase):
    def test_dietary_classification(self):
        vegan = classify_dietary(["200 g lentils", "1 onion", "1 tbsp olive oil"])
        self.assertTrue(vegan["vegetarian"])
        self.assertTrue(vegan["vegan"])
        self.assertTrue(vegan["eggFree"])
        self.assertTrue(vegan["glutenFree"])
        not_vegan = classify_dietary(["2 eggs", "100 g cheese", "200 g pasta"])
        self.assertFalse(not_vegan["vegan"])
        self.assertFalse(not_vegan["eggFree"])
        self.assertFalse(not_vegan["glutenFree"])
        self.assertIsNone(classify_dietary([])["vegetarian"])

    def test_merge_preserves_extracted_recipe(self):
        existing = [{**FALLBACK, "ingredients": ["400 g beans"], "method": ["Cook."],
                     "extractionStatus": "extracted", "extractionMethod": "json-ld"}]
        incoming = [{**FALLBACK, "title": "Updated title", "ingredients": [], "method": [],
                     "extractionStatus": "metadata", "lastError": "HTTP 403"}]
        merged = merge_recipes(existing, incoming)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["title"], "Updated title")
        self.assertEqual(merged[0]["ingredients"], ["400 g beans"])
        self.assertEqual(merged[0]["extractionStatus"], "extracted")

    def test_url_validation_and_canonicalisation(self):
        self.assertEqual(
            canonicalise_url("https://EXAMPLE.com/recipe/?utm_source=x&b=2&a=1#top"),
            "https://example.com/recipe?a=1&b=2")
        for bad in ("http://example.com", "javascript:alert(1)", "https://localhost/x",
                    "https://user:pass@example.com/x"):
            with self.assertRaises(ValueError):
                validate_https_url(bad)


class AddSourceTests(unittest.TestCase):
    def test_issue_json_and_duplicate(self):
        body = """Please add.
        ```json
        {"name":"Example Kitchen","siteUrl":"https://example.com","feedUrl":"https://example.com/feed"}
        ```"""
        fields = parse_issue_body(body)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sources.json"
            path.write_text(json.dumps({"schemaVersion": 1, "sources": []}), encoding="utf-8")
            added, source = add_source(path, fields)
            self.assertTrue(added)
            self.assertEqual(source["id"], "example-kitchen")
            # New sources get the full cascade by default.
            self.assertTrue(source["wordpressRest"])
            self.assertTrue(source["prioritiseMetadataRetries"])
            added_again, _ = add_source(path, fields)
            self.assertFalse(added_again)

    def test_issue_form_fields(self):
        body = """### Source name

        Example Kitchen

        ### Website URL

        https://example.com

        ### RSS/Atom feed URL

        https://example.com/feed
        """
        fields = parse_issue_body(body)
        self.assertEqual(fields["name"], "Example Kitchen")
        self.assertEqual(fields["feedUrl"], "https://example.com/feed")


BBC_SOURCE = {
    "id": "bbc-good-food", "name": "BBC Good Food",
    "siteUrl": "https://www.bbcgoodfood.com",
    "feedUrls": ["https://www.bbcgoodfood.com/feed/atom"],
    "processBudget": 2, "sitemapUrlLimit": 20000, "sitemapFileLimit": 200,
    "requestDelaySeconds": 0,
    "sitemapUrls": ["https://www.bbcgoodfood.com/sitemap.xml"],
    "sitemapIncludePatterns": [r"^/sitemaps/\d{4}-Q[1-4]-recipe\.xml$"],
    "sitemapExcludePatterns": [r"google-news"],
    "includePathPatterns": [r"^/recipes/(?!collection(?:/|$))[^/]+$"],
    "excludePathPatterns": [
        r"^/(?:advertisement-features|competitions|articles|collections)(?:/|$)",
        r"^/recipes/collection(?:/|$)",
    ],
}


class FakeFetcher:
    def __init__(self, pages):
        self.pages = pages
        self.requested = []
        self.calls = []

    def fetch(self, url, *, accept, retries=2, delay=1.0, conditional=True):
        self.requested.append(url)
        self.calls.append((url, conditional))
        result = self.pages.get(url)
        if callable(result):
            result = result(conditional)
        if result is None:
            raise FetchError("HTTP 404", 404)
        if isinstance(result, Exception):
            raise result
        if isinstance(result, tuple):
            body, not_modified = result
            if isinstance(body, str):
                body = body.encode()
            return body, url, not_modified
        if isinstance(result, str):
            result = result.encode()
        return result, url, False


def recipe_page(title):
    return f"""<script type="application/ld+json">
    {{"@type":"Recipe","name":"{title}","recipeIngredient":["1 onion"],
    "recipeInstructions":"Cook it."}}</script>"""


class PhaseOneTests(unittest.TestCase):
    def test_bbc_url_filtering_and_pruning(self):
        self.assertTrue(url_matches_source(
            "https://www.bbcgoodfood.com/recipes/soup", BBC_SOURCE))
        for path in ("advertisement-features/wild-nutrition-magnesium",
                     "competitions/hexclad-giveaway", "recipes/collection/vegan",
                     "articles/guide", "recipes"):
            self.assertFalse(url_matches_source(
                f"https://www.bbcgoodfood.com/{path}", BBC_SOURCE), path)
        existing = [
            {"sourceId": "bbc-good-food", "url": "https://www.bbcgoodfood.com/competitions/x",
             "extractionStatus": "metadata"},
            {"sourceId": "bbc-good-food", "url": "https://www.bbcgoodfood.com/recipes/soup",
             "extractionStatus": "extracted"},
        ]
        existing += [
            {"sourceId": "removed-source", "url": "https://example.com/a",
             "extractionStatus": "metadata"},
            {"sourceId": "removed-source", "url": "https://example.com/b",
             "extractionStatus": "extracted"},
        ]
        kept, pruned = prune_non_matching(existing, {"bbc-good-food": BBC_SOURCE})
        self.assertEqual(pruned, 2)
        self.assertEqual([item["url"] for item in kept],
                         ["https://www.bbcgoodfood.com/recipes/soup",
                          "https://example.com/b"])

    def test_other_source_patterns(self):
        allrecipes = {"includePathPatterns": [r"^/recipe/\d+/[^/]+$", r"^/[^/]+-\d{5,}$"],
                      "excludePathPatterns": [r"^/recipes(?:/|$)"]}
        self.assertTrue(url_matches_source("https://www.allrecipes.com/recipe/123/soup", allrecipes))
        self.assertTrue(url_matches_source("https://www.allrecipes.com/vintage-candy-12292660", allrecipes))
        self.assertFalse(url_matches_source("https://www.allrecipes.com/recipes/123/dinner", allrecipes))
        serious = {"includePathPatterns": [r"^/[^/]+-recipe(?:-\d+)?$", r"^/recipes/[^/]+$"],
                   "excludePathPatterns": [r"^/(?:about|articles|collections|equipment|features|guides|how-to|news|recipes/collection|roundups|techniques)(?:/|$)"]}
        self.assertTrue(url_matches_source("https://www.seriouseats.com/soup-recipe-123", serious))
        # Older Serious Eats recipes have no numeric id.
        self.assertTrue(url_matches_source(
            "https://www.seriouseats.com/perfect-soft-boiled-eggs-recipe", serious))
        self.assertFalse(url_matches_source("https://www.seriouseats.com/roundups/best-soups", serious))
        self.assertFalse(url_matches_source("https://www.seriouseats.com/best-soup-recipes-123", serious))
        self.assertFalse(url_matches_source("https://www.seriouseats.com/articles/knife-guide", serious))
        blog = {"includePathPatterns": [r"^/[^/]+$"],
                "excludePathPatterns": [r"^/(?:about|category|tag)(?:/|$)", r"^/about$"]}
        self.assertTrue(url_matches_source("https://example.com/lentil-soup", blog))
        self.assertFalse(url_matches_source("https://example.com/about", blog))

    def test_cursor_prioritises_unseen_and_does_not_repeat_first_batch(self):
        feed = """<feed xmlns="http://www.w3.org/2005/Atom">
        <entry><title>One</title><link href="https://www.bbcgoodfood.com/recipes/one"/></entry>
        <entry><title>Two</title><link href="https://www.bbcgoodfood.com/recipes/two"/></entry>
        <entry><title>Three</title><link href="https://www.bbcgoodfood.com/recipes/three"/></entry>
        <entry><title>Ad</title><link href="https://www.bbcgoodfood.com/advertisement-features/x"/></entry>
        </feed>"""
        pages = {
            "https://www.bbcgoodfood.com/feed/atom": feed,
            "https://www.bbcgoodfood.com/sitemap.xml": "<sitemapindex></sitemapindex>",
            "https://www.bbcgoodfood.com/recipes/one": recipe_page("One"),
            "https://www.bbcgoodfood.com/recipes/two": recipe_page("Two"),
            "https://www.bbcgoodfood.com/recipes/three": recipe_page("Three"),
        }
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        output, health, state = index_source(
            BBC_SOURCE, {}, FakeFetcher(pages), source_state=None, now=now)
        self.assertEqual([item["title"] for item in output], ["One", "Two"])
        self.assertEqual(health["filteredOut"], 1)
        self.assertEqual(health["processedThisRun"], 2)
        self.assertEqual(health["queuedRemaining"], 1)
        self.assertEqual(state["pendingUrls"], ["https://www.bbcgoodfood.com/recipes/three"])

        existing = {item["url"]: item for item in output}
        output2, health2, state2 = index_source(
            BBC_SOURCE, existing, FakeFetcher(pages), source_state=state, now=now)
        self.assertEqual([item["title"] for item in output2], ["Three"])
        self.assertEqual(health2["unseenProcessed"], 1)
        self.assertEqual(state2["pendingUrls"], [])

    def test_blocked_retry_state_backoff(self):
        source = {**BBC_SOURCE, "processBudget": 25}
        feed = """<feed xmlns="http://www.w3.org/2005/Atom">
        <entry><title>Blocked</title><link href="https://www.bbcgoodfood.com/recipes/blocked"/></entry>
        </feed>"""
        pages = {
            "https://www.bbcgoodfood.com/feed/atom": feed,
            "https://www.bbcgoodfood.com/sitemap.xml": "<sitemapindex></sitemapindex>",
            "https://www.bbcgoodfood.com/recipes/blocked": FetchError("HTTP 403", 403),
        }
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        output, health, state = index_source(source, {}, FakeFetcher(pages), now=now)
        self.assertEqual(output[0]["extractionStatus"], "metadata")
        self.assertEqual(health["blocked"], 1)
        record = state["urls"]["https://www.bbcgoodfood.com/recipes/blocked"]
        self.assertEqual(record["status"], "blocked")
        self.assertEqual(record["attempts"], 1)
        self.assertEqual(record["nextRetryAt"], "2026-12-15T00:00:00Z")
        self.assertEqual(state["pendingUrls"], [])

    def test_metadata_retry_fetches_unconditionally(self):
        # Regression: prioritised metadata retries after an extractor fix
        # must not send validators.  A 304 reuses the previous metadata
        # record, so the new extractor would never see the page body
        # (Lazy Cat Kitchen stayed metadata-only this way).
        source = {**BBC_SOURCE, "processBudget": 25,
                  "prioritiseMetadataRetries": True}
        url = "https://www.bbcgoodfood.com/recipes/card-soup"
        card = """<div>serves 2</div><div>PREP 5 min</div>
        <div>COOKING 10 min</div><h3>INGREDIENTS</h3>
        <ul><li>400 g invented beans</li><li>1 invented onion</li></ul>
        <h3>METHOD</h3><ol><li>Simmer the invented soup.</li></ol>"""
        for status in ("metadata", "partial"):
            with self.subTest(status=status):
                pages = {
                    "https://www.bbcgoodfood.com/feed/atom":
                        "<feed xmlns='http://www.w3.org/2005/Atom'></feed>",
                    "https://www.bbcgoodfood.com/sitemap.xml":
                        "<sitemapindex></sitemapindex>",
                    url: lambda conditional: (b"", True) if conditional else card,
                }
                existing = {url: {
                    "id": "x", "sourceId": "bbc-good-food", "url": url,
                    "title": "Card soup", "extractionStatus": status,
                    "ingredients": [], "method": [],
                    # Metadata is forced due by prioritiseMetadataRetries;
                    # partial must be past its normal 7-day retry delay.
                    "lastCheckedAt": ("2026-12-08T00:00:00Z" if status == "metadata"
                                      else "2026-11-01T00:00:00Z"),
                }}
                fetcher = FakeFetcher(pages)
                output, health, _state = index_source(
                    source, existing, fetcher,
                    now=datetime(2026, 12, 9, tzinfo=timezone.utc))
                self.assertIn((url, False), fetcher.calls)
                self.assertEqual(output[0]["extractionStatus"], "extracted")
                self.assertEqual(output[0]["extractionMethod"], "dom-recipe-card")
                self.assertEqual(health["extracted"], 1)
                self.assertEqual(health["metadataOnly"], 0)

    def test_extracted_stale_refresh_stays_conditional(self):
        source = {**BBC_SOURCE, "processBudget": 25}
        url = "https://www.bbcgoodfood.com/recipes/old-soup"
        pages = {
            "https://www.bbcgoodfood.com/feed/atom":
                "<feed xmlns='http://www.w3.org/2005/Atom'></feed>",
            "https://www.bbcgoodfood.com/sitemap.xml":
                "<sitemapindex></sitemapindex>",
            url: lambda conditional: (b"", True) if conditional
                else recipe_page("Old soup"),
        }
        existing = {url: {
            "id": "x", "sourceId": "bbc-good-food", "url": url,
            "title": "Old soup", "extractionStatus": "extracted",
            "ingredients": ["1 onion"], "method": ["Cook it."],
            "lastCheckedAt": "2026-11-01T00:00:00Z",
        }}
        fetcher = FakeFetcher(pages)
        output, _health, _state = index_source(
            source, existing, fetcher,
            now=datetime(2026, 12, 9, tzinfo=timezone.utc))
        self.assertIn((url, True), fetcher.calls)
        self.assertEqual(output[0]["extractionStatus"], "extracted")
        self.assertEqual(output[0]["ingredients"], ["1 onion"])

    def test_budgets_from_source_config(self):
        sources = json.loads(
            (Path(__file__).resolve().parents[1] / "data" / "sources.json").read_text())
        budgets = {item["id"]: item["processBudget"] for item in sources["sources"]}
        self.assertEqual(budgets["bbc-good-food"], 400)
        self.assertEqual(budgets["the-cozy-cook"], 150)
        self.assertEqual(budgets["connoisseurus-veg"], 150)
        self.assertEqual(budgets["allrecipes"], 25)
        self.assertEqual(budgets["serious-eats"], 25)

    def test_embedded_next_data_and_bbc_dom_fallbacks(self):
        embedded = """<script id="__NEXT_DATA__" type="application/json">
        {"props":{"pageProps":{"recipe":{"title":"Embedded soup",
        "ingredients":[{"quantity":"400","unit":"g","ingredient":"beans"}],
        "method":[{"text":"Simmer."}]}}}}</script>"""
        recipe = extract_recipe_from_html(embedded, FALLBACK)
        self.assertEqual(recipe["extractionMethod"], "embedded-json")
        self.assertEqual(recipe["ingredients"], ["400 g beans"])
        self.assertEqual(recipe["method"], ["Simmer."])

        dom = """<ul><li class="recipe-ingredients__list-item">1 onion</li></ul>
        <ol><li class="recipe-method__list-item">Fry gently.</li></ol>"""
        recipe = extract_recipe_from_html(dom, FALLBACK)
        self.assertEqual(recipe["ingredients"], ["1 onion"])
        self.assertEqual(recipe["method"], ["Fry gently."])

    def test_fetcher_unconditional_omits_validators(self):
        state = {"https://example.com/sitemap.xml": {"etag": '"abc"', "lastModified": "Wed, 01 Jan 2025 00:00:00 GMT"}}
        captured = {}

        class Response:
            headers = {}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def geturl(self):
                return "https://example.com/sitemap.xml"
            def read(self, _limit):
                return b"<sitemapindex></sitemapindex>"

        def fake_urlopen(request, timeout):
            captured.update({key.lower(): value for key, value in request.header_items()})
            return Response()

        with mock.patch("indexer.urllib.request.urlopen", fake_urlopen):
            body, _url, not_modified = Fetcher(state).fetch(
                "https://example.com/sitemap.xml", accept="application/xml",
                delay=0, conditional=False)
        self.assertFalse(not_modified)
        self.assertIn(b"sitemapindex", body)
        self.assertNotIn("if-none-match", captured)
        self.assertNotIn("if-modified-since", captured)

    def test_fetcher_decompresses_gzip_body(self):
        payload = gzip.compress(b"<html><body>Invented recipe</body></html>")
        captured = {}

        class Response:
            headers = {"Content-Encoding": "gzip"}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def geturl(self):
                return "https://example.com/invented"
            def read(self, _limit):
                return payload

        def fake_urlopen(request, timeout):
            captured.update({key.lower(): value for key, value in request.header_items()})
            return Response()

        with mock.patch("indexer.urllib.request.urlopen", fake_urlopen):
            body, _url, _not_modified = Fetcher({}).fetch(
                "https://example.com/invented", accept="text/html", delay=0)
        self.assertIn(b"Invented recipe", body)
        self.assertIn("gzip", captured.get("accept-encoding", ""))

    def test_bbc_sitemap_index_recipe_children_newest_first_within_budget(self):
        self.assertTrue(sitemap_url_matches(
            "https://www.bbcgoodfood.com/sitemap.xml", BBC_SOURCE, root=True))
        self.assertTrue(sitemap_url_matches(
            "https://www.bbcgoodfood.com/sitemaps/2026-Q4-recipe.xml", BBC_SOURCE))
        for child in ("2026-Q4-post.xml", "2026-Q4-editorialList.xml",
                      "2026-Q4-page.xml", "2026-Q4-review.xml",
                      "2026-Q4-glossary.xml", "google-news.xml"):
            self.assertFalse(sitemap_url_matches(
                f"https://www.bbcgoodfood.com/sitemaps/{child}", BBC_SOURCE), child)

        newest_urls = [
            f"https://www.bbcgoodfood.com/recipes/new-{index:03d}" for index in range(405)
        ]
        index = "<sitemapindex>" + "".join(
            f"<sitemap><loc>https://www.bbcgoodfood.com/sitemaps/{child}</loc></sitemap>"
            for child in (
                "2008-Q1-recipe.xml", "2026-Q4-post.xml", "2026-Q4-recipe.xml",
                "2026-Q4-editorialList.xml", "2026-Q4-page.xml",
                "2026-Q4-review.xml", "2026-Q4-glossary.xml", "google-news.xml",
            )) + "</sitemapindex>"
        newest = "<urlset>" + "".join(
            f"<url><loc>{url}</loc></url>" for url in newest_urls) + "</urlset>"
        oldest = ("<urlset><url><loc>https://www.bbcgoodfood.com/recipes/old-one</loc></url>"
                  "</urlset>")
        pages = {
            "https://www.bbcgoodfood.com/feed/atom": "<feed xmlns='http://www.w3.org/2005/Atom'></feed>",
            "https://www.bbcgoodfood.com/sitemap.xml": index,
            "https://www.bbcgoodfood.com/sitemaps/2026-Q4-recipe.xml": newest,
            "https://www.bbcgoodfood.com/sitemaps/2008-Q1-recipe.xml": oldest,
        }
        for url in newest_urls:
            pages[url] = recipe_page(url.rsplit("/", 1)[-1])
        pages["https://www.bbcgoodfood.com/recipes/old-one"] = recipe_page("Old one")
        source = {**BBC_SOURCE, "processBudget": 400}
        fetcher = FakeFetcher(pages)
        output, health, state = index_source(
            source, {}, fetcher, now=datetime(2026, 12, 8, tzinfo=timezone.utc))
        # Only the index and the two recipe children were fetched, newest first.
        sitemap_fetches = [url for url in fetcher.requested if "sitemap" in url]
        self.assertEqual(sitemap_fetches, [
            "https://www.bbcgoodfood.com/sitemap.xml",
            "https://www.bbcgoodfood.com/sitemaps/2026-Q4-recipe.xml",
            "https://www.bbcgoodfood.com/sitemaps/2008-Q1-recipe.xml",
        ])
        self.assertTrue(all(
            conditional is False for url, conditional in fetcher.calls if "sitemap" in url))
        self.assertEqual(health["sitemapFilesFetched"], 3)
        self.assertEqual(health["sitemapFilesFilteredOut"], 6)
        self.assertEqual(health["sitemapUrlsDiscovered"], 406)
        self.assertEqual(health["processedThisRun"], 400)
        self.assertEqual(health["unseenProcessed"], 400)
        self.assertEqual(health["queuedRemaining"], 6)
        self.assertEqual(output[0]["url"], newest_urls[0])
        self.assertEqual(len(state["pendingUrls"]), 6)

    def test_bbc_sitemap_reseeds_when_queue_empty_and_seen_nonempty(self):
        # Migrated/broken state: queue empty, seen non-empty, complete false.
        # Conditional discovery would 304 and strand the queue; the fix must
        # reseed the configured root unconditionally.
        def only_unconditional(body):
            return lambda conditional: (b"", True) if conditional else body
        pages = {
            "https://www.bbcgoodfood.com/feed/atom": "<feed xmlns='http://www.w3.org/2005/Atom'></feed>",
            "https://www.bbcgoodfood.com/sitemap.xml": only_unconditional(
                "<sitemapindex><sitemap><loc>"
                "https://www.bbcgoodfood.com/sitemaps/2026-Q4-recipe.xml"
                "</loc></sitemap><sitemap><loc>"
                "https://www.bbcgoodfood.com/sitemaps/2026-Q4-post.xml"
                "</loc></sitemap></sitemapindex>"),
            "https://www.bbcgoodfood.com/sitemaps/2026-Q4-recipe.xml": only_unconditional(
                "<urlset><url><loc>https://www.bbcgoodfood.com/recipes/historical-soup</loc></url></urlset>"),
            "https://www.bbcgoodfood.com/recipes/historical-soup": recipe_page("Historical soup"),
        }
        existing_url = "https://www.bbcgoodfood.com/recipes/known"
        existing = {existing_url: {
            "id": "known", "title": "Known", "url": existing_url,
            "sourceId": "bbc-good-food", "sourceName": "BBC Good Food",
            "ingredients": ["1 onion"], "method": ["Cook."],
            "extractionStatus": "extracted", "lastCheckedAt": "2026-12-08T00:00:00Z",
        }}
        saved_state = {
            "urls": {}, "pendingUrls": [],
            "sitemap": {
                "queue": ["https://www.bbcgoodfood.com/sitemaps/2026-Q4-post.xml"],
                "seen": ["https://www.bbcgoodfood.com/sitemap.xml",
                         "https://www.bbcgoodfood.com/sitemaps/2026-Q4-post.xml"],
                "complete": False,
            },
        }
        fetcher = FakeFetcher(pages)
        output, health, _state = index_source(
            BBC_SOURCE, existing, fetcher, source_state=saved_state,
            now=datetime(2026, 12, 8, tzinfo=timezone.utc))
        self.assertEqual([item["title"] for item in output], ["Historical soup"])
        self.assertEqual(health["sitemapFilesFetched"], 2)
        self.assertGreaterEqual(health["sitemapFilesFilteredOut"], 2)
        self.assertTrue(all(
            conditional is False for url, conditional in fetcher.calls if "sitemap" in url))

    def test_robots_reseeds_unconditionally_when_seen_nonempty(self):
        source = {
            "id": "example", "name": "Example Kitchen",
            "siteUrl": "https://example.com", "feedUrls": [],
            "processBudget": 10, "sitemapUrlLimit": 100, "sitemapFileLimit": 10,
            "requestDelaySeconds": 0,
            "includePathPatterns": [r"^/recipes/[^/]+$"],
            "excludePathPatterns": [],
        }
        def only_unconditional(body):
            return lambda conditional: (b"", True) if conditional else body
        pages = {
            "https://example.com": "<html><head></head></html>",
            "https://example.com/robots.txt": only_unconditional(
                "Sitemap: https://example.com/sitemap.xml\n"
                "Sitemap: https://example.com/sitemap.xml\n"),
            "https://example.com/sitemap.xml": only_unconditional(
                "<urlset><url><loc>https://example.com/recipes/soup</loc></url></urlset>"),
            "https://example.com/recipes/soup": recipe_page("Soup"),
        }
        saved_state = {
            "urls": {}, "pendingUrls": [],
            "sitemap": {"queue": [], "seen": ["https://example.com/sitemap.xml"],
                        "complete": True},
        }
        fetcher = FakeFetcher(pages)
        output, health, _state = index_source(
            source, {}, fetcher, source_state=saved_state,
            now=datetime(2026, 12, 8, tzinfo=timezone.utc))
        self.assertEqual([item["title"] for item in output], ["Soup"])
        self.assertEqual(health["sitemapFilesFetched"], 1)
        self.assertIn(("https://example.com/robots.txt", False), fetcher.calls)
        self.assertIn(("https://example.com/sitemap.xml", False), fetcher.calls)

    def test_sharding_manifest_and_legacy_loading(self):
        recipes = [{
            **FALLBACK, "id": f"{index:020d}", "title": f"Recipe {index}",
            "url": f"https://example.com/recipes/{index}",
            "ingredients": ["1 onion"], "method": ["Cook."],
            "extractionStatus": "extracted",
        } for index in range(3)]
        manifest, search, shards = build_shards(
            recipes, generated_at="2026-12-08T00:00:00Z", source_health=[], shard_size=2)
        self.assertEqual(manifest["recipeCount"], 3)
        self.assertEqual(len(shards), 2)
        self.assertEqual(search["recipes"][0]["ingredientText"], "1 onion")
        self.assertIn("shard", search["recipes"][0])
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            write_sharded_data(data / "recipes.json", recipes,
                               generated_at="2026-12-08T00:00:00Z", source_health=[])
            _payload, loaded = load_existing_recipes(data / "recipes.json")
            self.assertEqual(len(loaded), 3)
            # Obsolete shards are removed on rewrite.
            (data / "recipe-shards" / "shard-999.json").write_text("{}")
            write_sharded_data(data / "recipes.json", recipes[:1],
                               generated_at="2026-12-09T00:00:00Z", source_health=[])
            self.assertFalse((data / "recipe-shards" / "shard-999.json").exists())
            # Legacy full recipes.json still loads.
            (data / "recipes.json").write_text(json.dumps({"recipes": recipes}))
            _payload, loaded = load_existing_recipes(data / "recipes.json")
            self.assertEqual(len(loaded), 3)


CAPTURED = {
    "title": "<b>Best</b> Tomato Soup",
    "description": "A <script>alert(1)</script> soup.",
    "url": "https://www.seriouseats.com/best-tomato-soup-recipe-1234567?utm_source=x",
    "image": "javascript:alert(1)",
    "ingredients": ["400 g tomatoes", "1 onion"],
    "method": ["Simmer gently."],
    "categories": ["Soup", "Soup"],
    "prepMinutes": 10,
    "sourceId": "spoofed",
    "sourceName": "Spoofed",
}



class WordPressRestTests(unittest.TestCase):
    SOURCE = {
        "id": "lazy-example", "name": "Lazy Example",
        "siteUrl": "https://www.example.com",
        "feedUrls": ["https://example.com/feed"],
        "sitemapUrls": [],
        "includePathPatterns": [r"^/[^/]+$"],
        "excludePathPatterns": [r"^/(?:feed|wp-json)(?:/|$)"],
        "processBudget": 25, "requestDelaySeconds": 0,
        "prioritiseMetadataRetries": True,
        "wordpressRest": True,
    }
    URL = "https://www.example.com/invented-bean-bake"
    CARD = """<div class="recipe-ingredients">
      <div class="ingredients-header ingredients-or-method">INGREDIENTS</div></div>
      <div class="ingredients-section"><p>SAUCE</p>
      <ul><li>200 g invented beans</li><li>1 invented onion</li></ul></div>
      <div class="method-section">
      <div class="method-header ingredients-or-method">METHOD</div>
      <ol><li>Mix the invented ingredients.</li><li>Bake until bubbling.</li></ol>
      </div>"""

    def payload(self, **overrides):
        post = {
            "id": 123,
            "date_gmt": "2026-12-01T10:00:00",
            "slug": "invented-bean-bake",
            "link": "https://www.example.com/invented-bean-bake/",
            "title": {"rendered": "Invented bean bake"},
            "excerpt": {"rendered": "<p>An invented bake.</p>"},
            "content": {"rendered": (
                '<p><img src="https://example.com/bean-bake.jpg"></p>' + self.CARD)},
            "featured_media": 456,
            "categories": [7], "tags": [8],
            "class_list": ["category-dinner", "tag-vegan"],
        }
        post.update(overrides)
        return json.dumps([post])

    def existing(self):
        return {self.URL: {
            "id": "x", "sourceId": "lazy-example", "url": self.URL,
            "title": "Invented bean bake", "description": "", "image": "",
            "publishedAt": "", "categories": [],
            "extractionStatus": "metadata", "ingredients": [], "method": [],
            "lastCheckedAt": "2026-12-08T00:00:00Z",
        }}

    @staticmethod
    def reasons(**overrides):
        reasons = {"empty": 0, "slugMismatch": 0, "linkMismatch": 0,
                   "noContent": 0, "extractionMetadata": 0}
        reasons.update(overrides)
        return reasons

    @staticmethod
    def content_diagnostics(**overrides):
        diagnostics = {
            "pages": 0, "ingredientsHeading": 0, "methodHeading": 0,
            "cardContext": 0, "ingredientSectionItems": 0,
            "methodSectionItems": 0, "classCard": 0, "listItems": 0,
            "replacementChars": 0,
        }
        diagnostics.update(overrides)
        return diagnostics

    def pages(self, rest_result):
        return {
            "https://example.com/feed":
                "<feed xmlns='http://www.w3.org/2005/Atom'></feed>",
            "https://www.example.com/robots.txt": "User-agent: *\n",
            self.URL: "<html><head><title>Invented bean bake</title></head>"
                      "<body><nav><ul><li>Home</li></ul></nav></body></html>",
            wordpress_rest_url(self.URL, self.SOURCE): rest_result,
        }

    def test_slug_and_url_validation(self):
        self.assertEqual(
            wordpress_rest_slug(self.URL, self.SOURCE), "invented-bean-bake")
        self.assertEqual(wordpress_rest_slug(
            "https://example.com/Invented-Bean-Bake", self.SOURCE),
            "invented-bean-bake")
        self.assertEqual(wordpress_rest_slug(
            "https://other.example.com/invented-bean-bake", self.SOURCE), "")
        # Nested permalinks (e.g. School Night Vegan /home/<slug>) use the
        # final segment; the canonical-link check still guards adoption.
        self.assertEqual(wordpress_rest_slug(
            "https://www.example.com/home/invented-bean-bake", self.SOURCE),
            "invented-bean-bake")
        self.assertEqual(wordpress_rest_slug(
            "https://www.example.com/invented_bean_bake", self.SOURCE), "")
        rest_url = wordpress_rest_url(self.URL, self.SOURCE)
        self.assertTrue(rest_url.startswith(
            "https://www.example.com/wp-json/wp/v2/posts?"))
        self.assertIn("slug=invented-bean-bake", rest_url)

    def test_parse_rest_payload_with_card(self):
        recipe = parse_wordpress_rest_post(
            self.payload(), self.SOURCE, self.URL, dict(FALLBACK, url=self.URL))
        self.assertEqual(recipe["extractionStatus"], "extracted")
        self.assertEqual(recipe["extractionMethod"], "wordpress-rest-dom-recipe-card")
        self.assertEqual(recipe["ingredients"], [
            "Sauce: 200 g invented beans", "Sauce: 1 invented onion"])
        self.assertEqual(recipe["publishedAt"], "2026-12-01T10:00:00Z")
        self.assertEqual(recipe["categories"], ["Dinner", "Vegan"])
        self.assertEqual(recipe["image"], "https://example.com/bean-bake.jpg")
        # Slug/link mismatches and empty results are graceful no-matches.
        self.assertIsNone(parse_wordpress_rest_post(
            "[]", self.SOURCE, self.URL, FALLBACK))
        self.assertIsNone(parse_wordpress_rest_post(
            self.payload(slug="other-post"), self.SOURCE, self.URL, FALLBACK))
        self.assertIsNone(parse_wordpress_rest_post(
            self.payload(link="https://www.example.com/other-post/"),
            self.SOURCE, self.URL, FALLBACK))

    def test_www_bare_link_match_and_no_match_reasons(self):
        fallback = dict(FALLBACK, url=self.URL)
        # Post link on the bare host, recipe URL on www (and vice versa).
        recipe, reason, _diagnostics = parse_wordpress_rest_post_with_reason(
            self.payload(link="https://example.com/invented-bean-bake/"),
            self.SOURCE, self.URL, fallback)
        self.assertIsNone(reason)
        self.assertEqual(recipe["extractionStatus"], "extracted")
        bare_url = "https://example.com/invented-bean-bake"
        recipe, reason, _diagnostics = parse_wordpress_rest_post_with_reason(
            self.payload(), self.SOURCE, bare_url,
            dict(FALLBACK, url=bare_url))
        self.assertIsNone(reason)
        self.assertEqual(recipe["extractionStatus"], "extracted")
        # True mismatches are still rejected, with distinct reasons.
        cases = (
            ("[]", "empty"),
            ("not json", "empty"),
            (self.payload(slug="other-post"), "slugMismatch"),
            (self.payload(link="https://www.example.com/other-post/"),
             "linkMismatch"),
            (self.payload(link="https://other.example.com/invented-bean-bake/"),
             "linkMismatch"),
            (self.payload(content={"rendered": ""}), "noContent"),
            (self.payload(content={"rendered": "<p>Just prose.</p>"}),
             "extractionMetadata"),
        )
        for body, expected in cases:
            with self.subTest(expected=expected):
                recipe, reason, _diagnostics = parse_wordpress_rest_post_with_reason(
                    body, self.SOURCE, self.URL, fallback)
                self.assertIsNone(recipe)
                self.assertEqual(reason, expected)

    def test_rest_content_with_malformed_svg_close(self):
        # Invented content replicating the real structure: a print icon
        # whose svg close is malformed (``/>/svg>``) before the card.
        content = (
            '<div class="print strong"><a href="?print-version=true">'
            '<svg><path d="M1"/></svg><div> PRINT</div></a></div>'
            .replace("</svg>", "/svg>") + self.CARD)
        recipe, reason, diagnostics = parse_wordpress_rest_post_with_reason(
            self.payload(content={"rendered": content}),
            self.SOURCE, self.URL, dict(FALLBACK, url=self.URL))
        self.assertIsNone(reason)
        self.assertEqual(recipe["extractionStatus"], "extracted")
        self.assertEqual(diagnostics, self.content_diagnostics(
            pages=1, ingredientsHeading=1, methodHeading=1,
            ingredientSectionItems=2, methodSectionItems=2,
            classCard=1, listItems=4))

    def test_index_source_records_no_match_reason(self):
        output, health, _state = index_source(
            self.SOURCE, self.existing(),
            FakeFetcher(self.pages(self.payload(
                link="https://www.example.com/other-post/"))),
            now=datetime(2026, 12, 9, tzinfo=timezone.utc))
        self.assertEqual(output[0]["extractionStatus"], "metadata")
        self.assertEqual(health["wordpressRest"]["noMatch"], 1)
        self.assertEqual(health["wordpressRest"]["noMatchReasons"],
                         self.reasons(linkMismatch=1))

    def test_index_source_uses_rest_fallback_for_metadata_page(self):
        fetcher = FakeFetcher(self.pages(self.payload()))
        output, health, _state = index_source(
            self.SOURCE, self.existing(), fetcher,
            now=datetime(2026, 12, 9, tzinfo=timezone.utc))
        self.assertEqual(output[0]["extractionStatus"], "extracted")
        self.assertEqual(health["extracted"], 1)
        self.assertEqual(health["metadataOnly"], 0)
        self.assertEqual(health["wordpressRest"], {
            "attempts": 1, "extracted": 1, "partial": 0,
            "noMatch": 0, "errors": 0,
            "noMatchReasons": self.reasons(),
            "contentDiagnostics": self.content_diagnostics(
                pages=1, ingredientsHeading=1, methodHeading=1,
                ingredientSectionItems=2, methodSectionItems=2,
                classCard=1, listItems=4),
        })
        self.assertIn(wordpress_rest_url(self.URL, self.SOURCE), fetcher.requested)

    def test_rest_failure_falls_back_to_metadata(self):
        for rest_result, expected in (
            ("[]", {"attempts": 1, "extracted": 0, "partial": 0,
                    "noMatch": 1, "errors": 0,
                    "noMatchReasons": self.reasons(empty=1),
                    "contentDiagnostics": self.content_diagnostics()}),
            (FetchError("HTTP 404", 404),
             {"attempts": 1, "extracted": 0, "partial": 0,
              "noMatch": 1, "errors": 0,
              "noMatchReasons": self.reasons(empty=1),
              "contentDiagnostics": self.content_diagnostics()}),
            (FetchError("HTTP 500", 500),
             {"attempts": 1, "extracted": 0, "partial": 0,
              "noMatch": 0, "errors": 1,
              "noMatchReasons": self.reasons(),
              "contentDiagnostics": self.content_diagnostics()}),
        ):
            with self.subTest(rest_result=rest_result):
                output, health, _state = index_source(
                    self.SOURCE, self.existing(),
                    FakeFetcher(self.pages(rest_result)),
                    now=datetime(2026, 12, 9, tzinfo=timezone.utc))
                self.assertEqual(output[0]["extractionStatus"], "metadata")
                self.assertEqual(health["wordpressRest"], expected)

    def test_rest_429_counts_towards_rate_limit_stop(self):
        source = {**self.SOURCE, "rateLimitStopAfter": 1}
        output, health, _state = index_source(
            source, self.existing(),
            FakeFetcher(self.pages(FetchError(
                "HTTP 429", 429, retry_after=3600))),
            now=datetime(2026, 12, 9, tzinfo=timezone.utc))
        self.assertEqual(output[0]["extractionStatus"], "metadata")
        self.assertEqual(output[0]["lastError"], "HTTP 429")
        self.assertTrue(health["rateLimited"])
        self.assertTrue(health["rateLimitStopped"])
        self.assertEqual(health["blocked"], 1)
        self.assertEqual(health["wordpressRest"]["errors"], 1)

    def test_wordpress_blog_sources_opt_in(self):
        sources = json.loads(
            (Path(__file__).resolve().parents[1] / "data" / "sources.json").read_text())
        opted_in = [item["id"] for item in sources["sources"]
                    if item.get("wordpressRest")]
        # WordPress blogs get the REST cascade step; blocked sources
        # (Allrecipes, Serious Eats), BBC and the rate-limited sources
        # (Vegan Richa, Easy Cheesy Vegetarian) deliberately do not.
        self.assertEqual(opted_in, [
            "connoisseurus-veg", "jessica-in-the-kitchen",
            "lazy-cat-kitchen", "love-and-lemons", "madeleine-olivia",
            "minimalist-baker", "rainbow-plant-life", "school-night-vegan",
            "the-cozy-cook"])
        lazy = next(item for item in sources["sources"]
                    if item["id"] == "lazy-cat-kitchen")
        self.assertTrue(lazy["prioritiseMetadataRetries"])


class RateLimitTests(unittest.TestCase):
    def test_parse_retry_after_delta_and_http_date(self):
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        self.assertEqual(parse_retry_after("120", now=now), 120)
        self.assertEqual(
            parse_retry_after("Tue, 08 Dec 2026 00:02:00 GMT", now=now), 120)
        self.assertIsNone(parse_retry_after("soon", now=now))

    def test_fetcher_does_not_retry_429_and_preserves_retry_after(self):
        import urllib.error
        calls = []

        def fake_urlopen(request, timeout):
            calls.append(request.full_url)
            raise urllib.error.HTTPError(
                request.full_url, 429, "Too Many Requests",
                {"Retry-After": "3600"}, None,
            )

        with mock.patch("indexer.urllib.request.urlopen", fake_urlopen), \
                mock.patch("indexer.time.sleep") as sleep:
            with self.assertRaises(FetchError) as raised:
                Fetcher({}).fetch(
                    "https://example.com/recipe", accept="text/html",
                    retries=2, delay=0,
                )
        self.assertEqual(len(calls), 1)
        self.assertEqual(raised.exception.status, 429)
        self.assertEqual(raised.exception.retry_after, 3600)
        sleep.assert_not_called()

    def test_index_source_stops_after_repeated_429_and_keeps_queue(self):
        source = {
            "id": "limited", "name": "Limited Kitchen",
            "siteUrl": "https://limited.example.com",
            "feedUrls": ["https://limited.example.com/feed"],
            "sitemapUrls": [],
            "includePathPatterns": [r"^/[^/]+$"],
            "excludePathPatterns": [r"^/feed$"],
            "processBudget": 10,
            "requestDelaySeconds": 0,
            "rateLimitStopAfter": 3,
        }
        entries = "".join(
            f"<entry><title>R{i}</title>"
            f"<link href=\"https://limited.example.com/r{i}\"/></entry>"
            for i in range(6)
        )
        pages = {
            "https://limited.example.com/feed":
                f"<feed xmlns=\"http://www.w3.org/2005/Atom\">{entries}</feed>",
            "https://limited.example.com/robots.txt": "User-agent: *\n",
        }
        for i in range(6):
            pages[f"https://limited.example.com/r{i}"] = FetchError(
                "HTTP 429", 429, retry_after=3600)
        fetcher = FakeFetcher(pages)
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        output, health, state = index_source(source, {}, fetcher, now=now)
        self.assertEqual(len(output), 3)
        self.assertEqual(health["processedThisRun"], 3)
        self.assertEqual(health["blocked"], 3)
        self.assertTrue(health["rateLimited"])
        self.assertTrue(health["rateLimitStopped"])
        self.assertEqual(health["rateLimitRetryAfterSeconds"], 3600)
        self.assertEqual(health["queuedRemaining"], 3)
        self.assertEqual(state["pendingUrls"], [
            "https://limited.example.com/r3",
            "https://limited.example.com/r4",
            "https://limited.example.com/r5",
        ])
        self.assertNotIn("https://limited.example.com/r3", fetcher.requested)
        record = state["urls"]["https://limited.example.com/r0"]
        self.assertEqual(record["retryAfterSeconds"], 3600)
        # Normal blocked backoff is longer than one hour, so it still wins.
        self.assertEqual(record["nextRetryAt"], "2026-12-15T00:00:00Z")

    def test_rate_limited_source_config_is_conservative(self):
        sources = json.loads(
            (Path(__file__).resolve().parents[1] / "data" / "sources.json").read_text())
        by_id = {item["id"]: item for item in sources["sources"]}
        self.assertEqual(by_id["vegan-richa"]["processBudget"], 25)
        self.assertEqual(by_id["vegan-richa"]["requestDelaySeconds"], 3)
        self.assertEqual(by_id["easy-cheesy-vegetarian"]["processBudget"], 25)
        self.assertEqual(by_id["easy-cheesy-vegetarian"]["requestDelaySeconds"], 2)

class BlockedSourceTests(unittest.TestCase):
    def _sources(self):
        payload = json.loads(
            (Path(__file__).resolve().parents[1] / "data" / "sources.json").read_text())
        return {item["id"]: item for item in payload["sources"]}

    def test_blocked_source_config_and_url_patterns(self):
        sources = self._sources()
        allrecipes = sources["allrecipes"]
        serious = sources["serious-eats"]
        self.assertEqual(allrecipes["sitemapUrls"],
                         ["https://www.allrecipes.com/sitemap.xml"])
        self.assertEqual(serious["sitemapUrls"],
                         ["https://www.seriouseats.com/sitemap.xml"])
        for source, host in ((allrecipes, "www.allrecipes.com"),
                             (serious, "www.seriouseats.com")):
            self.assertTrue(sitemap_url_matches(f"https://{host}/sitemap.xml", source, root=True))
            self.assertTrue(sitemap_url_matches(f"https://{host}/sitemap_1.xml", source))
            self.assertFalse(sitemap_url_matches(f"https://{host}/google-news-sitemap.xml", source))
            self.assertFalse(sitemap_url_matches(f"https://{host}/google-news-sitemap.xml", source, root=True))
            self.assertEqual(source["pendingUrlLimit"], 10000)
        self.assertTrue(url_matches_source(
            "https://www.allrecipes.com/recipe/12345/tomato-soup", allrecipes))
        self.assertTrue(url_matches_source(
            "https://www.allrecipes.com/tomato-soup-recipe-12345678", allrecipes))
        self.assertFalse(url_matches_source(
            "https://www.allrecipes.com/recipes/123/dinner", allrecipes))
        for url in (
            "https://www.seriouseats.com/tomato-soup-recipe-1234567",
            "https://www.seriouseats.com/tomato-soup-recipe",
            "https://www.seriouseats.com/tomato-soup-recipe-how-to-make-it",
            "https://www.seriouseats.com/recipes/tomato-soup",
        ):
            self.assertTrue(url_matches_source(url, serious), url)
        for url in (
            "https://www.seriouseats.com/best-soup-recipes",
            "https://www.seriouseats.com/best-soup-recipes-1234567",
            "https://www.seriouseats.com/roundups/best-soups",
            "https://www.seriouseats.com/articles/knife-guide",
        ):
            self.assertFalse(url_matches_source(url, serious), url)

    def test_pending_urls_capped_but_queue_count_honest(self):
        source = {
            "id": "serious-eats", "name": "Serious Eats",
            "siteUrl": "https://www.seriouseats.com", "feedUrls": [],
            "processBudget": 1, "sitemapUrlLimit": 20000, "sitemapFileLimit": 5,
            "pendingUrlLimit": 3, "requestDelaySeconds": 0,
            "sitemapUrls": ["https://www.seriouseats.com/sitemap.xml"],
            "sitemapIncludePatterns": [r"^/sitemap_\d+\.xml$"],
            "sitemapExcludePatterns": [r"google-news"],
            "includePathPatterns": [r"^/[^/]+-recipe(?:-\d+)?$"],
            "excludePathPatterns": [],
        }
        children = "".join(
            f"<sitemap><loc>https://www.seriouseats.com/sitemap_{n}.xml</loc></sitemap>"
            for n in (1,))
        pages_list = "".join(
            f"<url><loc>https://www.seriouseats.com/soup-{n}-recipe-{1000000 + n}</loc></url>"
            for n in range(10))
        pages = {
            "https://www.seriouseats.com/sitemap.xml":
                f"<sitemapindex>{children}</sitemapindex>",
            "https://www.seriouseats.com/sitemap_1.xml":
                f"<urlset>{pages_list}</urlset>",
            "https://www.seriouseats.com/soup-0-recipe-1000000":
                FetchError("HTTP 403", 403),
        }
        _output, health, state = index_source(
            source, {}, FakeFetcher(pages),
            now=datetime(2026, 12, 8, tzinfo=timezone.utc))
        self.assertEqual(health["candidatesDiscovered"], 10)
        self.assertEqual(health["processedThisRun"], 1)
        self.assertEqual(health["queuedRemaining"], 9)
        self.assertEqual(health["pendingStored"], 3)
        self.assertEqual(len(state["pendingUrls"]), 3)

    def test_imported_recipe_sanitisation_and_source_mapping(self):
        recipe = sanitise_imported_recipe(CAPTURED)
        self.assertEqual(recipe["title"], "Best Tomato Soup")
        self.assertNotIn("<script>", recipe["description"])
        self.assertEqual(recipe["image"], "")
        self.assertEqual(recipe["url"],
                         "https://www.seriouseats.com/best-tomato-soup-recipe-1234567")
        self.assertEqual(recipe["sourceId"], "serious-eats")
        self.assertEqual(recipe["sourceName"], "Serious Eats")
        self.assertEqual(recipe["extractionStatus"], "extracted")
        self.assertTrue(recipe["browserImported"])
        allrecipes = sanitise_imported_recipe(
            {**CAPTURED, "url": "https://www.allrecipes.com/recipe/1/soup"})
        self.assertEqual(allrecipes["sourceId"], "allrecipes")
        other = sanitise_imported_recipe(
            {**CAPTURED, "url": "https://example-kitchen.com/soup"})
        self.assertEqual(other["sourceId"], "example-kitchen")
        with self.assertRaises(ValueError):
            sanitise_imported_recipe({**CAPTURED, "url": "http://www.seriouseats.com/x-recipe"})
        with self.assertRaises(ValueError):
            sanitise_imported_recipe({**CAPTURED, "ingredients": ["x"] * 201})
        with self.assertRaises(ValueError):
            validate_import_payload({"schemaVersion": 2, "recipes": [CAPTURED]})
        with self.assertRaises(ValueError):
            validate_import_payload({"schemaVersion": 1, "recipes": [CAPTURED] * 51})

    def test_imported_recipe_preserved_and_not_refetched(self):
        imported = sanitise_imported_recipe(CAPTURED)
        source = self._sources()["serious-eats"]
        source = {**source, "feedUrls": ["https://www.seriouseats.com/rss"],
                  "requestDelaySeconds": 0}
        feed = """<feed xmlns="http://www.w3.org/2005/Atom"><entry>
          <title>Best Tomato Soup</title>
          <link href="https://www.seriouseats.com/best-tomato-soup-recipe-1234567"/>
          </entry></feed>"""
        pages = {
            "https://www.seriouseats.com/rss": feed,
            "https://www.seriouseats.com/sitemap.xml": FetchError("HTTP 403", 403),
            imported["url"]: FetchError("HTTP 403", 403),
        }
        fetcher = FakeFetcher(pages)
        output, health, _state = index_source(
            source, {imported["url"]: imported}, fetcher,
            now=datetime(2026, 12, 8, tzinfo=timezone.utc))
        self.assertNotIn(imported["url"], fetcher.requested)
        self.assertEqual(output, [])
        self.assertEqual(health["extracted"], 1)
        self.assertEqual(health["browserImported"], 1)
        self.assertEqual(health["queuedRemaining"], 0)
        # Imported-only sources get a health record from the final catalogue.
        records = apply_imported_health([], [imported])
        self.assertEqual(records[0]["sourceId"], "serious-eats")
        self.assertEqual(records[0]["extracted"], 1)

    def test_issue_import_creates_and_merges_imported_file(self):
        body = "Please import.\n\n```json\n" + json.dumps(
            {"schemaVersion": 1, "recipes": [CAPTURED]}) + "\n```\n"
        payload = parse_import_issue_body(body)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "imported-recipes.json"
            self.assertEqual(load_imported_recipes(path), [])
            count, total = import_recipes(path, payload)
            self.assertEqual((count, total), (1, 1))
            self.assertTrue(path.exists())
            # Re-importing a poorer copy does not downgrade the stored recipe.
            poorer = {"schemaVersion": 1, "recipes": [
                {**CAPTURED, "ingredients": [], "method": []}]}
            count, total = import_recipes(path, poorer)
            self.assertEqual((count, total), (1, 1))
            stored = load_imported_recipes(path)
            self.assertEqual(stored[0]["extractionStatus"], "extracted")
            self.assertEqual(len(stored[0]["ingredients"]), 2)
            with self.assertRaises(ValueError):
                import_recipes(path, {"schemaVersion": 1, "recipes": [
                    {**CAPTURED, "url": "javascript:alert(1)"}]})
        with self.assertRaises(ValueError):
            parse_import_issue_body("no json here")



class DirectBringTests(unittest.TestCase):
    PAYLOAD = {
        "schemaVersion": 1,
        "items": ["598 g tofu", "9 cloves garlic", "salt, as needed"],
        "bringItems": [
            {"name": "tofu", "spec": "598 g"},
            {"name": "Garlic", "spec": "9 cloves"},
            {"name": "Salt", "spec": ""},
        ],
    }

    def fake_transport(self, calls, lists=None, login_status=200):
        def transport(method, url, headers, body):
            calls.append((method, url, headers, body))
            if url.endswith("v2/bringauth"):
                if login_status != 200:
                    return login_status, "{}"
                return 200, json.dumps({
                    "uuid": "user-1", "publicUuid": "pub-1",
                    "bringListUUID": "list-default",
                    "access_token": "tok", "token_type": "Bearer",
                    "expires_in": 3600})
            if url.endswith("bringusers/user-1/lists"):
                return 200, json.dumps({"lists": lists or [
                    {"listUuid": "list-other", "name": "Holiday",
                     "theme": "x"},
                    {"listUuid": "list-default", "name": "Weekly shop",
                     "theme": "x"}]})
            if "/items" in url:
                return 200, "{}"
            raise AssertionError(url)
        return transport

    def test_send_logs_in_and_batch_adds_to_default_list(self):
        calls = []
        name, count = send_to_bring(
            self.PAYLOAD, "a@example.com", "secret",
            transport=self.fake_transport(calls))
        self.assertEqual((name, count), ("Weekly shop", 3))
        method, url, headers, body = calls[0]
        self.assertEqual((method, url),
                         ("POST", "https://api.getbring.com/rest/v2/bringauth"))
        self.assertIn(b"email=a%40example.com", body)
        # Login must not carry Bring client headers (bring-api parity).
        self.assertNotIn("Authorization", headers)
        self.assertNotIn("X-BRING-API-KEY", headers)
        method, url, headers, body = calls[-1]
        self.assertEqual(method, "PUT")
        self.assertTrue(url.endswith(
            "v2/bringlists/list-default/items"), url)
        self.assertEqual(headers["Authorization"], "Bearer tok")
        self.assertEqual(headers["X-BRING-USER-UUID"], "user-1")
        changes = json.loads(body)["changes"]
        self.assertEqual(
            [(c["itemId"], c["spec"], c["operation"]) for c in changes],
            [("Tofu", "598 g", "TO_PURCHASE"),
             ("Garlic", "9 cloves", "TO_PURCHASE"),
             ("Salt", "", "TO_PURCHASE")])
        self.assertNotIn(b"secret", json.dumps(
            [(c[3] or b"").decode("utf-8", "ignore") for c in calls[1:]]).encode())

    def test_list_name_matching_case_insensitive_and_missing(self):
        calls = []
        name, _ = send_to_bring(
            self.PAYLOAD, "a@example.com", "secret",
            list_name="holiday", transport=self.fake_transport(calls))
        self.assertEqual(name, "Holiday")
        self.assertIn("list-other", calls[-1][1])
        with self.assertRaises(BringError) as ctx:
            send_to_bring(self.PAYLOAD, "a@example.com", "secret",
                          list_name="Nope",
                          transport=self.fake_transport([]))
        self.assertIn("Weekly shop", str(ctx.exception))

    def test_missing_secrets_and_login_failure(self):
        with self.assertRaises(BringError) as ctx:
            send_to_bring(self.PAYLOAD, "", "")
        self.assertIn("BRING_EMAIL", str(ctx.exception))
        with self.assertRaises(BringError) as ctx:
            send_to_bring(self.PAYLOAD, "a@example.com", "wrong",
                          transport=self.fake_transport(
                              [], login_status=401))
        self.assertIn("BRING_PASSWORD", str(ctx.exception))
        self.assertNotIn("wrong", str(ctx.exception))

    def test_secret_whitespace_stripped_and_error_detail(self):
        calls = []
        send_to_bring(self.PAYLOAD, "  a@example.com\n", " secret \n",
                      transport=self.fake_transport(calls))
        self.assertIn(b"email=a%40example.com", calls[0][3])
        self.assertIn(b"password=secret", calls[0][3])
        def bad(method, url, headers, body):
            return 401, '{"message": "invalid credentials"}'
        with self.assertRaises(BringError) as ctx:
            send_to_bring(self.PAYLOAD, "a@example.com", "wrong",
                          transport=bad)
        self.assertIn("HTTP 401", str(ctx.exception))
        self.assertIn("invalid credentials", str(ctx.exception))
        self.assertIn("Google/Apple", str(ctx.exception))
        self.assertNotIn("wrong", str(ctx.exception))

    def test_items_derived_from_lines_without_structured_payload(self):
        items = bring_items_from_payload({
            "schemaVersion": 1,
            "items": ["598 g tofu", "9 cloves garlic", "2 onions",
                      "salt, as needed", "washing-up liquid"]})
        self.assertEqual(items, [
            {"name": "Tofu", "spec": "598 g"},
            {"name": "Garlic", "spec": "9 cloves"},
            {"name": "Onions", "spec": "2"},
            {"name": "Salt", "spec": ""},
            {"name": "Washing-up liquid", "spec": ""}])


class TimeBudgetAndBlockedTests(unittest.TestCase):
    def _source(self, **extra):
        return {"id":"blocked","name":"Blocked","siteUrl":"https://blocked.example.com",
          "feedUrls":["https://blocked.example.com/feed"],"sitemapUrls":[],
          "includePathPatterns":[r"^/[^/]+$"],"excludePathPatterns":[r"^/feed$"],
          "processBudget":10,"requestDelaySeconds":0,**extra}
    def _pages(self, error):
        entries="".join(f"<entry><title>R{i}</title><link href=\"https://blocked.example.com/r{i}\"/></entry>" for i in range(6))
        pages={"https://blocked.example.com/feed":f"<feed xmlns=\"http://www.w3.org/2005/Atom\">{entries}</feed>",
               "https://blocked.example.com/robots.txt":"User-agent: *\n"}
        for i in range(6): pages[f"https://blocked.example.com/r{i}"]=error
        return pages
    def test_blocked_circuit_breaker(self):
        fetcher=FakeFetcher(self._pages(FetchError("HTTP 403",403)))
        output,health,state=index_source(self._source(blockedStopAfter=3,timeBudgetSeconds=60),{},fetcher,now=datetime(2026,12,9,tzinfo=timezone.utc))
        self.assertEqual(len(output),3); self.assertTrue(health["blockedStopped"])
        self.assertEqual(health["blocked"],3); self.assertEqual(health["queuedRemaining"],3)
        self.assertNotIn("https://blocked.example.com/r3",fetcher.requested)
    def test_time_budget_stops_source(self):
        ticks=iter([0,0,0,0,0,100,100,100,100,100,100,100])
        fetcher=FakeFetcher(self._pages(FetchError("HTTP 500",500)))
        output,health,state=index_source(self._source(timeBudgetSeconds=10),{},fetcher,now=datetime(2026,12,9,tzinfo=timezone.utc),clock=lambda: next(ticks,100))
        self.assertTrue(health["timeBudgetExceeded"]); self.assertLess(len(output),6)
        self.assertGreaterEqual(health["elapsedSeconds"],10)
    def test_blocked_source_config(self):
        sources=json.loads((Path(__file__).resolve().parents[1]/"data"/"sources.json").read_text())
        by={s["id"]:s for s in sources["sources"]}
        for sid in ("allrecipes","serious-eats"):
            self.assertEqual(by[sid]["timeBudgetSeconds"],60)
            self.assertEqual(by[sid]["blockedStopAfter"],3)
        for sid in ("love-and-lemons","tinned-tomatoes","jessica-in-the-kitchen"):
            self.assertIn(sid,by)
        # Blocked from GitHub Actions (HTTP 403, metadata-only): removed.
        for sid in ("cookie-and-kate","vegan-huggs"):
            self.assertNotIn(sid,by)
        self.assertEqual(by["love-and-lemons"]["sitemapUrls"],
                         ["https://www.loveandlemons.com/sitemap.xml"])
        tinned=by["tinned-tomatoes"]
        self.assertEqual(tinned["feedUrls"],[])
        self.assertEqual(tinned["processBudget"],25)
        self.assertGreaterEqual(tinned["requestDelaySeconds"],2)
        self.assertEqual(tinned["rateLimitStopAfter"],3)


if __name__ == "__main__":
    unittest.main()


class BringListTests(unittest.TestCase):
    def test_validate_and_render(self):
        title, items = validate_bring_payload({
            "schemaVersion": 1, "title": "Weekly shop",
            "items": ["600 g chickpeas", "600 g chickpeas", "2 onions"]})
        self.assertEqual(title, "Weekly shop")
        self.assertEqual(items, ["600 g chickpeas", "2 onions"])
        page = render_bring_html(title, items)
        start = page.index("{")
        recipe = json.loads(page[start:page.index("</script>")])
        self.assertEqual(recipe["@type"], "Recipe")
        self.assertEqual(recipe["recipeIngredient"], items)

    def test_validation_rejects_bad_payloads(self):
        for payload in (
                {"schemaVersion": 2, "items": ["x"]},
                {"schemaVersion": 1, "items": []},
                {"schemaVersion": 1, "items": ["x"] * 201},
                {"schemaVersion": 1, "items": [42]},
                {"schemaVersion": 1, "items": ["x" * 201]},
                {"schemaVersion": 1, "items": ["  "]},
        ):
            with self.assertRaises(ValueError):
                validate_bring_payload(payload)

    def test_markup_is_stripped_and_escaped(self):
        _title, items = validate_bring_payload({
            "schemaVersion": 1,
            "items": ["<script>alert(1)</script> 600 g chickpeas"]})
        self.assertEqual(items, ["alert(1) 600 g chickpeas"])
        page = render_bring_html('A "quoted" <title>', ["a & b </script>"])
        self.assertNotIn("</script>\n  <ul>", page.replace(
            "\\u003c/script>", ""))
        self.assertIn("a &amp; b", page)
        self.assertIn("\\u003c/script>", page)

    def test_publish_from_issue_body(self):
        body = "Publish.\n```json\n" + json.dumps({
            "schemaVersion": 1, "items": ["600 g chickpeas"]}) + "\n```"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "data" / "bring-shopping-list.html"
            title, count = publish_bring_list(
                output, parse_bring_issue_body(body))
            self.assertEqual((title, count), ("CleanRecipe shopping list", 1))
            self.assertIn("600 g chickpeas", output.read_text(encoding="utf-8"))
        with self.assertRaises(ValueError):
            parse_bring_issue_body("no json here")
