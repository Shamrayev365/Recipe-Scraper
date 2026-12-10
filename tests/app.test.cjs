const test = require("node:test");
const assert = require("node:assert/strict");
const {
  convertIngredient, convertMethodTemperature, isHttpsUrl,
  normaliseDataPayload, mergeRecipeBody, validateImportPayload,
  mergeImportedRecipes, sanitiseImportedRecipe, bookmarkletMain, BOOKMARKLET_CODE,
  parseShoppingIngredient, aggregateShoppingList, bringListPayload, bringItemFor, BRING_DEEPLINK_URL,
  canonicaliseIngredientName, ourGroceriesText, ourGroceriesCsv,
  encodeBase64Url, normaliseWorkerUrl, cleanBridgeSettings,
  bringBridgePageUrl, bringBridgeDeeplink, ourGroceriesPayload,
  cleanFavouriteIds, toggleFavouriteId, compareSearchResults, computeLeftovers,
  cleanHouseholdState, householdStateFromLocal, mergeHouseholdState,
  householdStateUrl, householdInviteLink, parseHouseholdInvite,
  householdSyncReady, householdAuthHeaders, DEFAULT_BRIDGE_WORKER_URL,
  candidateTextMatchesName, suggestRecipes, suggestedRecipesForPlan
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

test("shopping aggregation: tins, grams and multipliers total up", () => {
  const items = aggregateShoppingList([
    { title: "Curry", multiplier: 1, ingredients: ["400g tin chickpeas"] },
    { title: "Stew", multiplier: 2, ingredients: ["100g chickpeas"] },
    { title: "Soup", multiplier: 1, ingredients: ["1 can chickpeas (400g)"] },
    { title: "Salad", multiplier: 1, ingredients: ["1 x 400g tin chickpeas, drained"] }
  ]);
  assert.equal(items.length, 1);
  assert.equal(items[0].line, "1.4 kg chickpeas");
  assert.equal(items[0].contributions.length, 4);
  const two = aggregateShoppingList([
    { title: "A", multiplier: 1, ingredients: ["400g tin chickpeas"] },
    { title: "B", multiplier: 1, ingredients: ["200g chickpeas"] }
  ]);
  assert.equal(two[0].line, "600 g chickpeas");
});

test("shopping aggregation: fractions, volume, spoons and counts", () => {
  const items = aggregateShoppingList([
    { title: "A", multiplier: 2, ingredients: [
      "1/2 tsp chilli flakes", "1 1/2 cups plain flour", "250ml oat milk",
      "2 cloves garlic", "1 onion, finely chopped", "2 tbsp olive oil"] },
    { title: "B", multiplier: 1, ingredients: [
      "½ tsp chilli flakes", "500ml oat milk", "3 cloves garlic",
      "2 onions", "1 tbsp olive oil", "half a lemon"] }
  ]);
  const lines = items.map(item => item.line);
  assert.ok(lines.includes("1.5 tsp chilli flake"), lines.join(", "));
  assert.ok(lines.includes("360 g plain flour"), lines.join(", "));
  assert.ok(lines.includes("1 l oat milk"), lines.join(", "));
  assert.ok(lines.includes("7 cloves garlic"), lines.join(", "));
  assert.ok(lines.includes("4 onions"), lines.join(", "));
  assert.ok(lines.includes("5 tbsp olive oil"), lines.join(", "));
  assert.ok(lines.includes("0.5 lemon"), lines.join(", "));
});

test("shopping aggregation: no-quantity grouping and distinct ingredients", () => {
  const items = aggregateShoppingList([
    { title: "A", multiplier: 1, ingredients: [
      "salt to taste", "100g chickpea flour", "400g chopped tomatoes",
      "For the sauce:", "Sauce: 200g chickpeas"] },
    { title: "B", multiplier: 1, ingredients: [
      "salt", "400g tomatoes", "200g chickpeas", "1 red onion", "1 onion"] }
  ], ["500g potatoes", "washing-up liquid"]);
  const lines = items.map(item => item.line);
  assert.ok(lines.includes("salt"), lines.join(", "));
  assert.equal(items.find(item => item.line.startsWith("salt")).contributions.length, 2);
  assert.ok(lines.includes("100 g chickpea flour"), lines.join(", "));
  assert.ok(lines.includes("400 g chickpeas"), lines.join(", "));
  assert.ok(lines.includes("400 g chopped tomatoes"), lines.join(", "));
  assert.ok(lines.includes("400 g tomatoes"), lines.join(", "));
  assert.ok(lines.includes("1 red onion"), lines.join(", "));
  assert.ok(lines.includes("1 onion"), lines.join(", "));
  assert.ok(lines.includes("500 g potatoes"), lines.join(", "));
  assert.ok(lines.includes("washing-up liquid"), lines.join(", "));
  assert.equal(parseShoppingIngredient("For the dressing:"), null);
});

test("Bring payload and deeplink", () => {
  const items = aggregateShoppingList([
    { title: "A", multiplier: 1, ingredients: ["600g chickpeas"] }]);
  assert.deepEqual(bringListPayload(items), {
    schemaVersion: 1, title: "CleanRecipe shopping list",
    items: ["600 g chickpeas"],
    bringItems: [{ name: "Chickpeas", spec: "600 g" }] });
  const mixed = aggregateShoppingList([
    { title: "A", multiplier: 1, ingredients: [
      "400g extra firm tofu", "4 cloves garlic", "salt"] },
    { title: "B", multiplier: 1, ingredients: [
      "198g firm tofu", "5 garlic cloves", "2 onions"] }]);
  assert.deepEqual(mixed.map(bringItemFor), [
    { name: "Tofu", spec: "598 g" },
    { name: "Garlic", spec: "9 cloves" },
    { name: "Onions", spec: "2" },
    { name: "Salt", spec: "" }]);
  assert.ok(BRING_DEEPLINK_URL.startsWith(
    "https://api.getbring.com/rest/bringrecipes/deeplink?url="));
  assert.ok(BRING_DEEPLINK_URL.includes(
    encodeURIComponent("https://shamrayev365.github.io/Recipe-Scraper/data/bring-shopping-list.html")));
});

test("shopping generalisation: screenshot variants merge with notes", () => {
  const items = aggregateShoppingList([
    { title: "Sticky Sesame Tofu", multiplier: 1, ingredients: [
      "400 g extra firm tofu", "60 g soft light brown sugar",
      "100 ml low sodium soy sauce"] },
    { title: "Vegan Spinach Lasagna Roll-Ups", multiplier: 1, ingredients: [
      "198 g firm tofu", "255 g frozen spinach", "120 ml basil",
      "50 g vegan parmesan"] },
    { title: "Truffle & parmesan roast potatoes", multiplier: 1, ingredients: [
      "1.5 kg maris piper or king edward potatoes peeled and cut into 5cm chunk",
      "50 g parmesan or vegetarian hard cheese"] }
  ]);
  const lines = items.map(item => item.line);
  assert.ok(lines.includes("598 g tofu"), lines.join(", "));
  assert.ok(lines.includes("100 g parmesan"), lines.join(", "));
  assert.ok(lines.includes("1.5 kg potatoes"), lines.join(", "));
  assert.ok(lines.includes("60 g brown sugar"), lines.join(", "));
  assert.ok(lines.includes("255 g spinach"), lines.join(", "));
  assert.ok(lines.includes("100 ml soy sauce"), lines.join(", "));
  const tofu = items.find(item => item.line === "598 g tofu");
  assert.deepEqual(tofu.contributions.map(c => c.amountText),
    ["400 g (extra firm tofu)", "198 g (firm tofu)"]);
  assert.deepEqual(tofu.variants, ["extra firm tofu", "firm tofu"]);
  const parmesan = items.find(item => item.line === "100 g parmesan");
  assert.ok(parmesan.contributions[0].amountText.includes("(vegan parmesan)"));
  assert.equal(canonicaliseIngredientName("plant-based butter"), "butter");
  assert.equal(canonicaliseIngredientName("vegetarian hard cheese"), "hard cheese");
  assert.equal(canonicaliseIngredientName("red or white onion"), "red onion");
  assert.equal(canonicaliseIngredientName("baby spinach leaves"), "spinach");
  assert.equal(canonicaliseIngredientName("extra virgin olive oil"), "olive oil");
});

test("shopping generalisation: distinct products stay distinct", () => {
  const items = aggregateShoppingList([
    { title: "A", multiplier: 1, ingredients: [
      "100g silken tofu", "100g firm tofu", "100g chickpea flour",
      "100g chickpeas", "200ml coconut milk", "200ml milk",
      "200ml oat milk", "100g tomato purée", "400g chopped tomatoes",
      "400g tomatoes", "100g icing sugar", "100g caster sugar",
      "100g soft light brown sugar", "200g plain flour",
      "200g self-raising flour", "500g sweet potatoes", "500g new potatoes"] }
  ]);
  const lines = items.map(item => item.line);
  for (const expected of [
    "100 g silken tofu", "100 g tofu", "100 g chickpea flour",
    "100 g chickpeas", "200 ml coconut milk", "200 ml milk",
    "200 ml oat milk", "100 g tomato puree", "400 g chopped tomatoes",
    "400 g tomatoes", "100 g icing sugar", "100 g sugar",
    "100 g brown sugar", "200 g plain flour", "200 g self-raising flour",
    "500 g sweet potatoes", "500 g potatoes"
  ]) {
    assert.ok(lines.includes(expected), `${expected} in ${lines.join(", ")}`);
  }
});

test("shopping generalisation: manual and no-quantity items", () => {
  const items = aggregateShoppingList([
    { title: "A", multiplier: 1, ingredients: ["vegan parmesan", "frozen peas"] }
  ], ["50g parmesan", "200g peas", "extra firm tofu"]);
  const lines = items.map(item => item.line);
  // Quantity-free mentions fold into the quantified item of the same name.
  assert.ok(lines.includes("50 g parmesan"), lines.join(", "));
  assert.ok(!lines.includes("parmesan"), lines.join(", "));
  assert.ok(lines.includes("200 g peas"), lines.join(", "));
  // No quantity anywhere: just the item name, no "as needed" text.
  assert.ok(lines.includes("tofu"), lines.join(", "));
  assert.ok(!lines.some(line => line.includes("as needed")), lines.join(", "));
  const peas = items.find(item => item.line === "200 g peas");
  assert.equal(peas.contributions.length, 2);
  const parmesan = items.find(item => item.line === "50 g parmesan");
  assert.equal(parmesan.contributions.length, 2);
  assert.deepEqual(
    parmesan.contributions.map(c => c.amountText).sort(),
    ["(vegan parmesan)", "50 g"]);
});

test("no-quantity items export name only everywhere", () => {
  const items = aggregateShoppingList([
    { id: "r1", title: "Pasta", multiplier: 1,
      ingredients: ["parmesan", "salt to taste"] },
    { id: "r2", title: "Salad", multiplier: 1,
      ingredients: ["50 g parmesan"] }
  ]);
  assert.deepEqual(items.map(item => item.line), ["50 g parmesan", "salt"]);
  assert.deepEqual(items.map(bringItemFor), [
    { name: "Parmesan", spec: "50 g" },
    { name: "Salt", spec: "" }]);
  assert.deepEqual(bringListPayload(items).items, ["50 g parmesan", "salt"]);
  assert.equal(ourGroceriesText(items), "50 g parmesan\nsalt");
  assert.deepEqual(ourGroceriesPayload(items).items[1],
    { name: "Salt", spec: "" });
  const csv = ourGroceriesCsv(items);
  assert.ok(!csv.includes("as needed"), csv);
  assert.ok(csv.includes('"salt","","Pasta"'), csv);
  // Contributions carry the dish id so the meal plan can link back.
  assert.deepEqual(items[0].contributions.map(c => c.dishId).sort(),
    ["r1", "r2"]);
  assert.equal(items[1].contributions[0].dishId, "r1");
});

test("favourites id cleaning and toggling", () => {
  assert.deepEqual(cleanFavouriteIds(null), []);
  assert.deepEqual(cleanFavouriteIds([" a ", "a", "", 7, "local-abc123"]),
    ["a", "7", "local-abc123"]);
  assert.deepEqual(toggleFavouriteId([], "r1"), ["r1"]);
  assert.deepEqual(toggleFavouriteId(["r1", "local-abc123"], "r1"),
    ["local-abc123"]);
  assert.deepEqual(toggleFavouriteId(["r1"], ""), ["r1"]);
  assert.deepEqual(toggleFavouriteId("junk", "r2"), ["r2"]);
});

test("OurGroceries text and CSV export", () => {
  const items = aggregateShoppingList([
    { title: "Sticky Sesame Tofu", multiplier: 1,
      ingredients: ["400 g extra firm tofu"] },
    { title: "Lasagna", multiplier: 1, ingredients: ["198 g firm tofu"] }
  ]);
  assert.equal(ourGroceriesText(items), "598 g tofu");
  const csv = ourGroceriesCsv(items);
  assert.ok(csv.startsWith('"Item","Category","Note"\n'));
  assert.ok(csv.includes(
    '"598 g tofu","","Sticky Sesame Tofu: 400 g (extra firm tofu); Lasagna: 198 g (firm tofu)"'));
});

test("shopping count-unit inversions merge, distinct units do not", () => {
  const items = aggregateShoppingList([
    { title: "Sticky Sesame Tofu", multiplier: 1, ingredients: [
      "400 g extra firm tofu", "4 cloves garlic", "2 tbsp water"] },
    { title: "Marry Me Tofu", multiplier: 1, ingredients: [
      "450 g extra firm tofu", "3 cloves garlic", "100 g silken tofu",
      "4 sprigs thyme", "1 head garlic"] },
    { title: "Vegan Spinach Lasagna Roll-Ups", multiplier: 1, ingredients: [
      "198 g firm tofu", "2 garlic cloves", "2 thyme sprigs",
      "12 lasagna sheets", "2 celery sticks", "2 bay leaves"] }
  ], ["3 lasagna sheets", "1 stick celery", "2 whole cloves"]);
  const lines = items.map(item => item.line);
  assert.ok(lines.includes("1.05 kg tofu"), lines.join(", ")); // 850 + 198 g
  assert.ok(lines.includes("100 g silken tofu"), lines.join(", "));
  assert.ok(lines.includes("9 cloves garlic"), lines.join(", "));
  assert.ok(lines.includes("1 head garlic"), lines.join(", "));
  assert.ok(lines.includes("6 sprigs thyme"), lines.join(", "));
  assert.ok(lines.includes("15 sheets lasagna"), lines.join(", "));
  assert.ok(lines.includes("3 sticks celery"), lines.join(", "));
  assert.ok(lines.includes("2 bay leaves"), lines.join(", "));
  assert.ok(lines.includes("2 whole cloves"), lines.join(", "));
  assert.ok(!lines.some(line => /\bwater\b/.test(line)), lines.join(", "));
  const garlic = items.find(item => item.line === "9 cloves garlic");
  assert.equal(garlic.contributions.length, 3);
});

test("shopping list excludes water and ice but not flavoured waters", () => {
  for (const line of ["2 tbsp water", "500ml boiling water", "cold water",
    "1 litre hot water for noodles", "ice", "6 ice cubes", "water"]) {
    assert.equal(parseShoppingIngredient(line), null, line);
  }
  const items = aggregateShoppingList([
    { title: "A", multiplier: 1, ingredients: [
      "200ml coconut water", "1 tbsp rose water", "100g water chestnuts",
      "2 tbsp water"] }
  ], ["water"]);
  const lines = items.map(item => item.line);
  assert.ok(lines.includes("200 ml coconut water"), lines.join(", "));
  assert.ok(lines.includes("1 tbsp rose water"), lines.join(", "));
  assert.ok(lines.includes("100 g water chestnut"), lines.join(", "));
  assert.equal(lines.length, 3);
});

test("bridge worker URL and settings cleaning", () => {
  assert.equal(normaliseWorkerUrl(" https://bridge.example.workers.dev/ "),
    "https://bridge.example.workers.dev");
  assert.equal(normaliseWorkerUrl("http://bridge.example.workers.dev"), "");
  assert.equal(normaliseWorkerUrl("not a url"), "");
  assert.deepEqual(cleanBridgeSettings(
    { workerUrl: "https://x.workers.dev/", key: "  abc  " }),
    { workerUrl: "https://x.workers.dev", key: "abc", householdId: "",
      householdToken: "", syncEnabled: false });
  assert.deepEqual(cleanBridgeSettings(null),
    { workerUrl: "", key: "", householdId: "", householdToken: "",
      syncEnabled: false });
  assert.equal(cleanBridgeSettings({ syncEnabled: true }).syncEnabled, true);
});

test("bring bridge encoding and deeplink", () => {
  const items = [{ line: "598 g tofu" }, { line: "9 cloves garlic — crème" }];
  const pageUrl = bringBridgePageUrl("https://bridge.example.workers.dev/", items);
  assert.ok(pageUrl.startsWith("https://bridge.example.workers.dev/bring/"));
  const encoded = pageUrl.split("/bring/")[1];
  assert.ok(!/[+/=]/.test(encoded));
  const decoded = JSON.parse(
    Buffer.from(encoded, "base64url").toString("utf8"));
  assert.deepEqual(decoded, {
    title: "CleanRecipe shopping list",
    items: ["598 g tofu", "9 cloves garlic — crème"]
  });
  const deeplink = bringBridgeDeeplink("https://bridge.example.workers.dev", items);
  assert.ok(deeplink.startsWith(
    "https://api.getbring.com/rest/bringrecipes/deeplink?url="));
  assert.ok(deeplink.endsWith("&source=web"));
  assert.equal(decodeURIComponent(
    deeplink.split("url=")[1].split("&")[0]), pageUrl);
  assert.equal(bringBridgeDeeplink("", items), "");
  assert.equal(encodeBase64Url("✓"), "4pyT");
});

test("ourgroceries payload uses structured name and spec", () => {
  const items = aggregateShoppingList([
    { title: "A", multiplier: 1, ingredients: ["400g extra firm tofu"] },
    { title: "B", multiplier: 1, ingredients: ["198g firm tofu", "salt"] }
  ], []);
  assert.deepEqual(ourGroceriesPayload(items), { items: [
    { name: "Tofu", spec: "598 g" },
    { name: "Salt", spec: "" }
  ] });
});

test("leftovers: part-used packs and whole items, staples excluded", () => {
  const items = aggregateShoppingList([
    { id: "p1", title: "Plan", multiplier: 1, ingredients: [
      "200g firm tofu", "80g spinach", "200g chickpeas",
      "200ml coconut milk", "half a lemon", "1 onion",
      "400g chopped tomatoes", "500g plain flour", "2 tbsp olive oil",
      "1 tsp cumin", "100g silken tofu", "50g vegan parmesan",
      "600g tofu"] }
  ]);
  const entries = computeLeftovers(items);
  const byName = Object.fromEntries(entries.map(e => [e.name, e]));
  // 200 + 600 g tofu = two 400 g blocks exactly: no leftover.
  assert.equal(byName.tofu.isLeftover, false);
  assert.equal(byName.spinach.leftoverAmount, 120);
  assert.equal(byName.chickpea.leftoverAmount, 200);
  assert.equal(byName["coconut milk"].leftoverAmount, 200);
  assert.equal(byName.lemon.leftoverAmount, 0.5);
  assert.equal(byName.onion.isLeftover, false); // whole onion used
  assert.equal(byName["chopped tomato"].isLeftover, false); // whole tin
  assert.equal(byName["silken tofu"].leftoverAmount, 200);
  assert.equal(byName.parmesan.leftoverAmount, 150);
  assert.ok(!byName["plain flour"], "flour is a staple");
  assert.ok(!byName["olive oil"], "oil is a staple");
  assert.ok(!byName.cumin, "spices are staples");
  const partBlock = computeLeftovers(aggregateShoppingList([
    { title: "A", multiplier: 1, ingredients: ["200g extra firm tofu"] }]));
  assert.equal(partBlock[0].name, "tofu");
  assert.equal(partBlock[0].leftoverAmount, 200);
  const bunch = computeLeftovers(aggregateShoppingList([
    { title: "A", multiplier: 1, ingredients: ["1/2 bunch coriander"] }]));
  assert.equal(bunch[0].leftoverAmount, 0.5);
});

test("suggestions: ranking, favourite tiebreak and exclusions", () => {
  const dishes = [{ id: "planned", title: "Planned", multiplier: 1,
    url: "https://example.com/planned",
    ingredients: ["200g firm tofu", "80g spinach", "half a lemon"] }];
  const recipes = [
    { id: "planned", title: "Planned again",
      ingredientText: "200 g tofu 100 g spinach",
      extractionStatus: "extracted" },
    { id: "same-url", title: "Same URL",
      url: "https://example.com/planned",
      ingredientText: "200 g tofu", extractionStatus: "extracted" },
    { id: "both", title: "Tofu and spinach",
      ingredientText: "200 g tofu 100 g spinach 1 onion",
      extractionStatus: "extracted", dietary: { vegan: true } },
    { id: "one", title: "Just tofu",
      ingredientText: "200 g tofu", extractionStatus: "extracted",
      dietary: { vegan: true } },
    { id: "silken", title: "Silken only",
      ingredientText: "300 g silken tofu", extractionStatus: "extracted" },
    { id: "meta", title: "Metadata tofu",
      ingredientText: "200 g tofu", extractionStatus: "metadata" },
    { id: "empty", title: "No ingredients", extractionStatus: "partial" },
    { id: "meaty", title: "Tofu but not vegan",
      ingredientText: "200 g tofu 100 g spinach",
      extractionStatus: "extracted", dietary: { vegan: false } }
  ];
  const { suggestions } = suggestedRecipesForPlan(recipes, dishes, [], {
    diets: ["vegan"]
  });
  assert.deepEqual(suggestions.map(s => s.recipe.id), ["both", "one"]);
  assert.ok(suggestions[0].reason.includes("leftover spinach (~120 g)"),
    suggestions[0].reason);
  assert.ok(suggestions[0].reason.includes("tofu (~200 g)"),
    suggestions[0].reason);
  // Equal scores: favourite wins the tiebreak.
  const tied = [
    { id: "a-plain", title: "A plain", ingredientText: "200 g tofu",
      extractionStatus: "extracted" },
    { id: "z-fav", title: "Z favourite", ingredientText: "200 g tofu",
      extractionStatus: "extracted" }
  ];
  const ranked = suggestedRecipesForPlan(tied, dishes, [], {
    favouriteIds: ["z-fav"]
  }).suggestions;
  assert.deepEqual(ranked.map(s => s.recipe.id), ["z-fav", "a-plain"]);
  assert.equal(ranked[0].score, ranked[1].score);
  assert.equal(ranked[0].favourite, true);
});

test("suggestions: candidate quantities and name matching", () => {
  const dishes = [{ id: "p", title: "Plan", multiplier: 1,
    ingredients: ["80g spinach", "50g vegan parmesan"] }];
  const recipes = [
    { id: "uses-all", title: "Uses all spinach",
      ingredients: ["120g spinach", "30g parmesan"],
      extractionStatus: "extracted" },
    { id: "uses-little", title: "Uses little spinach",
      ingredients: ["10g spinach", "30g parmesan"],
      extractionStatus: "extracted" },
    { id: "index-only", title: "Index only",
      ingredientText: "spinach parmesan cheese",
      extractionStatus: "extracted" }
  ];
  const { suggestions } = suggestedRecipesForPlan(recipes, dishes, []);
  assert.equal(suggestions[0].recipe.id, "uses-all");
  assert.ok(suggestions.findIndex(s => s.recipe.id === "uses-all") <
    suggestions.findIndex(s => s.recipe.id === "uses-little"));
  assert.ok(suggestions.some(s => s.recipe.id === "index-only"));
  // Misleading phrases do not match plainer names.
  assert.equal(candidateTextMatchesName("300 g silken tofu", "tofu"), false);
  assert.equal(candidateTextMatchesName("200 g firm tofu", "tofu"), true);
  assert.equal(candidateTextMatchesName("400 ml coconut milk", "milk"), false);
  assert.equal(candidateTextMatchesName("400 g chopped tomatoes", "tomato"), false);
  assert.equal(candidateTextMatchesName("2 spring onions", "onion"), false);
  assert.equal(candidateTextMatchesName("1 tsp black pepper", "pepper"), false);
  assert.equal(candidateTextMatchesName("1 red pepper", "pepper"), true);
  assert.equal(candidateTextMatchesName("50 g vegan parmesan", "parmesan"), true);
  // Empty plan: no entries, no suggestions.
  assert.deepEqual(suggestRecipes(recipes, []), []);
  assert.deepEqual(
    suggestedRecipesForPlan(recipes, [], []).suggestions, []);
});

test("metadata-only results demoted but visible", () => {
  const recipes = [
    { id: "meta", title: "Aardvark soup", extractionStatus: "metadata", publishedAt: "2026-01-01" },
    { id: "full", title: "Zebra soup", extractionStatus: "extracted", publishedAt: "2020-01-01" },
    { id: "part", title: "Middle soup", extractionStatus: "partial", publishedAt: "2021-01-01" }
  ];
  const relevance = () => 0;
  for (const sort of ["relevance", "title", "newest"]) {
    const ranked = [...recipes].sort((a,b)=>compareSearchResults(a,b,sort,[],relevance));
    assert.equal(ranked[ranked.length-1].id, "meta", sort);
    assert.equal(ranked.length, 3);
  }
});

test("household sync state cleaning and last-write-wins merge", () => {
  const local = householdStateFromLocal(
    { dishes: [{ id: "r1", title: "Soup", sourceName: "BBC",
        url: "https://example.com/soup", multiplier: 1,
        ingredients: ["1 onion"] }],
      manual: ["milk"], excluded: ["salt"] },
    ["r1"], 1000);
  assert.equal(local.version, 1);
  assert.deepEqual(local.manualItems, ["milk"]);
  assert.deepEqual(local.excluded, ["salt"]);
  assert.deepEqual(local.favourites, ["r1"]);

  const newer = { ...local, updatedAt: 2000, favourites: ["r2"],
    mealPlan: { dishes: [], manual: ["bread"], excluded: [] } };
  const winner = mergeHouseholdState(local, newer);
  assert.equal(winner.updatedAt, 2000);
  assert.deepEqual(winner.mealPlan.manual, ["bread"]);
  assert.deepEqual(winner.favourites, ["r2"]);
  // Older or missing remote never overwrites local.
  assert.equal(mergeHouseholdState(newer, local).updatedAt, 2000);
  assert.equal(mergeHouseholdState(local, null).updatedAt, 1000);
  // Untrusted remote fields are sanitised.
  const cleaned = cleanHouseholdState({ updatedAt: 5,
    mealPlan: { dishes: [{ title: "<b>X</b>", url: "javascript:alert(1)",
      ingredients: ["1 egg"] }], manual: [], excluded: [] } });
  assert.equal(cleaned.mealPlan.dishes[0].title, "X");
  assert.equal(cleaned.mealPlan.dishes[0].url, "");
});

test("household invite link round trip", () => {
  const link = householdInviteLink(
    "https://shamrayev365.github.io/Recipe-Scraper/",
    { workerUrl: "https://bridge.example.workers.dev", key: "s3cret key" });
  assert.ok(link.startsWith(
    "https://shamrayev365.github.io/Recipe-Scraper/#/settings?"));
  const parsed = parseHouseholdInvite(link.slice(link.indexOf("#")));
  assert.deepEqual(parsed, {
    workerUrl: "https://bridge.example.workers.dev",
    key: "s3cret key", householdId: "", householdToken: "",
    syncEnabled: true
  });
  assert.equal(householdInviteLink("https://x.example/", {}), "");
  assert.equal(parseHouseholdInvite("#/meal-plan"), null);
  assert.equal(parseHouseholdInvite("#/settings?bridge=http://x&key=y"), null);
  assert.equal(householdStateUrl("https://bridge.example.workers.dev/"),
    "https://bridge.example.workers.dev/household/state");
  assert.equal(householdStateUrl(""), "");
});

test("created-household invite link round trip, legacy key not leaked", () => {
  const settings = {
    workerUrl: DEFAULT_BRIDGE_WORKER_URL,
    key: "legacy-secret",
    householdId: "AbCdEfGhIjKlMnOpQrStUv",
    householdToken: "tok-en_123",
    syncEnabled: true
  };
  const link = householdInviteLink(
    "https://shamrayev365.github.io/Recipe-Scraper/", settings);
  assert.ok(!link.includes("legacy-secret"));
  assert.ok(!link.includes("key="));
  const parsed = parseHouseholdInvite(link.slice(link.indexOf("#")));
  assert.deepEqual(parsed, { ...settings, key: "" });
  assert.ok(householdSyncReady(parsed));
  assert.deepEqual(householdAuthHeaders(parsed), {
    "x-household-id": settings.householdId,
    "x-household-token": settings.householdToken
  });
  // Legacy settings still sync with the old header and old link format.
  const legacy = { workerUrl: "https://bridge.example.workers.dev",
    key: "s3cret", syncEnabled: true };
  assert.ok(householdSyncReady(legacy));
  assert.deepEqual(householdAuthHeaders(legacy),
    { "x-cleanrecipe-key": "s3cret" });
  assert.ok(!householdSyncReady({ ...legacy, syncEnabled: false }));
  assert.ok(!householdSyncReady(
    { workerUrl: DEFAULT_BRIDGE_WORKER_URL, syncEnabled: true }));
  // Malformed household ids are dropped by cleaning.
  assert.equal(cleanBridgeSettings(
    { householdId: "../bad", householdToken: "x" }).householdId, "");
});
