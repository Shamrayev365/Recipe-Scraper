// CleanRecipe bridge Worker (single file, no build step).
//
// Three jobs:
//  1. GET /bring/<base64url JSON {title, items:[strings]}>
//     Renders a schema.org Recipe page so Bring's import deeplink can
//     fetch it. Stateless: the list lives only in the URL.
//  2. POST /ourgroceries  (header X-CleanRecipe-Key)
//     Adds items to OurGroceries via its unofficial web API, using the
//     account credentials stored as Worker secrets.
//  3. Household sharing (meal plan / shopping list / favourites in
//     HOUSEHOLD_KV, last write wins by updatedAt):
//       - Legacy household: GET/PUT /household/state with header
//         X-CleanRecipe-Key matching CLEANRECIPE_KEY, stored under
//         the original KV key. Unchanged for the original family.
//       - New families: POST /household/create mints a household id
//         + random token (only its SHA-256 hash is stored); state
//         calls then send X-Household-Id + X-Household-Token and are
//         isolated per household. POST /household/rotate replaces
//         the token; DELETE /household removes meta + state.
//
// Secrets (wrangler secret put ...):
//   CLEANRECIPE_KEY, OUR_GROCERIES_EMAIL, OUR_GROCERIES_PASSWORD
// Optional: HOUSEHOLD_TOKEN (alternative household key; defaults to
//   CLEANRECIPE_KEY), OUR_GROCERIES_LIST_NAME, ALLOWED_ORIGIN
// KV binding: HOUSEHOLD_KV (household sync only)

const MAX_ITEMS = 200;
const MAX_ITEM_LENGTH = 300;
const MAX_TITLE_LENGTH = 200;
const MAX_ENCODED_LENGTH = 30000;
const MAX_BODY_BYTES = 65536;
const MAX_HOUSEHOLD_BODY_BYTES = 262144;
const HOUSEHOLD_KV_KEY = "household-state-v1";
const HOUSEHOLD_ID_PATTERN = /^[A-Za-z0-9_-]{16,64}$/;
const CREATE_LIMIT_PER_HOUR = 5;
const OG_BASE = "https://www.ourgroceries.com";
const DEFAULT_ORIGIN = "https://shamrayev365.github.io";

// Keyword aisle mapping, used only when OurGroceries' own category
// guess returns nothing. Names are matched loosely against the
// account's actual category names.
const CATEGORY_KEYWORDS = [
  ["Produce", /\b(potatoes?|onions?|garlic|tomatoes?|spinach|kale|lettuce|cucumber|pepper|carrot|broccoli|cauliflower|courgette|aubergine|mushroom|leek|celery|ginger|lemon|lime|apple|banana|orange|herb|basil|coriander|parsley|mint|avocado|spring onion|chilli|chili|squash|beetroot|cabbage|peas?|sweetcorn|fruit|vegetable|salad|rocket|fennel|asparagus|green bean|mangetout|pak choi|chard)\b/i],
  ["Bakery", /\b(bread|rolls?|bagels?|wraps?|tortillas?|pitta|pita|buns?|croissants?|muffins?|crumpets?|naan|flatbread|baguette|sourdough)\b/i],
  ["Dairy", /\b(milk|cheese|yoghurt|yogurt|butter|cream|parmesan|mozzarella|cheddar|feta|halloumi|mascarpone|ricotta|creme fraiche|crème fraîche)\b/i],
  ["Frozen", /\b(frozen|ice cream|sorbet)\b/i],
  ["Beverages", /\b(juice|coffee|tea|wine|beer|cola|lemonade|squash drink|oat milk|soy milk|almond milk|coconut milk drink)\b/i],
  ["Pantry", /\b(flour|sugar|rice|pasta|noodles?|lentils?|chickpeas?|beans?|tinned|canned|tomato puree|tomato purée|passata|oil|vinegar|soy sauce|spice|cumin|paprika|turmeric|cinnamon|curry|salt|pepper flakes|stock|oats?|quinoa|couscous|bulgur|nuts?|seeds?|peanut butter|tahini|honey|syrup|chocolate|cocoa|baking|yeast|tofu|tempeh|seitan)\b/i],
  ["Household", /\b(washing|detergent|toilet|kitchen roll|foil|cling|bin bags?|cleaner|bleach|sponges?|soap|shampoo|toothpaste)\b/i]
];

