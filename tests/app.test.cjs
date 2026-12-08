const test = require("node:test");
const assert = require("node:assert/strict");
const {
  convertIngredient, convertMethodTemperature, isHttpsUrl,
  normaliseDataPayload, mergeRecipeBody, validateImportPayload,
  mergeImportedRecipes, sanitiseImportedRecipe, bookmarkletMain, BOOKMARKLET_CODE
} = require("../assets/app.js");

test("metric conversion and scaling", () => {
  assert.equal(convertIngredient("8 oz cheese"), "227 g cheese");
  assert.equal(convertIngredient("2 cups plain flour", 2), "480 g plain flour");
  assert.equal(convertIngredient("1-2 tbsp oil", 2), "30–60 ml oil");
  assert.equal(convertIngredient("2 onions", 4), "8 onions");
  assert.equal(convertIngredient("400 g chickpeas", 0.5), "200 g chickpeas");
});

test("temperature and URL validation", () => {
  assert.equal(convertMethodTemperature("Bake at 400°F."), "Bake at 204°C.");
  assert.equal(isHttpsUrl("https://example.com/feed"), true);
  assert.equal(isHttpsUrl("http://example.com/feed"), false);
  assert.equal(isHttpsUrl("javascript:alert(1)"), false);
});

test("sharded and legacy data payloads", () => {
  const search = { recipes: [{ id: "1", ingredientText: "1 onion", shard: "data/recipe-shards/shard-000.json" }],
    sourceHealth: [{ sourceId: "bbc-good-food" }], generatedAt: "2026-12-08T00:00:00Z" };
  const legacy = { recipes: [{ id: "2", ingredients: ["1 onion"], method: ["Cook."] }],
    sourceHealth: [], generatedAt: "2026-12-07T00:00:00Z" };
  assert.equal(normaliseDataPayload(search, legacy).sharded, true);
  assert.equal(normaliseDataPayload(null, legacy).recipes[0].id, "2");
  assert.equal(normaliseDataPayload({ recipes: [] }, legacy).recipes.length, 0);
  const merged = mergeRecipeBody(search.recipes[0],
    { id: "1", ingredients: ["1 onion"], method: ["Cook."] });
  assert.deepEqual(merged.method, ["Cook."]);
  assert.equal(merged.shard, "data/recipe-shards/shard-000.json");
});

const CAPTURED = {
  title: "<b>Best</b> Tomato Soup",
  description: "A soup.",
  url: "https://www.seriouseats.com/best-tomato-soup-recipe-1234567?utm_source=x",
  image: "javascript:alert(1)",
  ingredients: ["400 g tomatoes", "1 onion"],
  method: ["Simmer gently."],
  categories: ["Soup", "Soup"],
  sourceId: "spoofed"
};

test("import payload validation and sanitisation", () => {
  const [recipe] = validateImportPayload({ schemaVersion: 1, recipes: [CAPTURED] });
  assert.equal(recipe.title, "Best Tomato Soup");
  assert.equal(recipe.image, "");
  assert.equal(recipe.url, "https://www.seriouseats.com/best-tomato-soup-recipe-1234567");
  assert.equal(recipe.sourceId, "serious-eats");
  assert.equal(recipe.extractionStatus, "extracted");
  assert.equal(recipe.dietary.vegetarian, true);
  assert.throws(() => validateImportPayload({ schemaVersion: 2, recipes: [CAPTURED] }));
  assert.throws(() => validateImportPayload({ schemaVersion: 1, recipes: [] }));
  assert.throws(() => sanitiseImportedRecipe({ ...CAPTURED, url: "http://example.com/soup" }));
  assert.throws(() => sanitiseImportedRecipe({ ...CAPTURED, ingredients: Array(201).fill("x") }));
});

