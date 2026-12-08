"use strict";

const FRACTIONS = {
  "¼": 0.25, "½": 0.5, "¾": 0.75, "⅐": 1 / 7, "⅑": 1 / 9,
  "⅒": 0.1, "⅓": 1 / 3, "⅔": 2 / 3, "⅕": 0.2, "⅖": 0.4,
  "⅗": 0.6, "⅘": 0.8, "⅙": 1 / 6, "⅚": 5 / 6, "⅛": 0.125,
  "⅜": 0.375, "⅝": 0.625, "⅞": 0.875
};
const CUP_GRAMS = [
  [/\b(all[- ]purpose |plain |self[- ]raising |bread |wholemeal |whole wheat )?flour\b/i, 120],
  [/\bbrown sugar\b/i, 220],
  [/\b(caster |granulated |white )?sugar\b/i, 200],
  [/\bicing sugar|powdered sugar|confectioners'? sugar\b/i, 120],
  [/\bbutter\b/i, 227],
  [/\b(uncooked |long[- ]grain |basmati |jasmine )?rice\b/i, 185],
  [/\b(rolled )?oats\b/i, 90],
  [/\bcocoa powder\b/i, 100],
  [/\bgrated (cheddar|cheese|parmesan)\b/i, 100],
  [/\b(chopped )?(walnuts|pecans|almonds|hazelnuts)\b/i, 120],
  [/\b(breadcrumbs|panko)\b/i, 60],
  [/\b(cooked )?(chickpeas|beans|lentils)\b/i, 170]
];
const QUANTITY_PATTERN = /(\d+\s+\d+\/\d+|\d+\/\d+|\d+(?:\.\d+)?|[¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞])(?:\s*(?:-|–|—|to)\s*(\d+\s+\d+\/\d+|\d+\/\d+|\d+(?:\.\d+)?|[¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞]))?(?:\s*(fluid\s+ounces?|fl\.?\s*oz\.?|ounces?|oz\.?|pounds?|lbs?\.?|cups?|tablespoons?|tbsp\.?|teaspoons?|tsp\.?|pints?|quarts?|gallons?|kilograms?|kg|grams?|g|millilitres?|milliliters?|ml|litres?|liters?|l))?\b/i;

function parseQuantity(value) {
  const text = String(value).trim();
  if (Object.prototype.hasOwnProperty.call(FRACTIONS, text)) return FRACTIONS[text];
  if (text.includes(" ")) {
    const [whole, fraction] = text.split(/\s+/, 2);
    return Number(whole) + parseQuantity(fraction);
  }
  if (text.includes("/")) {
    const [numerator, denominator] = text.split("/", 2);
    return Number(numerator) / Number(denominator);
  }
  return Number(text);
}

function formatNumber(value) {
  if (value >= 100) return String(Math.round(value));
  if (value >= 10) return Math.abs(value - Math.round(value)) < 0.05 ? String(Math.round(value)) : value.toFixed(1).replace(/\.0$/, "");
  return value.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
}

function metricValue(amount, unit, ingredient) {
  const normalised = unit.toLowerCase().replace(/\./g, "").replace(/\s+/g, " ").trim();
  if (["oz", "ounce", "ounces"].includes(normalised)) return [amount * 28.349523125, "g"];
  if (["lb", "lbs", "pound", "pounds"].includes(normalised)) return [amount * 453.59237, "g"];
  if (["fl oz", "fluid ounce", "fluid ounces"].includes(normalised)) return [amount * 29.5735, "ml"];
  if (["cup", "cups"].includes(normalised)) {
    for (const [pattern, grams] of CUP_GRAMS) {
      if (pattern.test(ingredient)) return [amount * grams, "g"];
    }
    return [amount * 240, "ml"];
  }
  if (["tbsp", "tablespoon", "tablespoons"].includes(normalised)) return [amount * 15, "ml"];
  if (["tsp", "teaspoon", "teaspoons"].includes(normalised)) return [amount * 5, "ml"];
  if (["pint", "pints"].includes(normalised)) return [amount * 568, "ml"];
  if (["quart", "quarts"].includes(normalised)) return [amount * 946, "ml"];
  if (["gallon", "gallons"].includes(normalised)) return [amount * 3785, "ml"];
  if (["kg", "kilogram", "kilograms"].includes(normalised)) return [amount * 1000, "g"];
  if (["g", "gram", "grams"].includes(normalised)) return [amount, "g"];
  if (["l", "litre", "litres", "liter", "liters"].includes(normalised)) return [amount * 1000, "ml"];
  if (["ml", "millilitre", "millilitres", "milliliter", "milliliters"].includes(normalised)) return [amount, "ml"];
  return null;
}

function convertIngredient(text, multiplier = 1, metric = true) {
  const match = QUANTITY_PATTERN.exec(text);
  if (!match) return text;
  const prefix = text.slice(0, match.index).trim().toLowerCase();
  if (!["", "-", "•", "about", "approx", "approx.", "approximately", "around"].includes(prefix)) return text;
  const first = parseQuantity(match[1]) * multiplier;
  const second = match[2] ? parseQuantity(match[2]) * multiplier : null;
  const unit = match[3] || "";
  let replacement;
  if (unit && metric) {
    let convertedFirst = metricValue(first, unit, text);
    let convertedSecond = second === null ? null : metricValue(second, unit, text);
    if (!convertedFirst) return text;
    let [amount, metricUnit] = convertedFirst;
    if (metricUnit === "g" && amount >= 1000 && (!convertedSecond || convertedSecond[0] >= 1000)) {
      amount /= 1000; metricUnit = "kg";
      if (convertedSecond) convertedSecond = [convertedSecond[0] / 1000, "kg"];
    } else if (metricUnit === "ml" && amount >= 1000 && (!convertedSecond || convertedSecond[0] >= 1000)) {
      amount /= 1000; metricUnit = "l";
      if (convertedSecond) convertedSecond = [convertedSecond[0] / 1000, "l"];
    }
    replacement = formatNumber(amount) + (convertedSecond ? `–${formatNumber(convertedSecond[0])}` : "") + ` ${metricUnit}`;
  } else {
    replacement = formatNumber(first) + (second === null ? "" : `–${formatNumber(second)}`) + (unit ? ` ${unit}` : "");
  }
  return text.slice(0, match.index) + replacement + text.slice(match.index + match[0].length);
}

function convertMethodTemperature(text) {
  return text.replace(/\b(\d{2,3})\s*(?:°\s*)?(?:F|fahrenheit)\b/gi, (_match, fahrenheit) =>
    `${Math.round((Number(fahrenheit) - 32) * 5 / 9)}°C`);
}

function isHttpsUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.hostname.includes(".") && !url.username && !url.password;
  } catch (_error) {
    return false;
  }
}