export function categoryForItem(name) {
  for (const [category, pattern] of CATEGORY_KEYWORDS) {
    if (pattern.test(name)) return category;
  }
  return null;
}

export function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, ch => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[ch]));
}

export function decodeBringPayload(encoded) {
  if (!encoded || encoded.length > MAX_ENCODED_LENGTH) {
    throw new Error("payload too large");
  }
  if (!/^[A-Za-z0-9_-]+$/.test(encoded)) throw new Error("bad encoding");
  const base64 = encoded.replace(/-/g, "+").replace(/_/g, "/");
  const padded = base64 + "=".repeat((4 - base64.length % 4) % 4);
  const binary = atob(padded);
  const bytes = Uint8Array.from(binary, ch => ch.charCodeAt(0));
  const parsed = JSON.parse(new TextDecoder().decode(bytes));
  if (!parsed || typeof parsed !== "object" || !Array.isArray(parsed.items)) {
    throw new Error("bad payload");
  }
  const items = parsed.items
    .filter(item => typeof item === "string")
    .map(item => item.trim().slice(0, MAX_ITEM_LENGTH))
    .filter(Boolean)
    .slice(0, MAX_ITEMS);
  if (!items.length) throw new Error("no items");
  const title = (typeof parsed.title === "string" && parsed.title.trim()
    ? parsed.title.trim() : "CleanRecipe shopping list")
    .slice(0, MAX_TITLE_LENGTH);
  return { title, items };
}

export function renderBringPage({ title, items }) {
  const jsonLd = JSON.stringify({
    "@context": "https://schema.org",
    "@type": "Recipe",
    name: title,
    recipeIngredient: items
  }).replace(/</g, "\\u003c");
  const listItems = items.map(item => `<li>${escapeHtml(item)}</li>`).join("");
  return "<!DOCTYPE html>\n<html lang=\"en-GB\">\n<head>\n" +
    "<meta charset=\"utf-8\">\n" +
    "<meta name=\"robots\" content=\"noindex, nofollow\">\n" +
    `<title>${escapeHtml(title)}</title>\n` +
    `<script type="application/ld+json">${jsonLd}</script>\n` +
    "</head>\n<body>\n" +
    `<h1>${escapeHtml(title)}</h1>\n<ul>${listItems}</ul>\n` +
    "</body>\n</html>\n";
}

// Constant-time-ish comparison for the shared key.
export function keysMatch(provided, expected) {
  if (!provided || !expected) return false;
  const a = new TextEncoder().encode(String(provided));
  const b = new TextEncoder().encode(String(expected));
  let diff = a.length ^ b.length;
  const length = Math.max(a.length, b.length);
  for (let i = 0; i < length; i += 1) {
    diff |= (a[i] || 0) ^ (b[i] || 0);
  }
  return diff === 0;
}

export function validateOurGroceriesItems(body) {
  if (!body || typeof body !== "object" || !Array.isArray(body.items)) {
    throw new Error("items array required");
  }
  const items = body.items.slice(0, MAX_ITEMS).map(entry => {
    if (!entry || typeof entry.name !== "string") return null;
    const name = entry.name.trim().slice(0, MAX_ITEM_LENGTH);
    if (!name) return null;
    const spec = typeof entry.spec === "string"
      ? entry.spec.trim().slice(0, 100) : "";
    const category = typeof entry.category === "string"
      ? entry.category.trim().slice(0, 80) : "";
    return { name, spec, category };
  }).filter(Boolean);
  if (!items.length) throw new Error("no valid items");
  return items;
}

// --- Household shared state ------------------------------------------
// One household = one shared key = one state document.  Everything is
// whitelisted, length-capped and count-capped before it reaches KV,
// mirroring the caps the app applies to its local meal plan.

function cleanStateText(value, limit) {
  if (value === null || value === undefined) return "";
  return String(value).replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ").trim().slice(0, limit).trim();
}

function cleanStateList(value, maxCount, maxLength) {
  if (!Array.isArray(value)) return [];
  return value.slice(0, maxCount)
    .map(entry => cleanStateText(entry, maxLength)).filter(Boolean);
}

