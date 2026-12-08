const test = require("node:test");
const assert = require("node:assert/strict");
const {
  convertIngredient, convertMethodTemperature, isHttpsUrl,
  normaliseDataPayload, mergeRecipeBody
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