test("imported recipes merge and dedupe by canonical URL", () => {
  const catalogue = [{
    id: "abc", title: "Best Tomato Soup",
    url: "https://www.seriouseats.com/best-tomato-soup-recipe-1234567",
    sourceId: "serious-eats", extractionStatus: "metadata",
    ingredients: [], method: [], shard: "data/recipe-shards/shard-000.json"
  }];
  const [captured] = validateImportPayload({ schemaVersion: 1, recipes: [CAPTURED] });
  const merged = mergeImportedRecipes(catalogue, [captured]);
  assert.equal(merged.length, 1);
  assert.equal(merged[0].id, "abc");
  assert.equal(merged[0].extractionStatus, "extracted");
  assert.deepEqual(merged[0].ingredients, CAPTURED.ingredients);
  // A poorer duplicate does not downgrade the richer record.
  const poorer = sanitiseImportedRecipe({ ...CAPTURED, ingredients: [], method: [] });
  assert.equal(mergeImportedRecipes(merged, [poorer])[0].extractionStatus, "extracted");
  // A new captured recipe is appended.
  const other = sanitiseImportedRecipe({
    ...CAPTURED, title: "Other", url: "https://www.allrecipes.com/recipe/1/other"
  });
  assert.equal(mergeImportedRecipes(merged, [other]).length, 2);
  assert.equal(other.sourceId, "allrecipes");
});

test("bookmarklet extracts JSON-LD recipe without external requests", () => {
  const jsonLd = JSON.stringify({
    "@context": "https://schema.org",
    "@graph": [
      { "@type": "WebPage", name: "Soup page" },
      {
        "@type": ["Thing", "Recipe"],
        name: "Best Tomato Soup",
        description: "A soup.",
        image: [{ "@type": "ImageObject", url: "https://www.seriouseats.com/soup.jpg" }],
        recipeYield: ["Serves 4", "4 servings"],
        prepTime: "PT10M",
        cookTime: "PT1H30M",
        recipeCategory: "Soup",
        keywords: "tomato, easy",
        recipeIngredient: ["400 g tomatoes", "1 onion"],
        recipeInstructions: [
          { "@type": "HowToSection", name: "Cook", itemListElement: [
            { "@type": "HowToStep", text: "Simmer gently." },
            { "@type": "HowToStep", name: "Blend until smooth." }
          ] }
        ],
        suitableForDiet: "https://schema.org/VeganDiet"
      }
    ]
  });
  const doc = {
    title: "Fallback title",
    location: { href: "https://www.seriouseats.com/best-tomato-soup-recipe-1234567" },
    querySelectorAll: selector => selector.includes("ld+json")
      ? [{ textContent: jsonLd }] : [],
    querySelector: selector => selector.includes("canonical")
      ? { href: "https://www.seriouseats.com/best-tomato-soup-recipe-1234567" } : null
  };
  const payload = bookmarkletMain(doc, {});
  assert.equal(payload.schemaVersion, 1);
  const [recipe] = payload.recipes;
  assert.equal(recipe.title, "Best Tomato Soup");
  assert.equal(recipe.image, "https://www.seriouseats.com/soup.jpg");
  assert.equal(recipe.yield, "Serves 4");
  assert.equal(recipe.prepMinutes, 10);
  assert.equal(recipe.cookMinutes, 90);
  assert.deepEqual(recipe.method, ["Cook: Simmer gently.", "Cook: Blend until smooth."]);
  assert.deepEqual(recipe.categories, ["Soup", "tomato", "easy"]);
  assert.deepEqual(recipe.explicitDiet, ["VeganDiet"]);
  // The payload passes the app's own import validation.
  assert.equal(validateImportPayload(payload)[0].dietary.vegan, true);
  assert.ok(BOOKMARKLET_CODE.startsWith("javascript:("));
  assert.ok(!/fetch\(|XMLHttpRequest|WebSocket/.test(BOOKMARKLET_CODE));
});

test("bookmarklet falls back to page metadata", () => {
  const doc = {
    title: "Some Recipe | Allrecipes",
    location: { href: "https://www.allrecipes.com/recipe/123/some-recipe" },
    querySelectorAll: () => [],
    querySelector: selector => {
      if (selector.includes("canonical")) {
        return { href: "https://www.allrecipes.com/recipe/123/some-recipe" };
      }
      if (selector.includes("og:image")) {
        return { getAttribute: () => "https://www.allrecipes.com/photo.jpg" };
      }
      return null;
    }
  };
  const [recipe] = bookmarkletMain(doc, {}).recipes;
  assert.equal(recipe.title, "Some Recipe | Allrecipes");
  assert.equal(recipe.image, "https://www.allrecipes.com/photo.jpg");
  assert.deepEqual(recipe.ingredients, []);
});