function cleanStateDish(dish) {
  if (!dish || typeof dish !== "object") return null;
  const title = cleanStateText(dish.title, 300);
  const ingredients = cleanStateList(dish.ingredients, 200, 500);
  if (!title || !ingredients.length) return null;
  let url = "";
  try {
    const parsed = new URL(String(dish.url || ""));
    if (parsed.protocol === "https:") url = parsed.toString();
  } catch (_error) { /* url is optional */ }
  const multiplier = Number(dish.multiplier);
  return {
    id: cleanStateText(dish.id, 100),
    title,
    sourceName: cleanStateText(dish.sourceName, 120),
    url,
    multiplier: Number.isFinite(multiplier)
      ? Math.min(20, Math.max(0.1, multiplier)) : 1,
    ingredients
  };
}

export function validateHouseholdState(body) {
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    throw new Error("state object required");
  }
  const plan = body.mealPlan && typeof body.mealPlan === "object"
    ? body.mealPlan : {};
  const dishes = (Array.isArray(plan.dishes) ? plan.dishes : [])
    .slice(0, 50).map(cleanStateDish).filter(Boolean);
  // manualItems / excluded (or got) may be top-level or inside mealPlan.
  const manual = cleanStateList(
    Array.isArray(plan.manual) ? plan.manual : body.manualItems, 100, 200);
  const excluded = cleanStateList(
    Array.isArray(plan.excluded) ? plan.excluded
      : (Array.isArray(body.excluded) ? body.excluded : body.got),
    500, 200);
  const favourites = [...new Set(
    cleanStateList(body.favourites, 1000, 100))];
  let updatedAt = Number(body.updatedAt);
  if (!Number.isFinite(updatedAt) || updatedAt < 0) {
    updatedAt = Date.parse(String(body.updatedAt || "")) || 0;
  }
  return {
    version: 1,
    updatedAt: Math.floor(updatedAt),
    mealPlan: { dishes, manual, excluded },
    manualItems: manual,
    excluded,
    favourites
  };
}

export function householdKeyMatches(provided, env) {
  return keysMatch(provided, env.CLEANRECIPE_KEY) ||
    keysMatch(provided, env.HOUSEHOLD_TOKEN);
}

export function isValidHouseholdId(value) {
  return HOUSEHOLD_ID_PATTERN.test(String(value || ""));
}

function randomBase64Url(byteLength) {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_")
    .replace(/=+$/, "");
}

export async function hashHouseholdToken(token) {
  const digest = await crypto.subtle.digest(
    "SHA-256", new TextEncoder().encode(String(token || "")));
  return [...new Uint8Array(digest)]
    .map(byte => byte.toString(16).padStart(2, "0")).join("");
}

function householdMetaKey(id) { return `household:${id}:meta`; }
function householdStateKey(id) { return `household:${id}:state`; }

function kvReady(env) {
  return Boolean(env.HOUSEHOLD_KV &&
    typeof env.HOUSEHOLD_KV.get === "function" &&
    typeof env.HOUSEHOLD_KV.put === "function");
}

// Best-effort creation rate limit: KV is eventually consistent, so
// this blunts casual abuse rather than guaranteeing a hard cap.
// Only a hash of the IP is stored, with a short TTL.
async function creationRateLimited(request, env) {
  const ip = request.headers.get("cf-connecting-ip") ||
    (request.headers.get("x-forwarded-for") || "").split(",")[0].trim() ||
    "unknown";
  const hour = new Date().toISOString().slice(0, 13);
  const key = `household-create-rate:${await hashHouseholdToken(ip)}:${hour}`;
  let count = 0;
  try { count = Number(await env.HOUSEHOLD_KV.get(key)) || 0; }
  catch (_error) { count = 0; }
  if (count >= CREATE_LIMIT_PER_HOUR) return true;
  try {
    await env.HOUSEHOLD_KV.put(key, String(count + 1),
      { expirationTtl: 7200 });
  } catch (_error) { /* best effort */ }
  return false;
}

// Resolve which household a state/rotate/delete call belongs to.
// Returns { kvKey, householdId } or { status, error }.
// No X-Household-Id header = the legacy household, exactly as before.
async function resolveHousehold(request, env) {
  const householdId = request.headers.get("x-household-id") || "";
  if (!householdId) {
    if (!env.CLEANRECIPE_KEY && !env.HOUSEHOLD_TOKEN) {
      return { status: 501, error: "Household sync not configured: " +
        "CLEANRECIPE_KEY secret missing on the Worker" };
    }
    if (!householdKeyMatches(request.headers.get("x-cleanrecipe-key"),
        env)) {
      return { status: 401, error: "Bad key" };
    }
    return { kvKey: HOUSEHOLD_KV_KEY, householdId: "" };
  }
  if (!isValidHouseholdId(householdId)) {
    return { status: 401, error: "Bad household" };
  }
  let meta = null;
  try {
    const raw = await env.HOUSEHOLD_KV.get(householdMetaKey(householdId));
    if (raw) meta = JSON.parse(raw);
  } catch (_error) { meta = null; }
  const token = request.headers.get("x-household-token") || "";
  if (!meta || !meta.tokenHash || !token ||
      !keysMatch(await hashHouseholdToken(token), meta.tokenHash)) {
    return { status: 401, error: "Bad household" };
  }
  return { kvKey: householdStateKey(householdId), householdId, meta };
}

