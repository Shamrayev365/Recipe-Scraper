import { test } from "node:test";
import assert from "node:assert/strict";
import {
  handleRequest, decodeBringPayload, renderBringPage, keysMatch,
  validateOurGroceriesItems, categoryForItem
} from "../worker/cleanrecipe-bridge.js";

function encode(payload) {
  return Buffer.from(JSON.stringify(payload), "utf8")
    .toString("base64url");
}

test("health endpoint", async () => {
  const response = await handleRequest(
    new Request("https://bridge.example/"), {});
  assert.equal(response.status, 200);
  assert.match(await response.text(), /CleanRecipe bridge OK/);
});

test("bring page renders escaped JSON-LD", async () => {
  const encoded = encode({
    title: "List <script>alert(1)</script>",
    items: ["598 g tofu", "9 cloves garlic </script><b>x</b>"]
  });
  const response = await handleRequest(
    new Request(`https://bridge.example/bring/${encoded}`), {});
  assert.equal(response.status, 200);
  assert.match(response.headers.get("x-robots-tag"), /noindex/);
  const html = await response.text();
  assert.match(html, /application\/ld\+json/);
  assert.match(html, /"recipeIngredient":\["598 g tofu"/);
  assert.ok(!html.includes("</script><b>"));
  assert.ok(!html.includes("<title>List <script>"));
});

test("bring payload validation and limits", () => {
  assert.throws(() => decodeBringPayload("not!base64"));
  assert.throws(() => decodeBringPayload(encode({ items: [] })));
  const many = decodeBringPayload(encode({
    items: Array.from({ length: 500 }, (_, i) => `item ${i}`)
  }));
  assert.equal(many.items.length, 200);
  const page = renderBringPage({ title: "T", items: ["a & b"] });
  assert.match(page, /a &amp; b/);
});

test("key comparison", () => {
  assert.ok(keysMatch("secret-key", "secret-key"));
  assert.ok(!keysMatch("secret-key", "secret-kez"));
  assert.ok(!keysMatch("", "secret-key"));
  assert.ok(!keysMatch("secret-key", ""));
});

test("ourgroceries item validation", () => {
  assert.deepEqual(
    validateOurGroceriesItems({ items: [
      { name: " Tofu ", spec: "598 g" }, { name: "" }, { spec: "x" }
    ] }),
    [{ name: "Tofu", spec: "598 g", category: "" }]);
  assert.throws(() => validateOurGroceriesItems({ items: [] }));
  assert.equal(categoryForItem("potatoes"), "Produce");
  assert.equal(categoryForItem("sourdough bread"), "Bakery");
  assert.equal(categoryForItem("unobtainium"), null);
});

function mockOurGroceriesFetch(calls) {
  return async (url, options = {}) => {
    const body = options.body ? String(options.body) : "";
    calls.push({ url: String(url), method: options.method || "GET", body,
      headers: options.headers || {} });
    if (String(url).endsWith("/sign-in")) {
      return new Response("", { status: 302, headers: {
        "set-cookie": "ourgroceries-auth=session123; Path=/; HttpOnly"
      } });
    }
    if ((options.method || "GET") === "GET") {
      return new Response(
        '<script>g_teamId = "team42";\n' +
        'g_staticMetalist = [{"id":"catlist","listType":"CATEGORY"}];' +
        "</script>", { status: 200 });
    }
    const payload = JSON.parse(body);
    if (payload.command === "getLists") {
      return Response.json({ lists: [
        { id: "list1", name: "Groceries", listType: "SHOPPING" },
        { id: "list2", name: "Recipes", listType: "RECIPES" }
      ] });
    }
    if (payload.command === "getList") {
      return Response.json({ list: { items: [
        { id: "produce-id", value: "Produce" },
        { id: "pantry-id", value: "Pantry" }
      ] } });
    }
    if (payload.command === "getItemCategory") {
      // Guess only for tofu; potatoes fall back to keyword mapping.
      return Response.json(payload.itemName === "Tofu"
        ? { categoryId: "pantry-id" } : {});
    }
    if (payload.command === "insertItems") {
      return Response.json({ ok: true });
    }
    return Response.json({});
  };
}

const ENV = {
  CLEANRECIPE_KEY: "test-key",
  OUR_GROCERIES_EMAIL: "james@example.com",
  OUR_GROCERIES_PASSWORD: "hunter2"
};

test("ourgroceries send adds categorised items", async () => {
  const calls = [];
  const response = await handleRequest(new Request(
    "https://bridge.example/ourgroceries", {
      method: "POST",
      headers: { "content-type": "application/json",
        "x-cleanrecipe-key": "test-key",
        origin: "https://shamrayev365.github.io" },
      body: JSON.stringify({ items: [
        { name: "Tofu", spec: "598 g" },
        { name: "Potatoes", spec: "1.5 kg" }
      ] })
    }), ENV, mockOurGroceriesFetch(calls));
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("access-control-allow-origin"),
    "https://shamrayev365.github.io");
  assert.deepEqual(await response.json(), { added: 2, list: "Groceries" });

  const signIn = calls.find(call => call.url.endsWith("/sign-in"));
  assert.match(signIn.body, /emailAddress=james%40example\.com/);
  assert.match(signIn.body, /action=sign-in/);
  const insert = calls.map(call => {
    try { return JSON.parse(call.body); } catch { return null; }
  }).find(payload => payload && payload.command === "insertItems");
  assert.equal(insert.teamId, "team42");
  assert.deepEqual(insert.items, [
    { listId: "list1", value: "Tofu (598 g)",
      categoryId: "pantry-id", note: "598 g" },
    { listId: "list1", value: "Potatoes (1.5 kg)",
      categoryId: "produce-id", note: "1.5 kg" }
  ]);
});

