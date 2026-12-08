import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from add_source_from_issue import add_source, parse_issue_body  # noqa: E402
from indexer import (  # noqa: E402
    FetchError,
    build_shards,
    canonicalise_url,
    classify_dietary,
    convert_ingredient,
    convert_method_temperature,
    extract_recipe_from_html,
    index_source,
    load_existing_recipes,
    merge_recipes,
    parse_feed,
    parse_sitemap,
    prune_non_matching,
    url_matches_source,
    validate_https_url,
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
    "processBudget": 2, "sitemapUrlLimit": 100, "sitemapFileLimit": 10,
    "requestDelaySeconds": 0,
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

    def fetch(self, url, *, accept, retries=2, delay=1.0):
        self.requested.append(url)
        result = self.pages.get(url)
        if result is None:
            raise FetchError("HTTP 404", 404)
        if isinstance(result, Exception):
            raise result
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
        kept, pruned = prune_non_matching(existing, {"bbc-good-food": BBC_SOURCE})
        self.assertEqual(pruned, 1)
        self.assertEqual([item["url"] for item in kept],
                         ["https://www.bbcgoodfood.com/recipes/soup"])

    def test_other_source_patterns(self):
        allrecipes = {"includePathPatterns": [r"^/recipe/\d+/[^/]+$", r"^/[^/]+-\d{5,}$"],
                      "excludePathPatterns": [r"^/recipes(?:/|$)"]}
        self.assertTrue(url_matches_source("https://www.allrecipes.com/recipe/123/soup", allrecipes))
        self.assertTrue(url_matches_source("https://www.allrecipes.com/vintage-candy-12292660", allrecipes))
        self.assertFalse(url_matches_source("https://www.allrecipes.com/recipes/123/dinner", allrecipes))
        serious = {"includePathPatterns": [r"^/[^/]+-recipe-\d+$", r"^/recipes/[^/]+$"],
                   "excludePathPatterns": [r"^/(?:roundups|collections)(?:/|$)"]}
        self.assertTrue(url_matches_source("https://www.seriouseats.com/soup-recipe-123", serious))
        self.assertFalse(url_matches_source("https://www.seriouseats.com/roundups/best-soups", serious))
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
            "https://www.bbcgoodfood.com/robots.txt": "",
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
            "https://www.bbcgoodfood.com/robots.txt": "",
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


if __name__ == "__main__":
    unittest.main()