// --- OurGroceries unofficial API (minimal client) --------------------
// Sign-in form -> ourgroceries-auth cookie; /your-lists/ page carries
// g_teamId and g_staticMetalist; commands are JSON POSTs to
// /your-lists/ with {command, teamId, ...}.

async function ogLogin(env, fetchImpl) {
  const form = new URLSearchParams({
    emailAddress: env.OUR_GROCERIES_EMAIL || "",
    password: env.OUR_GROCERIES_PASSWORD || "",
    action: "sign-in"
  });
  const response = await fetchImpl(`${OG_BASE}/sign-in`, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: form.toString(),
    redirect: "manual"
  });
  const setCookie = typeof response.headers.getSetCookie === "function"
    ? response.headers.getSetCookie().join("; ")
    : (response.headers.get("set-cookie") || "");
  const match = setCookie.match(/ourgroceries-auth=([^;]+)/);
  if (!match) throw new Error("OurGroceries sign-in failed");
  return `ourgroceries-auth=${match[1]}`;
}

async function ogSession(env, fetchImpl) {
  const cookie = await ogLogin(env, fetchImpl);
  const response = await fetchImpl(`${OG_BASE}/your-lists/`, {
    headers: { cookie }
  });
  if (!response.ok) throw new Error("OurGroceries session failed");
  const html = await response.text();
  const teamMatch = html.match(/g_teamId = "([^"]*)";/);
  if (!teamMatch) throw new Error("OurGroceries session failed");
  let categoryListId = null;
  const metalistMatch = html.match(/g_staticMetalist = (\[.*?\]);/s);
  if (metalistMatch) {
    try {
      const metalist = JSON.parse(metalistMatch[1]);
      const category = metalist.find(list => list.listType === "CATEGORY");
      if (category) categoryListId = category.id;
    } catch (_error) { /* categories are best-effort */ }
  }
  return { cookie, teamId: teamMatch[1], categoryListId };
}

async function ogCommand(session, fetchImpl, command, payload = {}) {
  const response = await fetchImpl(`${OG_BASE}/your-lists/`, {
    method: "POST",
    headers: { cookie: session.cookie, "content-type": "application/json" },
    body: JSON.stringify({ command, teamId: session.teamId, ...payload })
  });
  if (!response.ok) throw new Error(`OurGroceries ${command} failed`);
  return response.json();
}