function slugify(value) {
  return value.normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
    .toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "source";
}

function normaliseDataPayload(searchPayload, legacyPayload) {
  if (searchPayload && Array.isArray(searchPayload.recipes)) {
    return {
      recipes: searchPayload.recipes,
      sourceHealth: Array.isArray(searchPayload.sourceHealth) ? searchPayload.sourceHealth : [],
      generatedAt: searchPayload.generatedAt || "",
      sharded: true
    };
  }
  if (legacyPayload && Array.isArray(legacyPayload.recipes)) {
    return {
      recipes: legacyPayload.recipes,
      sourceHealth: Array.isArray(legacyPayload.sourceHealth) ? legacyPayload.sourceHealth : [],
      generatedAt: legacyPayload.generatedAt || "",
      sharded: false
    };
  }
  return { recipes: [], sourceHealth: [], generatedAt: "", sharded: false };
}

function mergeRecipeBody(record, body) {
  if (!body || typeof body !== "object") return record;
  return { ...record, ...body, shard: record.shard || body.shard };
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    convertIngredient, convertMethodTemperature, isHttpsUrl, parseQuantity,
    slugify, normaliseDataPayload, mergeRecipeBody
  };
}

if (typeof document !== "undefined") {
  const state = {
    recipes: [],
    permanentSources: [],
    localSources: loadLocalSources(),
    health: [],
    currentRecipe: null,
    multiplier: 1,
    shardCache: new Map(),
    bodyCache: new Map()
  };

  function loadLocalSources() {
    try {
      const parsed = JSON.parse(localStorage.getItem("cleanrecipe.localSources") || "[]");
      return Array.isArray(parsed) ? parsed.filter(validSource) : [];
    } catch (_error) {
      return [];
    }
  }

  function validSource(source) {
    return source && typeof source.name === "string" && source.name.trim().length >= 2 &&
      (!source.siteUrl || isHttpsUrl(source.siteUrl)) &&
      (!source.feedUrl || isHttpsUrl(source.feedUrl)) &&
      Boolean(source.siteUrl || source.feedUrl);
  }

  function saveLocalSources() {
    localStorage.setItem("cleanrecipe.localSources", JSON.stringify(state.localSources));
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function allSources() {
    const permanent = state.permanentSources.map(source => ({ ...source, permanent: true }));
    const permanentKeys = new Set(permanent.flatMap(source => [source.siteUrl, ...(source.feedUrls || [])].filter(Boolean)));
    const local = state.localSources
      .filter(source => !permanentKeys.has(source.siteUrl) && !permanentKeys.has(source.feedUrl))
      .map(source => ({ ...source, feedUrls: source.feedUrl ? [source.feedUrl] : [], permanent: false }));
    return [...permanent, ...local].sort((a, b) => a.name.localeCompare(b.name, "en-GB"));
  }

  async function fetchJson(path) {
    const response = await fetch(path, { cache: "no-cache" });
    if (!response.ok) throw new Error(`${path} could not be loaded.`);
    return response.json();
  }

  async function loadData() {
    const sourcesPayload = await fetchJson("data/sources.json");
    let searchPayload = null;
    let legacyPayload = null;
    try {
      searchPayload = await fetchJson("data/search-index.json");
    } catch (_error) {
      // Transition fallback: older deployments only have full recipes.json.
      legacyPayload = await fetchJson("data/recipes.json");
    }
    if (!searchPayload || !Array.isArray(searchPayload.recipes)) {
      legacyPayload = await fetchJson("data/recipes.json");
    }
    const payload = normaliseDataPayload(searchPayload, legacyPayload);
    state.recipes = payload.recipes;
    state.health = payload.sourceHealth;
    state.permanentSources = Array.isArray(sourcesPayload.sources) ? sourcesPayload.sources : [];
    if (payload.generatedAt) {
      document.getElementById("data-updated").textContent =
        `Recipe index updated ${new Date(payload.generatedAt).toLocaleString("en-GB")}. Recipes remain attributed to their original sources.`;
    }
    populateSourceFilter();
    renderSources();
    route();
  }

  async function loadRecipeBody(recipe) {
    if (!recipe || recipe.ingredients || recipe.method) return recipe;
    if (state.bodyCache.has(recipe.id)) return state.bodyCache.get(recipe.id);
    if (!recipe.shard) return recipe;
    if (!state.shardCache.has(recipe.shard)) {
      state.shardCache.set(recipe.shard, fetchJson(recipe.shard).catch(() => null));
    }
    const shardPayload = await state.shardCache.get(recipe.shard);
    const body = shardPayload && shardPayload.recipes ? shardPayload.recipes[recipe.id] : null;
    const merged = mergeRecipeBody(recipe, body);
    state.bodyCache.set(recipe.id, merged);
    const index = state.recipes.findIndex(item => item.id === recipe.id);
    if (index >= 0) state.recipes[index] = merged;
    return merged;
  }

  function populateSourceFilter() {
    const select = document.getElementById("source-filter");
    const selected = select.value;
    select.replaceChildren(new Option("All sources", ""));
    for (const source of allSources()) {
      select.append(new Option(source.permanent ? source.name : `${source.name} (local only)`, source.id));
    }
    select.value = selected;
  }

  function searchableText(recipe) {
    return [recipe.title, recipe.description, recipe.sourceName,
      ...(recipe.categories || []), ...(recipe.ingredients || []), recipe.ingredientText || ""]
      .join(" ").toLowerCase();
  }

  function relevance(recipe, tokens) {
    const title = (recipe.title || "").toLowerCase();
    const ingredients = [...(recipe.ingredients || []), recipe.ingredientText || ""].join(" ").toLowerCase();
    return tokens.reduce((score, token) =>
      score + (title.includes(token) ? 5 : 0) + (ingredients.includes(token) ? 2 : 0) + 1, 0);
  }

  function filteredRecipes() {
    const query = document.getElementById("search-input").value.trim().toLowerCase();
    const tokens = query.split(/\s+/).filter(Boolean);
    const sourceId = document.getElementById("source-filter").value;
    const status = document.getElementById("status-filter").value;
    const diets = [...document.querySelectorAll("[data-diet]:checked")].map(input => input.dataset.diet);
    const sort = document.getElementById("sort-select").value;
    const results = state.recipes.filter(recipe => {
      const text = searchableText(recipe);
      return tokens.every(token => text.includes(token)) &&
        (!sourceId || recipe.sourceId === sourceId) &&
        (!status || recipe.extractionStatus === status) &&
        diets.every(diet => recipe.dietary && recipe.dietary[diet] === true);
    });
    results.sort((a, b) => {
      if (sort === "title") return (a.title || "").localeCompare(b.title || "", "en-GB");
      if (sort === "newest") return String(b.publishedAt || "").localeCompare(String(a.publishedAt || ""));
      return relevance(b, tokens) - relevance(a, tokens) ||
        String(b.publishedAt || "").localeCompare(String(a.publishedAt || ""));
    });
    return results;
  }

  function statusLabel(recipe) {
    if (recipe.extractionStatus === "extracted") return "Full recipe captured";
    if (recipe.extractionStatus === "partial") return "Partly captured";
    return "Metadata only";
  }

  function renderRecipes() {
    const results = filteredRecipes();
    const grid = document.getElementById("recipe-grid");
    grid.replaceChildren();
    document.getElementById("result-summary").textContent =
      `${results.length} ${results.length === 1 ? "recipe" : "recipes"} found.`;
    document.getElementById("empty-state").hidden = results.length !== 0;
    if (!results.length) {
      document.getElementById("empty-message").textContent = state.recipes.length
        ? "No recipe matches those filters. Try fewer search words or clear a dietary filter."
        : "The index has not run yet. Run the “Index recipes and deploy” workflow in GitHub Actions, then reload this page.";
    }
    for (const recipe of results.slice(0, 300)) {
      const card = element("article", "card");
      if (recipe.image && isHttpsUrl(recipe.image)) {
        const image = element("img");
        image.src = recipe.image;
        image.alt = "";
        image.loading = "lazy";
        image.referrerPolicy = "no-referrer";
        card.append(image);
      }
      const body = element("div", "card-body");
      body.append(element("p", "eyebrow", recipe.sourceName || "Unknown source"));
      const heading = element("h2");
      const link = element("a", "", recipe.title || "Untitled recipe");
      link.href = `#/recipe/${encodeURIComponent(recipe.id)}`;
      heading.append(link);
      body.append(heading);
      if (recipe.description) body.append(element("p", "", recipe.description));
      const badge = element("span", `badge ${recipe.extractionStatus || "metadata"}`, statusLabel(recipe));
      const badgeRow = element("p");
      badgeRow.append(badge);
      body.append(badgeRow, element("div", "spacer"));
      const open = element("a", "", "Open simplified recipe");
      open.href = link.href;
      body.append(open);
      card.append(body);
      grid.append(card);
    }
  }

  function minutesLabel(label, minutes) {
    if (!minutes) return "";
    if (minutes < 60) return `${label} ${minutes} min`;
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    return `${label} ${hours} hr${rest ? ` ${rest} min` : ""}`;
  }

  function renderTickList(list, items, transform) {
    list.replaceChildren();
    items.forEach((item, index) => {
      const li = element("li");
      const label = element("label");
      const checkbox = element("input");
      checkbox.type = "checkbox";
      checkbox.setAttribute("aria-label", `Mark item ${index + 1} done`);
      const text = element("span", "", transform(item));
      checkbox.addEventListener("change", () => text.classList.toggle("done", checkbox.checked));
      label.append(checkbox, text);
      li.append(label);
      list.append(li);
    });
  }

  function renderRecipe(recipe) {
    state.currentRecipe = recipe;
    document.getElementById("recipe-source").textContent = recipe.sourceName || "Unknown source";
    document.getElementById("recipe-title").textContent = recipe.title || "Untitled recipe";
    document.getElementById("recipe-description").textContent = recipe.description || "";
    const meta = [
      recipe.yield ? `Yield: ${recipe.yield}` : "",
      minutesLabel("Prep", recipe.prepMinutes),
      minutesLabel("Cook", recipe.cookMinutes),
      minutesLabel("Total", recipe.totalMinutes),
      statusLabel(recipe)
    ].filter(Boolean).join(" · ");
    document.getElementById("recipe-meta").textContent = meta;
    const original = document.getElementById("recipe-original");
    if (recipe.url && isHttpsUrl(recipe.url)) {
      original.href = recipe.url;
      original.hidden = false;
    } else {
      original.hidden = true;
    }
    const image = document.getElementById("recipe-image");
    if (recipe.image && isHttpsUrl(recipe.image)) {
      image.src = recipe.image;
      image.alt = recipe.title ? `Photo of ${recipe.title}` : "";
      image.hidden = false;
    } else {
      image.removeAttribute("src");
      image.hidden = true;
    }
    document.getElementById("metadata-warning").hidden =
      Boolean((recipe.ingredients || []).length || (recipe.method || []).length);
    renderRecipeQuantities();
  }

  function renderRecipeQuantities() {
    const recipe = state.currentRecipe;
    if (!recipe) return;
    const metric = document.getElementById("metric-toggle").checked;
    renderTickList(document.getElementById("ingredient-list"), recipe.ingredients || [],
      item => convertIngredient(item, state.multiplier, metric));
    renderTickList(document.getElementById("method-list"), recipe.method || [],
      item => metric ? convertMethodTemperature(item) : item);
    document.querySelectorAll("#multiplier-buttons button").forEach(button => {
      button.setAttribute("aria-pressed", String(Number(button.dataset.multiplier) === state.multiplier));
    });
  }

  function githubIssueUrl(source) {
    const config = { name: source.name, siteUrl: source.siteUrl || "", feedUrl: source.feedUrl || "" };
    const body = [
      "Please add this CleanRecipe source permanently.",
      "",
      "```json",
      JSON.stringify(config, null, 2),
      "```",
      "",
      "A repository collaborator approves this by applying the `add-source-approved` label."
    ].join("\n");
    const params = new URLSearchParams({
      title: `Add recipe source: ${source.name}`,
      body,
      labels: "add-source"
    });
    return `https://github.com/Shamrayev365/Recipe-Scraper/issues/new?${params}`;
  }

  function renderSources() {
    const list = document.getElementById("source-list");
    list.replaceChildren();
    for (const source of allSources()) {
      const row = element("div", "source-row");
      row.append(element("h3", "", source.name));
      row.append(element("p", "", source.permanent ? "Permanent — included in scheduled indexing." : "Local only — saved in this browser, not indexed yet."));
      if (source.siteUrl) row.append(element("p", "", `Website: ${source.siteUrl}`));
      const feeds = source.feedUrls || (source.feedUrl ? [source.feedUrl] : []);
      if (feeds.length) row.append(element("p", "", `Feed: ${feeds.join(", ")}`));
      if (!source.permanent) {
        const actions = element("div", "button-row");
        const submit = element("a", "", "Submit for permanent indexing");
        submit.href = githubIssueUrl(source);
        submit.target = "_blank";
        submit.rel = "noopener noreferrer";
        const remove = element("button", "secondary", "Remove local source");
        remove.type = "button";
        remove.addEventListener("click", () => {
          state.localSources = state.localSources.filter(item => item.id !== source.id);
          saveLocalSources();
          populateSourceFilter();
          renderSources();
        });
        actions.append(submit, remove);
        row.append(actions);
      }
      list.append(row);
    }
    const health = document.getElementById("health-list");
    health.replaceChildren();
    if (!state.health.length) {
      health.append(element("p", "hint", "No indexer run has been recorded yet."));
    }
    for (const record of state.health) {
      const row = element("div", "source-row");
      row.append(element("h3", "", record.sourceName || record.sourceId || "Source"));
      row.append(element("p", "",
        `${record.status || "unknown"} · ${record.extracted || 0} full, ${record.partial || 0} partial, ${record.metadataOnly || 0} metadata-only`));
      if (record.candidatesDiscovered !== undefined) {
        row.append(element("p", "hint",
          `${record.candidatesDiscovered || 0} candidates · ${record.filteredOut || 0} filtered out · ` +
          `${record.processedThisRun || 0} processed · ${record.queuedRemaining || 0} queued for backfill`));
      }
      if (record.lastCheckedAt) row.append(element("p", "hint", `Last checked ${new Date(record.lastCheckedAt).toLocaleString("en-GB")}`));
      if (record.lastError) row.append(element("p", "hint", `Latest issue: ${record.lastError}`));
      health.append(row);
    }
  }

  function showView(name) {
    document.getElementById("search-view").hidden = name !== "search";
    document.getElementById("recipe-view").hidden = name !== "recipe";
    document.getElementById("sources-view").hidden = name !== "sources";
  }

  function route() {
    const hash = location.hash || "#/";
    if (hash.startsWith("#/recipe/")) {
      const id = decodeURIComponent(hash.slice("#/recipe/".length));
      const recipe = state.recipes.find(item => item.id === id);
      if (recipe) {
        showView("recipe");
        renderRecipe(recipe);
        window.scrollTo(0, 0);
        loadRecipeBody(recipe).then(fullRecipe => {
          if (location.hash === `#/recipe/${encodeURIComponent(id)}`) renderRecipe(fullRecipe);
        }).catch(() => {});
        return;
      }
    }
    if (hash === "#/sources") {
      showView("sources");
      renderSources();
      return;
    }
    showView("search");
    renderRecipes();
  }

  function initialiseControls() {
    document.getElementById("search-form").addEventListener("submit", event => event.preventDefault());
    for (const id of ["search-input", "source-filter", "status-filter", "sort-select"]) {
      document.getElementById(id).addEventListener("input", renderRecipes);
      document.getElementById(id).addEventListener("change", renderRecipes);
    }
    document.querySelectorAll("[data-diet]").forEach(input =>
      input.addEventListener("change", renderRecipes));

    const multiplierRow = document.getElementById("multiplier-buttons");
    for (const multiplier of [0.5, 1, 2, 3, 4]) {
      const button = element("button", "secondary", `${multiplier}×`);
      button.type = "button";
      button.dataset.multiplier = String(multiplier);
      button.setAttribute("aria-pressed", String(multiplier === 1));
      button.addEventListener("click", () => {
        state.multiplier = multiplier;
        document.getElementById("custom-multiplier").value = "";
        renderRecipeQuantities();
      });
      multiplierRow.append(button);
    }
    document.getElementById("custom-multiplier").addEventListener("input", event => {
      const value = Number(event.target.value);
      if (value > 0 && value <= 20) {
        state.multiplier = value;
        renderRecipeQuantities();
      }
    });
    document.getElementById("metric-toggle").addEventListener("change", renderRecipeQuantities);
    document.getElementById("print-button").addEventListener("click", () => window.print());

    document.getElementById("add-source-form").addEventListener("submit", event => {
      event.preventDefault();
      const source = {
        id: slugify(document.getElementById("new-source-name").value),
        name: document.getElementById("new-source-name").value.trim(),
        siteUrl: document.getElementById("new-source-site").value.trim(),
        feedUrl: document.getElementById("new-source-feed").value.trim()
      };
      const message = document.getElementById("add-source-message");
      if (!validSource(source)) {
        message.textContent = "Enter a name and at least one valid HTTPS website or feed URL.";
        return;
      }
      if (allSources().some(item => item.id === source.id ||
          (source.siteUrl && item.siteUrl === source.siteUrl) ||
          (source.feedUrl && (item.feedUrls || []).includes(source.feedUrl)))) {
        message.textContent = "That source is already listed.";
        return;
      }
      state.localSources.push(source);
      saveLocalSources();
      populateSourceFilter();
      renderSources();
      event.target.reset();
      message.textContent = `${source.name} saved in this browser. Use its GitHub submission link to make it permanent.`;
    });

    document.getElementById("export-sources").addEventListener("click", () => {
      const blob = new Blob([JSON.stringify({ sources: state.localSources }, null, 2)],
        { type: "application/json" });
      const link = element("a");
      link.href = URL.createObjectURL(blob);
      link.download = "cleanrecipe-local-sources.json";
      link.click();
      URL.revokeObjectURL(link.href);
    });

    document.getElementById("import-sources").addEventListener("change", async event => {
      const file = event.target.files[0];
      if (!file) return;
      const message = document.getElementById("add-source-message");
      try {
        const payload = JSON.parse(await file.text());
        const imported = Array.isArray(payload) ? payload : payload.sources;
        if (!Array.isArray(imported)) throw new Error("No sources array found.");
        const valid = imported.filter(validSource).map(source => ({
          id: slugify(source.name),
          name: source.name.trim(),
          siteUrl: source.siteUrl || "",
          feedUrl: source.feedUrl || (source.feedUrls || [])[0] || ""
        }));
        const known = new Set(state.localSources.map(source => source.id));
        state.localSources.push(...valid.filter(source => !known.has(source.id)));
        saveLocalSources();
        populateSourceFilter();
        renderSources();
        message.textContent = `Imported ${valid.length} valid local source${valid.length === 1 ? "" : "s"}.`;
      } catch (error) {
        message.textContent = `Import failed: ${error.message}`;
      } finally {
        event.target.value = "";
      }
    });

    window.addEventListener("hashchange", route);
  }

  initialiseControls();
  loadData().catch(error => {
    document.getElementById("result-summary").textContent = error.message;
    document.getElementById("empty-state").hidden = false;
    document.getElementById("empty-message").textContent =
      "Check that data/search-index.json (or legacy data/recipes.json) and data/sources.json were deployed with the site.";
  });
}