test("ourgroceries rejects bad key and bad body", async () => {
  const badKey = await handleRequest(new Request(
    "https://bridge.example/ourgroceries", {
      method: "POST", headers: { "x-cleanrecipe-key": "wrong" },
      body: JSON.stringify({ items: [{ name: "Tofu" }] })
    }), ENV, mockOurGroceriesFetch([]));
  assert.equal(badKey.status, 401);

  const badBody = await handleRequest(new Request(
    "https://bridge.example/ourgroceries", {
      method: "POST", headers: { "x-cleanrecipe-key": "test-key" },
      body: JSON.stringify({ items: [] })
    }), ENV, mockOurGroceriesFetch([]));
  assert.equal(badBody.status, 400);
});

test("ourgroceries login failure is sanitised", async () => {
  const failingFetch = async () => new Response("nope", { status: 200 });
  const response = await handleRequest(new Request(
    "https://bridge.example/ourgroceries", {
      method: "POST", headers: { "x-cleanrecipe-key": "test-key" },
      body: JSON.stringify({ items: [{ name: "Tofu" }] })
    }), ENV, failingFetch);
  assert.equal(response.status, 502);
  const text = await response.text();
  assert.match(text, /sign-in failed/);
  assert.ok(!text.includes("hunter2"));
});

import { validateHouseholdState } from "../worker/cleanrecipe-bridge.js";

function mockKv() {
  const store = new Map();
  return {
    store,
    async get(key) { return store.has(key) ? store.get(key) : null; },
    async put(key, value) { store.set(key, value); }
  };
}

const HOUSEHOLD_STATE = {
  version: 1,
  updatedAt: 1000,
  mealPlan: {
    dishes: [{ id: "r1", title: "Tofu <b>stir fry</b>",
      sourceName: "BBC Good Food", url: "https://example.com/tofu",
      multiplier: 2, ingredients: ["400g tofu", "2 garlic cloves"] },
      { title: "No ingredients", ingredients: [] }],
    manual: ["500g potatoes"],
    excluded: ["tofu"]
  },
  favourites: ["r1", "r1", "r2"]
};