export async function sendToOurGroceries(env, items, fetchImpl = fetch) {
  if (!env.OUR_GROCERIES_EMAIL || !env.OUR_GROCERIES_PASSWORD) {
    throw new Error("OurGroceries credentials not configured on the Worker");
  }
  const session = await ogSession(env, fetchImpl);

  let lists = [];
  try {
    const data = await ogCommand(session, fetchImpl, "getLists",
      { knownLists: [] });
    lists = data.lists || data.shoppingLists || [];
  } catch (_error) { /* fall through to legacy command */ }
  if (!lists.length) {
    const data = await ogCommand(session, fetchImpl, "getOverview");
    lists = data.lists || data.shoppingLists || [];
  }
  const shopping = lists.filter(list =>
    !list.listType || list.listType === "SHOPPING");
  const wanted = (env.OUR_GROCERIES_LIST_NAME || "").trim().toLowerCase();
  const target = (wanted
    ? shopping.find(list => (list.name || "").trim().toLowerCase() === wanted)
    : null) || shopping[0];
  if (!target) throw new Error("No OurGroceries shopping list found");

  // Category name -> id map from the account, for keyword fallback.
  const categoryIds = new Map();
  if (session.categoryListId) {
    try {
      const data = await ogCommand(session, fetchImpl, "getList",
        { listId: session.categoryListId });
      for (const entry of (data.list && data.list.items) || []) {
        if (entry.value && entry.id) {
          categoryIds.set(entry.value.trim().toLowerCase(), entry.id);
        }
      }
    } catch (_error) { /* categories are best-effort */ }
  }
  const categoryIdForName = name => {
    if (!name) return null;
    const lower = name.toLowerCase();
    if (categoryIds.has(lower)) return categoryIds.get(lower);
    for (const [key, id] of categoryIds) {
      if (key.includes(lower) || lower.includes(key)) return id;
    }
    return null;
  };

  const payloadItems = [];
  for (const item of items) {
    let categoryId = categoryIdForName(item.category);
    if (!categoryId) {
      // Prefer OurGroceries' own guess, as its web UI does.
      try {
        const guess = await ogCommand(session, fetchImpl, "getItemCategory", {
          itemName: item.name, note: item.spec || "", guess: true,
          locale: "en-GB"
        });
        if (guess && guess.categoryId) categoryId = guess.categoryId;
      } catch (_error) { /* fall back to keywords */ }
    }
    if (!categoryId) categoryId = categoryIdForName(categoryForItem(item.name));
    const value = item.spec && item.spec !== "as needed"
      ? `${item.name} (${item.spec})` : item.name;
    const entry = { listId: target.id, value };
    if (categoryId) entry.categoryId = categoryId;
    if (item.spec && item.spec !== "as needed") entry.note = item.spec;
    payloadItems.push(entry);
  }

  await ogCommand(session, fetchImpl, "insertItems", { items: payloadItems });
  return { added: payloadItems.length, list: target.name || "" };
}

// --- HTTP handling ----------------------------------------------------

function corsHeaders(env, request) {
  const allowed = (env.ALLOWED_ORIGIN || DEFAULT_ORIGIN).trim();
  const origin = request.headers.get("origin") || "";
  const headers = {
    "access-control-allow-methods": "GET, PUT, POST, DELETE, OPTIONS",
    "access-control-allow-headers": "content-type, x-cleanrecipe-key, x-household-id, x-household-token",
    "access-control-max-age": "86400",
    vary: "Origin"
  };
  if (origin === allowed) headers["access-control-allow-origin"] = origin;
  return headers;
}

function jsonResponse(env, request, status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      ...corsHeaders(env, request)
    }
  });
}

