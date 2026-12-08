const test = require("node:test");
const assert = require("node:assert/strict");
const { convertIngredient, convertMethodTemperature, isHttpsUrl } = require("../assets/app.js");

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