test("household state validation caps and mirrors fields", () => {
  const state = validateHouseholdState(HOUSEHOLD_STATE);
  assert.equal(state.version, 1);
  assert.equal(state.updatedAt, 1000);
  assert.equal(state.mealPlan.dishes.length, 1);
  assert.equal(state.mealPlan.dishes[0].title, "Tofu stir fry");
  assert.deepEqual(state.manualItems, ["500g potatoes"]);
  assert.deepEqual(state.excluded, ["tofu"]);
  assert.deepEqual(state.favourites, ["r1", "r2"]);
  // Top-level manualItems/got aliases are accepted.
  const alias = validateHouseholdState(
    { updatedAt: "2026-12-10T00:00:00Z", manualItems: ["milk"],
      got: ["salt"] });
  assert.deepEqual(alias.mealPlan.manual, ["milk"]);
  assert.deepEqual(alias.mealPlan.excluded, ["salt"]);
  assert.ok(alias.updatedAt > 0);
  assert.throws(() => validateHouseholdState(null));
  assert.throws(() => validateHouseholdState([1, 2]));
});

test("household state requires KV binding and key", async () => {
  const noKv = await handleRequest(new Request(
    "https://bridge.example/household/state",
    { headers: { "x-cleanrecipe-key": "test-key" } }), ENV);
  assert.equal(noKv.status, 501);
  assert.match((await noKv.json()).error, /HOUSEHOLD_KV/);

  const env = { ...ENV, HOUSEHOLD_KV: mockKv() };
  const badKey = await handleRequest(new Request(
    "https://bridge.example/household/state",
    { headers: { "x-cleanrecipe-key": "wrong" } }), env);
  assert.equal(badKey.status, 401);

  const noSecret = await handleRequest(new Request(
    "https://bridge.example/household/state",
    { headers: { "x-cleanrecipe-key": "anything" } }),
    { HOUSEHOLD_KV: mockKv() });
  assert.equal(noSecret.status, 501);
  assert.match((await noSecret.json()).error, /CLEANRECIPE_KEY/);
});

test("household state put/get round trip and last-write-wins", async () => {
  const env = { ...ENV, HOUSEHOLD_KV: mockKv() };
  const headers = { "content-type": "application/json",
    "x-cleanrecipe-key": "test-key",
    origin: "https://shamrayev365.github.io" };

  const empty = await handleRequest(new Request(
    "https://bridge.example/household/state", { headers }), env);
  assert.equal(empty.status, 200);
  assert.deepEqual(await empty.json(), { state: null });
  assert.equal(empty.headers.get("access-control-allow-origin"),
    "https://shamrayev365.github.io");

  const put = await handleRequest(new Request(
    "https://bridge.example/household/state",
    { method: "PUT", headers, body: JSON.stringify(HOUSEHOLD_STATE) }),
    env);
  assert.equal(put.status, 200);
  assert.deepEqual(await put.json(), { ok: true, updatedAt: 1000 });

  const got = await handleRequest(new Request(
    "https://bridge.example/household/state", { headers }), env);
  const { state } = await got.json();
  assert.equal(state.mealPlan.dishes[0].title, "Tofu stir fry");
  assert.deepEqual(state.favourites, ["r1", "r2"]);

  // A stale device must not clobber the newer shared state.
  const stale = await handleRequest(new Request(
    "https://bridge.example/household/state",
    { method: "PUT", headers,
      body: JSON.stringify({ ...HOUSEHOLD_STATE, updatedAt: 500,
        mealPlan: { dishes: [], manual: [], excluded: [] } }) }), env);
  assert.equal(stale.status, 409);
  assert.equal((await stale.json()).state.updatedAt, 1000);

  const badBody = await handleRequest(new Request(
    "https://bridge.example/household/state",
    { method: "PUT", headers, body: "not json" }), env);
  assert.equal(badBody.status, 400);
});