export async function handleRequest(request, env, fetchImpl = fetch) {
  const url = new URL(request.url);

  if (request.method === "GET" && url.pathname === "/") {
    return new Response("CleanRecipe bridge OK\n", {
      headers: { "content-type": "text/plain; charset=utf-8",
        "cache-control": "no-store" }
    });
  }

  if (request.method === "GET" && url.pathname.startsWith("/bring/")) {
    try {
      const payload = decodeBringPayload(
        decodeURIComponent(url.pathname.slice("/bring/".length)));
      return new Response(renderBringPage(payload), {
        headers: {
          "content-type": "text/html; charset=utf-8",
          "cache-control": "no-store",
          "x-robots-tag": "noindex, nofollow",
          "content-security-policy": "default-src 'none'; sandbox"
        }
      });
    } catch (_error) {
      return new Response("Invalid shopping list link\n", { status: 400,
        headers: { "content-type": "text/plain; charset=utf-8" } });
    }
  }

  if (url.pathname === "/household/create" ||
      url.pathname === "/household/rotate" ||
      url.pathname === "/household/state" ||
      url.pathname === "/household") {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204,
        headers: corsHeaders(env, request) });
    }
    if (!kvReady(env)) {
      return jsonResponse(env, request, 501, {
        error: "Household sync not configured: HOUSEHOLD_KV KV " +
          "binding missing on the Worker"
      });
    }

    if (url.pathname === "/household/create") {
      if (request.method !== "POST") {
        return jsonResponse(env, request, 405, { error: "POST only" });
      }
      const text = await request.text().catch(() => "");
      if (text.length > 4096) {
        return jsonResponse(env, request, 400, { error: "Body too large" });
      }
      if (await creationRateLimited(request, env)) {
        return jsonResponse(env, request, 429, {
          error: "Too many households created; try again later"
        });
      }
      const householdId = randomBase64Url(16);
      const token = randomBase64Url(32);
      await env.HOUSEHOLD_KV.put(householdMetaKey(householdId),
        JSON.stringify({
          tokenHash: await hashHouseholdToken(token),
          createdAt: Date.now()
        }));
      return jsonResponse(env, request, 201, {
        householdId,
        token,
        invite: { bridge: url.origin, householdId, token }
      });
    }

    const resolved = await resolveHousehold(request, env);
    if (resolved.error) {
      return jsonResponse(env, request, resolved.status,
        { error: resolved.error });
    }

    if (url.pathname === "/household/rotate") {
      if (request.method !== "POST") {
        return jsonResponse(env, request, 405, { error: "POST only" });
      }
      if (!resolved.householdId) {
        return jsonResponse(env, request, 400, {
          error: "The original household key is managed in Cloudflare"
        });
      }
      const token = randomBase64Url(32);
      await env.HOUSEHOLD_KV.put(
        householdMetaKey(resolved.householdId), JSON.stringify({
          ...resolved.meta,
          tokenHash: await hashHouseholdToken(token),
          rotatedAt: Date.now()
        }));
      return jsonResponse(env, request, 200,
        { householdId: resolved.householdId, token });
    }

    if (url.pathname === "/household") {
      if (request.method !== "DELETE") {
        return jsonResponse(env, request, 405, { error: "DELETE only" });
      }
      if (!resolved.householdId) {
        return jsonResponse(env, request, 400, {
          error: "The original household cannot be deleted this way"
        });
      }
      if (typeof env.HOUSEHOLD_KV.delete === "function") {
        await env.HOUSEHOLD_KV.delete(resolved.kvKey);
        await env.HOUSEHOLD_KV.delete(
          householdMetaKey(resolved.householdId));
      }
      return jsonResponse(env, request, 200, { ok: true });
    }

    // GET/PUT /household/state (legacy or per-household, resolved above)
    if (request.method !== "GET" && request.method !== "PUT") {
      return jsonResponse(env, request, 405, { error: "GET or PUT only" });
    }
    let existing = null;
    try {
      const raw = await env.HOUSEHOLD_KV.get(resolved.kvKey);
      if (raw) existing = validateHouseholdState(JSON.parse(raw));
    } catch (_error) { existing = null; }
    if (request.method === "GET") {
      return jsonResponse(env, request, 200, { state: existing });
    }
    let body;
    try {
      const text = await request.text();
      if (text.length > MAX_HOUSEHOLD_BODY_BYTES) {
        throw new Error("too large");
      }
      body = JSON.parse(text);
    } catch (_error) {
      return jsonResponse(env, request, 400, { error: "Invalid JSON body" });
    }
    let state;
    try {
      state = validateHouseholdState(body);
    } catch (error) {
      return jsonResponse(env, request, 400, { error: error.message });
    }
    // Last write wins: refuse to clobber a newer shared state and hand
    // it back so the stale device can adopt it instead.
    if (existing && existing.updatedAt > state.updatedAt) {
      return jsonResponse(env, request, 409, {
        error: "Newer shared state exists", state: existing
      });
    }
    await env.HOUSEHOLD_KV.put(resolved.kvKey, JSON.stringify(state));
    return jsonResponse(env, request, 200,
      { ok: true, updatedAt: state.updatedAt });
  }

  if (url.pathname === "/ourgroceries") {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204,
        headers: corsHeaders(env, request) });
    }
    if (request.method !== "POST") {
      return jsonResponse(env, request, 405, { error: "POST only" });
    }
    if (!keysMatch(request.headers.get("x-cleanrecipe-key"),
        env.CLEANRECIPE_KEY)) {
      return jsonResponse(env, request, 401, { error: "Bad key" });
    }
    let body;
    try {
      const text = await request.text();
      if (text.length > MAX_BODY_BYTES) throw new Error("too large");
      body = JSON.parse(text);
    } catch (_error) {
      return jsonResponse(env, request, 400, { error: "Invalid JSON body" });
    }
    let items;
    try {
      items = validateOurGroceriesItems(body);
    } catch (error) {
      return jsonResponse(env, request, 400, { error: error.message });
    }
    try {
      const result = await sendToOurGroceries(env, items, fetchImpl);
      return jsonResponse(env, request, 200, result);
    } catch (error) {
      // Sanitised: our own messages only, never credentials or upstream body.
      return jsonResponse(env, request, 502, {
        error: String(error.message || "OurGroceries send failed")
          .slice(0, 200)
      });
    }
  }

  return new Response("Not found\n", { status: 404,
    headers: { "content-type": "text/plain; charset=utf-8" } });
}

export default {
  fetch(request, env) {
    return handleRequest(request, env);
  }
};
