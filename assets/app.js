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

// --- Browser capture / import for blocked sources -----------------------
// Allrecipes and Serious Eats block the indexer, so recipes are captured in
// the user's own browser with a bookmarklet and imported as JSON.  Imported
// payloads are untrusted: validate strictly, whitelist fields, derive the
// source from the URL host, and cap every length and count (mirrors the
// Python validation in scripts/indexer.py).

const MAX_IMPORTED_RECIPES = 50;
const MAX_LOCAL_RECIPES = 200;
const KNOWN_SOURCE_HOSTS = {
  "allrecipes.com": ["allrecipes", "Allrecipes"],
  "seriouseats.com": ["serious-eats", "Serious Eats"],
  "bbcgoodfood.com": ["bbc-good-food", "BBC Good Food"],
  "thecozycook.com": ["the-cozy-cook", "The Cozy Cook"],
  "connoisseurusveg.com": ["connoisseurus-veg", "Connoisseurus Veg"]
};

function cleanImportedText(value, limit) {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) value = value.join(" ");
  if (typeof value === "object") value = value.name || value.text || value.url || "";
  return String(value).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim().slice(0, limit).trim();
}

function canonicaliseImportedUrl(value) {
  if (!isHttpsUrl(value)) return "";
  const url = new URL(value);
  url.hash = "";
  url.hostname = url.hostname.toLowerCase();
  for (const key of [...url.searchParams.keys()]) {
    if (key.toLowerCase().startsWith("utm_") ||
        ["fbclid", "gclid", "mc_cid", "mc_eid", "ref", "source"].includes(key.toLowerCase())) {
      url.searchParams.delete(key);
    }
  }
  url.pathname = url.pathname.replace(/\/{2,}/g, "/");
  if (url.pathname !== "/") url.pathname = url.pathname.replace(/\/+$/, "");
  return url.toString().replace(/\/$/, url.pathname === "/" ? "/" : "");
}

function sourceForHostname(hostname) {
  const host = String(hostname || "").toLowerCase().replace(/^www\./, "");
  if (KNOWN_SOURCE_HOSTS[host]) {
    const [id, name] = KNOWN_SOURCE_HOSTS[host];
    return { id, name };
  }
  const label = host.split(".")[0] || "imported";
  return { id: slugify(label), name: label.replace(/-/g, " ").replace(/\b\w/g, c => c.toUpperCase()) };
}

function localRecipeId(url) {
  let hash = 0x811c9dc5;
  for (let index = 0; index < url.length; index += 1) {
    hash ^= url.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return `local-${hash.toString(16).padStart(8, "0")}`;
}

function classifyDietaryJs(ingredients, explicitDiet = []) {
  const labels = explicitDiet.join(" ").toLowerCase();
  const text = ingredients.join("\n").toLowerCase();
  const result = { vegetarian: null, vegan: null, eggFree: null, glutenFree: null };
  if (labels.includes("vegan")) Object.assign(result, { vegetarian: true, vegan: true, eggFree: true });
  else if (labels.includes("vegetarian")) result.vegetarian = true;
  if (labels.includes("gluten") && labels.includes("free")) result.glutenFree = true;
  if (!ingredients.length) return result;
  const contains = words => words.some(word =>
    new RegExp(`(?<![a-z])${word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![a-z])`).test(text));
  const hasMeat = contains(["beef", "pork", "chicken", "turkey", "lamb", "bacon", "ham",
    "sausage", "salami", "pepperoni", "anchovy", "anchovies", "tuna", "salmon", "cod",
    "haddock", "prawn", "shrimp", "crab", "lobster", "mussel", "oyster", "fish sauce",
    "worcestershire sauce", "gelatine", "gelatin", "lard", "duck", "venison", "mince", "meatball"]);
  const hasEgg = contains(["egg", "eggs", "mayonnaise", "mayo", "meringue"]);
  const hasDairy = contains(["milk", "butter", "cheese", "cream", "yoghurt", "yogurt",
    "ghee", "parmesan", "mozzarella", "cheddar", "feta", "halloumi", "whey"]);
  const hasHoney = contains(["honey"]);
  const hasGluten = contains(["wheat flour", "plain flour", "self-raising flour",
    "bread flour", "pasta", "spaghetti", "noodles", "bread", "breadcrumbs", "panko",
    "barley", "rye", "couscous", "bulgur", "soy sauce", "seitan"]);
  if (result.vegetarian === null) result.vegetarian = !hasMeat;
  if (result.vegan === null) result.vegan = !(hasMeat || hasEgg || hasDairy || hasHoney);
  if (result.eggFree === null) result.eggFree = !hasEgg;
  if (result.glutenFree === null) result.glutenFree = !hasGluten;
  return result;
}

function cappedStringList(value, maxItems, maxLength, field) {
  if (value === null || value === undefined) return [];
  const items = typeof value === "string" ? [value] : value;
  if (!Array.isArray(items)) throw new Error(`${field} must be a list of strings.`);
  if (items.length > maxItems) throw new Error(`${field} has more than ${maxItems} items.`);
  return items.map(item => {
    if (!["string", "number"].includes(typeof item)) {
      throw new Error(`${field} must contain only strings.`);
    }
    return cleanImportedText(item, maxLength);
  }).filter(Boolean);
}

function cappedMinutes(value, field) {
  if (value === null || value === undefined || value === "") return null;
  const minutes = Math.round(Number(value));
  if (!Number.isFinite(minutes) || minutes < 0 || minutes > 7 * 24 * 60) {
    throw new Error(`${field} must be a number of minutes.`);
  }
  return minutes || null;
}

function sanitiseImportedRecipe(raw, capturedAt = "") {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error("Each imported recipe must be an object.");
  }
  const title = cleanImportedText(raw.title || raw.name, 300);
  if (!title) throw new Error("Imported recipe is missing a title.");
  const url = canonicaliseImportedUrl(raw.url || "");
  if (!url) throw new Error("Imported recipe URL must be a valid HTTPS URL.");
  const ingredients = cappedStringList(raw.ingredients, 200, 500, "ingredients");
  const method = cappedStringList(raw.method, 200, 2000, "method");
  const categories = [...new Set(cappedStringList(raw.categories, 30, 80, "categories"))];
  const explicitDiet = cappedStringList(raw.explicitDiet || raw.suitableForDiet, 10, 120, "explicitDiet");
  const source = sourceForHostname(new URL(url).hostname);
  const captured = cleanImportedText(raw.capturedAt || capturedAt, 40);
  return {
    id: localRecipeId(url),
    title,
    description: cleanImportedText(raw.description, 2000),
    url,
    image: canonicaliseImportedUrl(raw.image || ""),
    author: cleanImportedText(raw.author, 200),
    sourceId: source.id,
    sourceName: source.name,
    publishedAt: cleanImportedText(raw.publishedAt, 40),
    categories,
    yield: cleanImportedText(raw.yield, 100),
    prepMinutes: cappedMinutes(raw.prepMinutes, "prepMinutes"),
    cookMinutes: cappedMinutes(raw.cookMinutes, "cookMinutes"),
    totalMinutes: cappedMinutes(raw.totalMinutes, "totalMinutes"),
    ingredients,
    method,
    dietary: classifyDietaryJs(ingredients, explicitDiet),
    extractionStatus: ingredients.length && method.length ? "extracted"
      : ingredients.length || method.length ? "partial" : "metadata",
    extractionMethod: "browser-capture",
    browserImported: true,
    capturedAt: captured,
    lastCheckedAt: captured
  };
}

function recipeRichness(recipe) {
  const status = recipe.extractionStatus === "extracted" ? 2
    : recipe.extractionStatus === "partial" ? 1 : 0;
  return [status, (recipe.ingredients || []).length, (recipe.method || []).length];
}

function isRicher(candidate, current) {
  const a = recipeRichness(candidate);
  const b = recipeRichness(current);
  return a[0] > b[0] || (a[0] === b[0] && (a[1] > b[1] || (a[1] === b[1] && a[2] > b[2])));
}

function validateImportPayload(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new Error("Import payload must be a JSON object.");
  }
  if (payload.schemaVersion !== 1) throw new Error("Import payload schemaVersion must be 1.");
  if (!Array.isArray(payload.recipes) || !payload.recipes.length) {
    throw new Error("Import payload must contain a non-empty recipes list.");
  }
  if (payload.recipes.length > MAX_IMPORTED_RECIPES) {
    throw new Error(`Import payload has more than ${MAX_IMPORTED_RECIPES} recipes.`);
  }
  const byUrl = new Map();
  for (const item of payload.recipes) {
    const recipe = sanitiseImportedRecipe(item, payload.capturedAt || "");
    const current = byUrl.get(recipe.url);
    if (!current || !isRicher(current, recipe)) byUrl.set(recipe.url, recipe);
  }
  return [...byUrl.values()];
}

function mergeImportedRecipes(catalogue, imported) {
  const merged = [...catalogue];
  const indexByUrl = new Map();
  merged.forEach((recipe, index) => {
    const url = canonicaliseImportedUrl(recipe.url || "");
    if (url && !indexByUrl.has(url)) indexByUrl.set(url, index);
  });
  for (const recipe of imported) {
    const index = indexByUrl.get(recipe.url);
    if (index === undefined) {
      indexByUrl.set(recipe.url, merged.length);
      merged.push(recipe);
    } else if (isRicher(recipe, merged[index])) {
      // Keep the catalogue id/shard so existing links keep working.
      merged[index] = { ...recipe, id: merged[index].id, shard: merged[index].shard };
    }
  }
  return merged;
}

// Self-contained bookmarklet: runs on a recipe page the user has opened,
// extracts schema.org Recipe JSON-LD, and downloads + copies a CleanRecipe
// JSON payload.  It makes no external requests.  Keep it free of references
// to anything outside this function so its source can be used as a
// javascript: bookmark.
function bookmarkletMain(doc, win) {
  doc = doc || document;
  win = win || window;
  function clean(value, limit) {
    if (value === null || value === undefined) return "";
    if (Array.isArray(value)) value = value.join(" ");
    if (typeof value === "object") value = value.name || value.text || value.url || "";
    return String(value)
      .replace(/<[^>]+>/g, " ")
      .replace(/&nbsp;/gi, " ").replace(/&amp;/gi, "&").replace(/&lt;/gi, "<")
      .replace(/&gt;/gi, ">").replace(/&quot;/gi, '"').replace(/&#0?39;|&apos;/gi, "'")
      .replace(/\s+/g, " ").trim().slice(0, limit || 2000).trim();
  }
  function textList(value, limit) {
    if (value === null || value === undefined) return [];
    if (typeof value === "string") {
      return value.split(/\r?\n/).map(part => clean(part, limit)).filter(Boolean);
    }
    if (Array.isArray(value)) {
      var output = [];
      value.forEach(function (item) {
        if (item && typeof item === "object" && item.itemListElement !== undefined) {
          var section = clean(item.name, 120);
          textList(item.itemListElement, limit).forEach(function (step) {
            output.push(section ? section + ": " + step : step);
          });
        } else {
          output = output.concat(textList(item, limit));
        }
      });
      return output;
    }
    if (typeof value === "object") {
      if (value.itemListElement !== undefined) return textList(value.itemListElement, limit);
      var text = clean(value.text || value.name, limit);
      return text ? [text] : [];
    }
    var single = clean(value, limit);
    return single ? [single] : [];
  }
  function imageUrl(value) {
    if (Array.isArray(value)) {
      for (var i = 0; i < value.length; i += 1) {
        var found = imageUrl(value[i]);
        if (found) return found;
      }
      return "";
    }
    if (value && typeof value === "object") value = value.url || value.contentUrl || "";
    return clean(value, 2000);
  }
  function minutes(value) {
    if (value === null || value === undefined || value === "") return null;
    if (typeof value === "number") return Math.round(value) || null;
    var text = clean(value, 60);
    var iso = /^P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$/i.exec(text);
    if (iso && (iso[1] || iso[2] || iso[3] || iso[4])) {
      return Number(iso[1] || 0) * 1440 + Number(iso[2] || 0) * 60 +
        Number(iso[3] || 0) + Math.round(Number(iso[4] || 0) / 60) || null;
    }
    var total = 0, found = false, match;
    var pattern = /(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b/gi;
    while ((match = pattern.exec(text)) !== null) {
      found = true;
      total += Number(match[1]) * (/^h/i.test(match[2]) ? 60 : 1);
    }
    return found ? Math.round(total) || null : null;
  }
  function metaContent(selector) {
    var node = doc.querySelector ? doc.querySelector(selector) : null;
    return node ? clean(node.getAttribute ? node.getAttribute("content") : node.content, 2000) : "";
  }
  var candidates = [];
  function visit(node) {
    if (Array.isArray(node)) { node.forEach(visit); return; }
    if (!node || typeof node !== "object") return;
    var types = Array.isArray(node["@type"]) ? node["@type"] : [node["@type"]];
    var isRecipe = types.some(function (type) {
      return clean(type, 120).replace(/\/$/, "").split("/").pop().toLowerCase() === "recipe";
    });
    if (isRecipe) candidates.push(node);
    ["@graph", "mainEntity", "itemListElement", "item", "about"].forEach(function (key) {
      if (node[key] !== undefined) visit(node[key]);
    });
  }
  var scripts = doc.querySelectorAll
    ? doc.querySelectorAll('script[type="application/ld+json"]') : [];
  Array.prototype.forEach.call(scripts, function (script) {
    var text = String(script.textContent || "").trim();
    [text, text.replace(/,\s*([}\]])/g, "$1")].some(function (attempt) {
      try { visit(JSON.parse(attempt)); return true; } catch (error) { return false; }
    });
  });
  candidates.sort(function (a, b) {
    function score(node) {
      return textList(node.recipeIngredient || node.ingredients, 500).length * 2 +
        textList(node.recipeInstructions, 2000).length;
    }
    return score(b) - score(a);
  });
  var data = candidates[0] || {};
  var canonicalNode = doc.querySelector ? doc.querySelector('link[rel="canonical"]') : null;
  var pageUrl = (canonicalNode && canonicalNode.href) ||
    (doc.location && doc.location.href) || (win.location && win.location.href) || "";
  var dataUrl = clean(typeof data.url === "string" ? data.url :
    (data.mainEntityOfPage && (data.mainEntityOfPage["@id"] || data.mainEntityOfPage.url)) || "", 2000);
  var categories = [];
  ["recipeCategory", "recipeCuisine", "keywords"].forEach(function (key) {
    textList(data[key], 300).forEach(function (item) {
      item.split(/\s*,\s*/).forEach(function (part) {
        part = clean(part, 80);
        if (part && categories.indexOf(part) === -1) categories.push(part);
      });
    });
  });
  var recipe = {
    title: clean(data.name, 300) || clean(doc.title, 300) ||
      metaContent('meta[property="og:title"]'),
    description: clean(data.description, 2000) ||
      metaContent('meta[property="og:description"]') ||
      metaContent('meta[name="description"]'),
    url: dataUrl || pageUrl,
    image: imageUrl(data.image) || metaContent('meta[property="og:image"]'),
    author: clean(data.author, 200),
    publishedAt: clean(data.datePublished, 40),
    categories: categories.slice(0, 30),
    yield: clean(Array.isArray(data.recipeYield) ? data.recipeYield[0] : data.recipeYield, 100),
    prepMinutes: minutes(data.prepTime),
    cookMinutes: minutes(data.cookTime),
    totalMinutes: minutes(data.totalTime),
    ingredients: textList(data.recipeIngredient || data.ingredients, 500).slice(0, 200),
    method: textList(data.recipeInstructions, 2000).slice(0, 200),
    explicitDiet: textList(data.suitableForDiet, 120).map(function (item) {
      return item.replace(/\/$/, "").split("/").pop();
    }).slice(0, 10)
  };
  var payload = {
    schemaVersion: 1,
    capturedAt: new Date().toISOString(),
    recipes: [recipe]
  };
  var json = JSON.stringify(payload, null, 2);
  try {
    if (win.navigator && win.navigator.clipboard && win.navigator.clipboard.writeText) {
      win.navigator.clipboard.writeText(json);
    }
  } catch (error) { /* clipboard is best-effort; the download still happens */ }
  try {
    if (win.Blob && win.URL && win.URL.createObjectURL &&
        doc.createElement && doc.body && doc.body.appendChild) {
      var blob = new win.Blob([json], { type: "application/json" });
      var link = doc.createElement("a");
      link.href = win.URL.createObjectURL(blob);
      link.download = "cleanrecipe-" +
        (recipe.title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "recipe") +
        ".json";
      doc.body.appendChild(link);
      link.click();
      link.remove();
      win.URL.revokeObjectURL(link.href);
    }
  } catch (error) { /* download is best-effort; clipboard copy may have worked */ }
  if (win.alert) {
    win.alert("CleanRecipe captured: " + (recipe.title || "recipe") +
      "\nDownloaded as JSON and copied to the clipboard where allowed." +
      "\nImport it in CleanRecipe under Sources > Capture blocked recipes.");
  }
  return payload;
}

const BOOKMARKLET_CODE = `javascript:(${bookmarkletMain.toString()})();`;


// --- Meal planning & shopping list aggregation ---------------------------
// Ingredient lines are parsed into (quantity, unit family, normalised name)
// and summed across dishes, honouring each dish's multiplier.  Mass sums in
// grams, volume in millilitres, spoons in teaspoons (displayed as
// tablespoons where tidy), and count units (cloves, tins, onions...) only
// sum with the same unit.  A tin/can with a known weight counts as that
// weight, so "400g tin chickpeas" + "200g chickpeas" totals 600 g.
// Lines without a quantity show just the item name (no quantity text),
// and merge into a quantified item of the same name when one exists.

const SHOPPING_QTY = String.raw`(?:\d+\s+\d+\/\d+|\d+\s*[¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞]|\d+\/\d+|\d+(?:\.\d+)?|[¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞])`;
const SHOPPING_UNIT = String.raw`(?:fluid\s+ounces?|fl\.?\s*oz\.?|ounces?|oz\.?|pounds?|lbs?\.?|cups?|tablespoons?|tbsp\.?|teaspoons?|tsp\.?|pints?|quarts?|gallons?|kilograms?|kg|grams?|g|millilitres?|milliliters?|ml|litres?|liters?|l)`;
const COUNT_UNITS = {
  clove: "clove", cloves: "clove", tin: "tin", tins: "tin", can: "tin",
  cans: "tin", pack: "pack", packs: "pack", packet: "pack", packets: "pack",
  bunch: "bunch", bunches: "bunch", head: "head", heads: "head",
  slice: "slice", slices: "slice", sprig: "sprig", sprigs: "sprig",
  stalk: "stalk", stalks: "stalk", stick: "stick", sticks: "stick",
  piece: "piece", pieces: "piece", bulb: "bulb", bulbs: "bulb",
  punnet: "punnet", punnets: "punnet", bag: "bag", bags: "bag",
  jar: "jar", jars: "jar", bottle: "bottle", bottles: "bottle",
  carton: "carton", cartons: "carton", block: "block", blocks: "block",
  knob: "knob", knobs: "knob", pinch: "pinch", pinches: "pinch",
  handful: "handful", handfuls: "handful", sheet: "sheet", sheets: "sheet",
  leaf: "leaf", leaves: "leaf"
};
// Count units that also appear after the ingredient: "2 garlic cloves" is
// the same shopping item as "2 cloves garlic", and likewise thyme sprigs,
// celery sticks, lasagna sheets and so on.
const TRAILING_COUNT_UNITS = {
  clove: "clove", cloves: "clove", sprig: "sprig", sprigs: "sprig",
  slice: "slice", slices: "slice", sheet: "sheet", sheets: "sheet",
  stick: "stick", sticks: "stick", bunch: "bunch", bunches: "bunch",
  head: "head", heads: "head", bulb: "bulb", bulbs: "bulb",
  stalk: "stalk", stalks: "stalk", leaf: "leaf", leaves: "leaf"
};
// For these, the leaf is part of the ingredient's name, not a count unit.
const LEAF_INGREDIENTS = new Set([
  "bay", "curry", "lime", "kaffir lime", "spinach", "basil", "mint",
  "coriander", "parsley", "lettuce", "cabbage", "sage", "rocket"
]);

function splitTrailingCountUnit(rest) {
  const words = String(rest || "").split(/[,;]/)[0]
    .replace(/\([^)]*\)/g, " ").trim().split(/\s+/).filter(Boolean);
  if (words.length < 2 || words.length > 4) return null;
  const unit = TRAILING_COUNT_UNITS[words[words.length - 1].toLowerCase()];
  if (!unit) return null;
  const ingredient = words.slice(0, -1).join(" ");
  // "2 whole cloves" is the spice, not an inversion.
  if (/^(?:whole|fresh|dried|large|small)$/i.test(ingredient)) return null;
  if (unit === "leaf" && LEAF_INGREDIENTS.has(ingredient.toLowerCase())) {
    return null;
  }
  return { unit, ingredient };
}

// Water and ice come from the tap/freezer, not the shop.  Flavoured waters
// (coconut, rose, orange blossom) and water chestnuts are real shopping.
function isTapWaterName(name) {
  return /^(?:(?:boiling|cold|warm|hot|lukewarm|iced|tap|filtered)\s+)?water(?:\s+(?:for|to)\b.*)?$/.test(name) ||
    /^ice(?:\s+(?:cube|water))?$/.test(name);
}
const NAME_SYNONYMS = [
  [/\bgarbanzo beans?\b/g, "chickpeas"],
  [/\bscallions?\b/g, "spring onions"],
  [/\bzucchini\b/g, "courgette"],
  [/\beggplants?\b/g, "aubergine"],
  [/\bcilantro\b/g, "coriander"],
  [/\ball[- ]purpose flour\b/g, "plain flour"],
  [/\bwhole wheat flour\b/g, "wholemeal flour"],
  [/\bpowdered sugar\b/g, "icing sugar"],
  [/\bconfectioners'? sugar\b/g, "icing sugar"],
  [/\btomato paste\b/g, "tomato puree"],
  [/\byogurt\b/g, "yoghurt"]
];

function parseShoppingQuantity(text) {
  const value = String(text).trim();
  const attached = /^(\d+)\s*([¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞])$/.exec(value);
  if (attached) return Number(attached[1]) + FRACTIONS[attached[2]];
  return parseQuantity(value);
}

function singulariseWord(word) {
  if (/ies$/.test(word) && word.length > 3) return word.slice(0, -3) + "y";
  if (/(tomato|potato|mango)es$/.test(word)) return word.slice(0, -2);
  if (/leaves$/.test(word)) return word.slice(0, -3) + "f";
  if (/(ches|shes|sses|xes|zes)$/.test(word)) return word.slice(0, -2);
  if (/s$/.test(word) && !/(ss|us|is)$/.test(word)) return word.slice(0, -1);
  return word;
}

function pluraliseWord(word) {
  if (/[^aeiou]y$/.test(word)) return word.slice(0, -1) + "ies";
  if (/(tomato|potato|mango)$/.test(word)) return word + "es";
  if (/leaf$/.test(word)) return word.slice(0, -1) + "ves";
  if (/(ch|sh|s|x|z)$/.test(word)) return word + "es";
  return word + "s";
}

// Clean a name for display as the original variant in contributions:
// preparation notes and sizes go, but specifics such as "extra firm tofu",
// "vegan parmesan" or "frozen spinach" are kept.
function cleanIngredientVariant(raw) {
  let name = String(raw || "").toLowerCase()
    .normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
    .replace(/\([^)]*\)/g, " ")
    .split(/[,;]/)[0]
    .replace(/\b(to taste|for serving|for garnish|plus extra.*|divided|optional|as needed|if needed)\b/g, " ")
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9' -]/g, " ")
    .replace(/\s+/g, " ").trim();
  for (const [pattern, replacement] of NAME_SYNONYMS) {
    name = name.replace(pattern, replacement);
  }
  // Strip leading size/preparation words repeatedly, but keep product forms
  // such as "chopped tomatoes" and "crushed tomatoes" intact.
  for (let i = 0; i < 4; i += 1) {
    const before = name;
    name = name
      .replace(/^(?:finely|roughly|thinly|freshly|coarsely)\s+/, "")
      .replace(/^(?:diced|minced|grated|peeled|halved|quartered|sliced|shredded|crumbled|mashed|drained|rinsed)\s+/, "")
      .replace(/^(?:large|medium|small|fresh|cooked|tinned|canned|ripe|unripe|organic|free[- ]range|fairtrade)\s+/, "")
      .replace(/^of\s+/, "")
      .trim();
    if (/^(?:chopped|crushed)\s+/.test(name) &&
        !/^(?:chopped|crushed)\s+tomatoes?\b/.test(name)) {
      name = name.replace(/^(?:chopped|crushed)\s+/, "");
    }
    if (name === before) break;
  }
  // Strip preparation phrases anywhere after the ingredient itself, e.g.
  // "potatoes peeled and cut into 5cm chunks" or "onion finely chopped".
  name = name
    .replace(/\s+(?:peeled|chopped|diced|minced|grated|sliced|halved|quartered|crushed|drained|rinsed|trimmed|washed|scrubbed|torn|shredded|crumbled|mashed|blended|pureed|softened|melted|beaten|whisked|sifted|toasted|wilted|defrosted|thawed)(?:\s+.*)?$/, "")
    .replace(/\s+cut\s+into\b.*$/, "")
    .replace(/\s+in\s+(?:oil|water|brine|syrup)$/, "")
    .replace(/\s+/g, " ").trim();
  return name;
}

const ALTERNATIVE_HEAD_NOUNS = new Set([
  "potato", "potatoes", "onion", "onions", "cheese", "milk", "flour",
  "sugar", "oil", "rice", "bean", "beans", "tomato", "tomatoes",
  "pepper", "peppers", "mushroom", "mushrooms", "spinach", "tofu",
  "yoghurt", "cream", "butter", "pasta", "lentil", "lentils"
]);

// Generalise an ingredient to the item you would actually buy, so variants
// merge on the shopping list and waste is cut: firm/extra-firm tofu becomes
// tofu, vegan parmesan becomes parmesan, potato varieties become potatoes.
// Genuinely distinct products stay distinct: silken tofu, chickpea flour,
// coconut milk, chopped tomatoes, tomato puree, icing/brown sugar and
// plain/self-raising flour are not merged into their neighbours.
function canonicaliseIngredientName(raw) {
  let name = cleanIngredientVariant(raw);
  if (!name) return "";
  // "X or Y" alternatives: shop for the first/general term, borrowing the
  // head noun when the first term is only a variety ("maris piper or king
  // edward potatoes" -> potatoes; "red or white onion" -> red onion).
  const alternatives = name.split(/\s+or\s+|\s*\/\s*/).filter(Boolean);
  if (alternatives.length > 1) {
    name = alternatives[0];
    const secondWords = alternatives[1].split(" ");
    const head = secondWords[secondWords.length - 1];
    if (ALTERNATIVE_HEAD_NOUNS.has(head) &&
        !name.endsWith(` ${head}`) && name !== head &&
        singulariseWord(name.split(" ").pop()) !== singulariseWord(head)) {
      name = `${name} ${head}`;
    }
  }
  // Dietary/sourcing prefixes are the shopper's choice, not a separate item.
  for (let i = 0; i < 3; i += 1) {
    const before = name;
    name = name
      .replace(/^(?:vegan|vegetarian|plant[- ]based|dairy[- ]free)\s+/, "")
      .replace(/^(?:low[- ]sodium|low[- ]salt|reduced[- ]salt|low[- ]fat|reduced[- ]fat|unsweetened|sweetened)\s+/, "")
      .trim();
    if (name === before) break;
  }
  // Frozen vegetables merge with their fresh equivalent; the variant is
  // still shown in the contribution note.
  name = name.replace(/^frozen\s+/, "");
  const rules = [
    [/^(?:extra[- ]firm|firm|medium[- ]firm|medium|pressed) tofu$/, "tofu"],
    [/^(?:silken|soft) tofu$/, "silken tofu"],
    [/^baby spinach$/, "spinach"],
    [/^(?:baby )?(spinach|basil|mint|coriander|parsley) leaves$/, "$1"],
    [/^soft (?:light |dark )?brown sugar$/, "brown sugar"],
    [/^(?:light|dark) brown sugar$/, "brown sugar"],
    [/^muscovado sugar$/, "brown sugar"],
    [/^(?:caster|granulated|white|golden caster) sugar$/, "sugar"],
    [/^parmesan cheese$/, "parmesan"],
    [/^(cheddar|mozzarella|feta|halloumi|ricotta|mascarpone|gruyere|emmental|brie|camembert) cheese$/, "$1"],
    [/^(?:whole|skimmed|semi[- ]skimmed|full[- ]fat) milk$/, "milk"],
    [/^(?:unsalted|salted) butter$/, "butter"],
    [/^(?:extra virgin|virgin) olive oil$/, "olive oil"],
    [/^(?:natural|plain) yoghurt$/, "yoghurt"],
    [/^strong (?:white )?(?:bread )?flour$/, "bread flour"],
    [/^self raising flour$/, "self-raising flour"]
  ];
  for (const [pattern, replacement] of rules) {
    if (pattern.test(name)) name = name.replace(pattern, replacement);
  }
  // Potato and tomato varieties generalise; sweet potatoes and product
  // forms such as chopped tomatoes do not.
  if (/^(?!sweet\b).*\bpotatoes?$/.test(name)) name = "potato";
  if (/^(?:cherry|plum|baby plum|vine|beefsteak|heirloom|ripe) tomatoes?$/.test(name)) {
    name = "tomato";
  }
  const words = name.split(" ");
  words[words.length - 1] = singulariseWord(words[words.length - 1]);
  return words.join(" ");
}

function normaliseIngredientName(raw) {
  return canonicaliseIngredientName(raw);
}

const PLURAL_BY_WEIGHT = new Set([
  "chickpea", "bean", "lentil", "pea", "oat", "noodle", "potato", "tomato",
  "mushroom", "carrot", "onion", "nut", "walnut", "almond", "hazelnut",
  "pecan", "raisin", "sultana", "olive", "berry", "cherry", "strawberry",
  "blueberry", "raspberry", "blackberry", "grape", "breadcrumb", "herb"
]);

function shoppingDisplayName(normalised, family, amount, unit = "") {
  const words = normalised.split(" ");
  const last = words[words.length - 1];
  const plural = (family === "count" && unit) ? false
    : family === "count" ? amount > 1
    : family === "as-needed" ? PLURAL_BY_WEIGHT.has(last)
    : PLURAL_BY_WEIGHT.has(last);
  if (plural) words[words.length - 1] = pluraliseWord(last);
  return words.join(" ");
}

function formatShoppingAmount(amount, family) {
  if (family === "mass" && amount >= 1000) {
    return `${formatNumber(Math.round(amount / 10) / 100)} kg`;
  }
  if (family === "volume" && amount >= 1000) {
    return `${formatNumber(Math.round(amount / 10) / 100)} l`;
  }
  if (family === "mass") return `${formatNumber(Math.round(amount))} g`;
  if (family === "volume") return `${formatNumber(Math.round(amount))} ml`;
  if (family === "spoon") {
    if (amount >= 3 && Math.abs(amount / 3 - Math.round(amount / 3)) < 0.01) {
      return `${formatNumber(amount / 3)} tbsp`;
    }
    return `${formatNumber(Math.round(amount * 100) / 100)} tsp`;
  }
  return formatNumber(Math.round(amount * 100) / 100);
}

// Parse one ingredient line at a multiplier.  Returns null for headings,
// otherwise { name, family, unit, amount } where amount is grams (mass),
// millilitres (volume), teaspoons (spoon), a count (count, with unit), or
// null (no quantity; internal family "as-needed").
function parseShoppingIngredient(line, multiplier = 1) {
  let text = String(line || "").replace(/\s+/g, " ").trim()
    .replace(/^[-•*]\s*/, "");
  if (!text) return null;
  // Section labels from recipe cards: "Sauce: 200 g beans".
  const label = /^[^:]{1,40}:\s*(?=\d|[¼½¾⅓⅔⅛])/.exec(text);
  if (label) text = text.slice(label[0].length);
  if (/^(for|to make|ingredients?)\b[^,]*:?$/i.test(text) || /:$/.test(text)) {
    return null;
  }
  // Parenthetical weight, e.g. "1 can chickpeas (400g)".
  let parenWeight = null;
  const paren = new RegExp(
    String.raw`\(\s*(?:about\s+|approx\.?\s*)?(${SHOPPING_QTY})\s*(${SHOPPING_UNIT})\b[^)]*\)`, "i")
    .exec(text);
  if (paren) {
    parenWeight = metricValue(parseShoppingQuantity(paren[1]), paren[2], text);
  }
  const finish = (amount, family, unit, rawName, variantRaw) => {
    const name = canonicaliseIngredientName(rawName);
    if (!name || isTapWaterName(name)) return null;
    return { name, variant: cleanIngredientVariant(variantRaw || rawName),
      family, unit: unit || "", amount };
  };
  const finishCount = (quantity, rest) => {
    const countMatch = /^([a-z]+)\s+(?:of\s+)?(.+)$/i.exec(rest);
    if (countMatch && COUNT_UNITS[countMatch[1].toLowerCase()]) {
      return finish(quantity, "count",
        COUNT_UNITS[countMatch[1].toLowerCase()], countMatch[2]);
    }
    const trailing = splitTrailingCountUnit(rest);
    if (trailing) {
      return finish(quantity, "count", trailing.unit, trailing.ingredient,
        trailing.ingredient);
    }
    return finish(quantity, "count", "", rest);
  };
  let match;
  // "1 x 400g tin chickpeas" / "2 x 400 g cans chopped tomatoes"
  match = new RegExp(
    String.raw`^(${SHOPPING_QTY})\s*[x×]\s*(${SHOPPING_QTY})\s*(${SHOPPING_UNIT})\s+(?:tins?|cans?|packs?|packets?|jars?|bottles?|cartons?|bags?)?\s*(.+)$`, "i")
    .exec(text);
  if (match) {
    const converted = metricValue(
      parseShoppingQuantity(match[1]) * parseShoppingQuantity(match[2]) * multiplier,
      match[3], text);
    if (converted) {
      return finish(converted[0], converted[1] === "g" ? "mass" : "volume",
        converted[1], match[4]);
    }
  }
  // "400g tin chickpeas" / "400 g can of chickpeas"
  match = new RegExp(
    String.raw`^(${SHOPPING_QTY})\s*(${SHOPPING_UNIT})\s+(?:tins?|cans?|packs?|packets?|jars?|bottles?|cartons?|bags?)\s+(?:of\s+)?(.+)$`, "i")
    .exec(text);
  if (match) {
    const converted = metricValue(
      parseShoppingQuantity(match[1]) * multiplier, match[2], text);
    if (converted) {
      return finish(converted[0], converted[1] === "g" ? "mass" : "volume",
        converted[1], match[3]);
    }
  }
  // "1 can chickpeas (400g)" / "1 tin (400g) chickpeas"
  match = new RegExp(
    String.raw`^(${SHOPPING_QTY})\s+(tins?|cans?|packs?|packets?|jars?|bottles?|cartons?|bags?)\s+(?:of\s+)?(.+)$`, "i")
    .exec(text);
  if (match && parenWeight) {
    const total = parenWeight[0] * parseShoppingQuantity(match[1]) * multiplier;
    return finish(total, parenWeight[1] === "g" ? "mass" : "volume",
      parenWeight[1], match[3]);
  }
  // General quantity, optional range (shop for the upper end), optional unit.
  match = new RegExp(
    String.raw`^(?:about\s+|approx\.?\s*|around\s+)?(${SHOPPING_QTY})(?:\s*(?:-|–|—|to)\s*(${SHOPPING_QTY}))?\s*(${SHOPPING_UNIT})?\b\s*(.*)$`, "i")
    .exec(text);
  if (match && match[4] !== undefined && (match[3] || match[4].trim())) {
    const quantity = parseShoppingQuantity(match[2] || match[1]) * multiplier;
    const rest = match[4].trim();
    if (match[3]) {
      const unit = match[3].toLowerCase().replace(/\./g, "");
      if (/^(tbsp|tablespoons?)$/.test(unit)) {
        return finish(quantity * 3, "spoon", "tsp", rest);
      }
      if (/^(tsp|teaspoons?)$/.test(unit)) {
        return finish(quantity, "spoon", "tsp", rest);
      }
      const converted = metricValue(quantity, match[3], text);
      if (converted) {
        return finish(converted[0], converted[1] === "g" ? "mass" : "volume",
          converted[1], rest);
      }
    }
    if (rest) return finishCount(quantity, rest);
  }
  // "half a lemon", "a pinch of salt", "one onion"
  match = /^(half|a|an|one|two|three|four|five|six)\s+(.+)$/i.exec(text);
  if (match) {
    const words = { half: 0.5, a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6 };
    const quantity = words[match[1].toLowerCase()] * multiplier;
    const rest = match[2].replace(/^a\s+/i, "").trim();
    return finishCount(quantity, rest);
  }
  // No quantity: name only, no quantity text.
  return finish(null, "as-needed", "", text);
}

function aggregateShoppingList(dishes, manualItems = []) {
  const byKey = new Map();
  const add = (parsed, dishTitle, dishId = "") => {
    if (!parsed) return;
    const key = `${parsed.family}|${parsed.unit}|${parsed.name}`;
    let item = byKey.get(key);
    if (!item) {
      item = {
        key, name: parsed.name, family: parsed.family, unit: parsed.unit,
        amount: parsed.family === "as-needed" ? null : 0, contributions: [],
        variants: []
      };
      byKey.set(key, item);
    }
    if (parsed.amount !== null) item.amount += parsed.amount;
    const variant = parsed.variant || "";
    const variantSingular = variant
      ? variant.split(" ").map((word, index, words) =>
          index === words.length - 1 ? singulariseWord(word) : word).join(" ")
      : "";
    const showVariant = variant && variant !== parsed.name &&
      variantSingular !== parsed.name;
    if (showVariant && !item.variants.includes(variant)) {
      item.variants.push(variant);
    }
    const amountText = parsed.family === "as-needed" ? ""
      : parsed.family === "count"
        ? `${formatShoppingAmount(parsed.amount, "count")}${parsed.unit ? ` ${parsed.unit}${parsed.amount === 1 ? "" : "s"}` : ""}`
        : formatShoppingAmount(parsed.amount, parsed.family);
    item.contributions.push({
      title: dishTitle,
      dishId: dishId || "",
      amountText: showVariant
        ? (amountText ? `${amountText} (${variant})` : `(${variant})`)
        : amountText
    });
  };
  for (const dish of dishes || []) {
    const multiplier = Number(dish.multiplier) > 0 ? Number(dish.multiplier) : 1;
    for (const line of dish.ingredients || []) {
      add(parseShoppingIngredient(line, multiplier), dish.title || "Recipe", dish.id || "");
    }
  }
  for (const line of manualItems || []) {
    add(parseShoppingIngredient(line, 1), "Added manually");
  }
  // A quantity-free mention of an item that also has a summed quantity
  // (e.g. "parmesan" in one dish, "50 g parmesan" in another) folds into
  // the quantified item rather than listing twice.
  const quantifiedByName = new Map();
  for (const item of byKey.values()) {
    if (item.family !== "as-needed" && !quantifiedByName.has(item.name)) {
      quantifiedByName.set(item.name, item);
    }
  }
  const items = [];
  for (const item of byKey.values()) {
    const quantified = item.family === "as-needed"
      ? quantifiedByName.get(item.name) : null;
    if (quantified) {
      quantified.contributions.push(...item.contributions);
      for (const variant of item.variants) {
        if (!quantified.variants.includes(variant)) {
          quantified.variants.push(variant);
        }
      }
    } else {
      items.push(item);
    }
  }
  for (const item of items) {
    const displayName = shoppingDisplayName(item.name, item.family, item.amount, item.unit);
    if (item.family === "as-needed") {
      item.line = displayName;
    } else if (item.family === "count") {
      const unitText = item.unit
        ? ` ${item.amount === 1 ? item.unit : pluraliseWord(item.unit)}` : "";
      item.line = `${formatShoppingAmount(item.amount, "count")}${unitText} ${displayName}`;
    } else {
      item.line = `${formatShoppingAmount(item.amount, item.family)} ${displayName}`;
    }
    item.displayName = displayName;
  }
  const familyOrder = { mass: 0, volume: 1, spoon: 2, count: 3, "as-needed": 4 };
  items.sort((a, b) => familyOrder[a.family] - familyOrder[b.family] ||
    a.name.localeCompare(b.name, "en-GB"));
  return items;
}

const BRING_LIST_PAGE_URL =
  "https://shamrayev365.github.io/Recipe-Scraper/data/bring-shopping-list.html";
const BRING_DEEPLINK_URL = "https://api.getbring.com/rest/bringrecipes/deeplink" +
  `?url=${encodeURIComponent(BRING_LIST_PAGE_URL)}&source=web`;

// Structured name/spec for direct-to-Bring: Bring matches itemId against
// its catalogue (capitalised names match best) and shows spec as the
// quantity detail, so the unit must not be duplicated in the name.
function bringItemFor(item) {
  const name = item.displayName || item.name;
  let spec = "";
  if (item.family === "as-needed") {
    spec = "";
  } else if (item.family === "count") {
    spec = item.unit
      ? `${formatShoppingAmount(item.amount, "count")} ` +
        `${item.amount === 1 ? item.unit : pluraliseWord(item.unit)}`
      : formatShoppingAmount(item.amount, "count");
  } else {
    spec = formatShoppingAmount(item.amount, item.family);
  }
  return { name: name.charAt(0).toUpperCase() + name.slice(1), spec };
}

function bringListPayload(items) {
  return {
    schemaVersion: 1,
    title: "CleanRecipe shopping list",
    items: items.map(item => item.line),
    bringItems: items.map(bringItemFor)
  };
}

// OurGroceries web "Import items" accepts one item per line, or CSV.
// The text form is the safest paste; the CSV carries dish contributions
// (including original variants) in the note column.
function ourGroceriesText(items) {
  return items.map(item => item.line).join("\n");
}

function csvField(value) {
  let text = String(value || "");
  if (/^[=+\-@]/.test(text)) text = `'${text}`;
  return `"${text.replace(/"/g, '""')}"`;
}

function ourGroceriesCsv(items) {
  const rows = [["Item", "Category", "Note"]];
  for (const item of items) {
    rows.push([item.line, "",
      item.contributions.map(c =>
        c.amountText ? `${c.title}: ${c.amountText}` : c.title).join("; ")]);
  }
  return rows.map(row => row.map(csvField).join(",")).join("\n") + "\n";
}

// --- Bridge Worker (Bring one-tap + OurGroceries backup) -------------
function encodeBase64Url(text) {
  const bytes = new TextEncoder().encode(text);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_")
    .replace(/=+$/, "");
}

function normaliseWorkerUrl(value) {
  const text = String(value || "").trim().replace(/\/+$/, "");
  if (!text) return "";
  try {
    const url = new URL(text);
    if (url.protocol !== "https:") return "";
    return (url.origin + url.pathname).replace(/\/+$/, "");
  } catch (_error) {
    return "";
  }
}

// New families create a household on this bridge with one tap; they
// never see Cloudflare or keys.  The original household keeps using
// its own saved workerUrl + key exactly as before.
const DEFAULT_BRIDGE_WORKER_URL =
  "https://cleanrecipe-bridge.james-m-hirst.workers.dev";

function cleanBridgeSettings(value) {
  const source = value && typeof value === "object" ? value : {};
  const householdId = String(source.householdId || "").trim().slice(0, 64);
  return {
    workerUrl: normaliseWorkerUrl(source.workerUrl),
    key: String(source.key || "").trim().slice(0, 200),
    householdId: /^[A-Za-z0-9_-]{16,64}$/.test(householdId)
      ? householdId : "",
    householdToken: String(source.householdToken || "")
      .trim().slice(0, 200),
    syncEnabled: source.syncEnabled === true
  };
}

function bringBridgePageUrl(workerUrl, items) {
  const base = normaliseWorkerUrl(workerUrl);
  if (!base) return "";
  const payload = {
    title: "CleanRecipe shopping list",
    items: items.map(item => item.line)
  };
  return `${base}/bring/${encodeBase64Url(JSON.stringify(payload))}`;
}

function bringBridgeDeeplink(workerUrl, items) {
  const pageUrl = bringBridgePageUrl(workerUrl, items);
  if (!pageUrl) return "";
  return "https://api.getbring.com/rest/bringrecipes/deeplink" +
    `?url=${encodeURIComponent(pageUrl)}&source=web`;
}

function ourGroceriesPayload(items) {
  return { items: items.map(item => bringItemFor(item)) };
}

// --- Household shared sync --------------------------------------------
// A household acts as a single user: meal
// plan, manual items, Got (excluded) items and favourites live in one
// state document on the Worker (Cloudflare KV).  Local storage stays
// as the offline cache; last write wins by updatedAt (ms epoch).

function cleanHouseholdState(value) {
  const source = value && typeof value === "object" ? value : {};
  const plan = source.mealPlan && typeof source.mealPlan === "object"
    ? source.mealPlan : {};
  const dishes = (Array.isArray(plan.dishes) ? plan.dishes : [])
    .slice(0, 50)
    .filter(dish => dish && typeof dish.title === "string" &&
      Array.isArray(dish.ingredients))
    .map(dish => ({
      id: cleanImportedText(dish.id, 100),
      title: cleanImportedText(dish.title, 300),
      sourceName: cleanImportedText(dish.sourceName, 120),
      url: isHttpsUrl(dish.url || "") ? dish.url : "",
      multiplier: Math.min(20, Math.max(0.1, Number(dish.multiplier) || 1)),
      ingredients: dish.ingredients.slice(0, 200)
        .map(line => cleanImportedText(line, 500)).filter(Boolean)
    }))
    .filter(dish => dish.title && dish.ingredients.length);
  const manualSource = Array.isArray(plan.manual)
    ? plan.manual : source.manualItems;
  const manual = (Array.isArray(manualSource) ? manualSource : [])
    .slice(0, 100).map(line => cleanImportedText(line, 200)).filter(Boolean);
  const excludedSource = Array.isArray(plan.excluded) ? plan.excluded
    : (Array.isArray(source.excluded) ? source.excluded : source.got);
  const excluded = (Array.isArray(excludedSource) ? excludedSource : [])
    .slice(0, 500).map(key => cleanImportedText(key, 200)).filter(Boolean);
  let updatedAt = Number(source.updatedAt);
  if (!Number.isFinite(updatedAt) || updatedAt < 0) {
    updatedAt = Date.parse(String(source.updatedAt || "")) || 0;
  }
  return {
    version: 1,
    updatedAt: Math.floor(updatedAt),
    mealPlan: { dishes, manual, excluded },
    manualItems: manual,
    excluded,
    favourites: cleanFavouriteIds(source.favourites)
  };
}

function householdStateFromLocal(mealPlan, favourites, updatedAt) {
  return cleanHouseholdState({
    version: 1,
    updatedAt: updatedAt || 0,
    mealPlan: mealPlan || { dishes: [], manual: [], excluded: [] },
    favourites: favourites || []
  });
}

// Last-write-wins merge: the newer updatedAt takes the whole state.
function mergeHouseholdState(local, remote) {
  const cleanLocal = cleanHouseholdState(local);
  if (!remote) return cleanLocal;
  const cleanRemote = cleanHouseholdState(remote);
  return cleanRemote.updatedAt > cleanLocal.updatedAt
    ? cleanRemote : cleanLocal;
}

function householdStateUrl(workerUrl) {
  const base = normaliseWorkerUrl(workerUrl);
  return base ? `${base}/household/state` : "";
}

// Invite link carries bridge URL + key in the URL fragment, which is
// never sent to a server.  It is still a password: anyone holding the
// link can read and overwrite the shared plan.
function householdSyncReady(settings) {
  const clean = cleanBridgeSettings(settings);
  return Boolean(clean.syncEnabled && clean.workerUrl &&
    (clean.key || (clean.householdId && clean.householdToken)));
}

function householdAuthHeaders(settings) {
  const clean = cleanBridgeSettings(settings);
  if (clean.householdId && clean.householdToken) {
    return {
      "x-household-id": clean.householdId,
      "x-household-token": clean.householdToken
    };
  }
  return { "x-cleanrecipe-key": clean.key };
}

// Invite link carries the household credentials in the URL fragment,
// which is never sent to a server.  It is still a password: anyone
// holding the link can read and overwrite the shared plan.  New
// households share id + token (never the legacy key, even if this
// browser also has one saved); the original household's old-format
// bridge + key links keep working unchanged.
function householdInviteLink(baseUrl, settings) {
  const clean = cleanBridgeSettings(settings);
  const base = String(baseUrl || "").split("#")[0];
  if (!base || !clean.workerUrl) return "";
  let params;
  if (clean.householdId && clean.householdToken) {
    params = new URLSearchParams({
      bridge: clean.workerUrl, household: clean.householdId,
      token: clean.householdToken, sync: "1"
    });
  } else if (clean.key) {
    params = new URLSearchParams({
      bridge: clean.workerUrl, key: clean.key, sync: "1"
    });
  } else {
    return "";
  }
  return `${base}#/settings?${params}`;
}

function parseHouseholdInvite(hash) {
  const text = String(hash || "");
  const queryIndex = text.indexOf("?");
  if (queryIndex < 0) return null;
  if (!text.slice(0, queryIndex).startsWith("#/settings") &&
      !text.slice(0, queryIndex).startsWith("#/meal-plan")) return null;
  const params = new URLSearchParams(text.slice(queryIndex + 1));
  const settings = cleanBridgeSettings({
    workerUrl: params.get("bridge") || "",
    key: params.get("key") || "",
    householdId: params.get("household") || "",
    householdToken: params.get("token") || "",
    syncEnabled: params.get("sync") === "1"
  });
  return settings.workerUrl &&
    (settings.key || (settings.householdId && settings.householdToken))
    ? settings : null;
}

// --- Suggested Recipes -------------------------------------------------
// Suggestions use up likely leftovers from the meal plan: ingredients
// where the planned quantity is less than a whole purchasable pack or
// whole item (half a tofu block, part of a bag of spinach, half a
// lemon).  Pack sizes are heuristics for typical UK supermarket packs;
// dry store-cupboard staples are excluded because they keep.  Candidate
// recipes are matched by canonical ingredient name (the same
// generalisation as the shopping list, so vegan parmesan matches
// parmesan and firm tofu matches tofu, while silken tofu stays
// distinct), ranked by leftover/common-ingredient score, then by
// favourite status.

const STAPLE_NAME = /\b(flour|sugar|rice|pasta|spaghetti|noodle|oat|oil|vinegar|soy sauce|salt|black pepper|white pepper|pepper flake|chilli flake|chili flake|spice|stock cube|stock powder|cocoa|baking powder|baking soda|bicarbonate|yeast|coffee|tea bag|lentil|couscous|bulgur|quinoa|breadcrumb|panko|raisin|sultana|honey|syrup|peanut butter|tahini|jam|ketchup|mayonnaise|mustard|curry powder|paprika|cumin|turmeric|cinnamon|garam masala|dried|desiccated|vanilla|cornflour|cornstarch|polenta|semolina)\b/;

function isStapleIngredient(name) {
  return STAPLE_NAME.test(name) ||
    /^(salt|pepper|water|ice)$/.test(name);
}

// pack = typical purchasable quantity in the item's family units
// (grams, millilitres or count).  weight favours perishables.
const LEFTOVER_PACKS = [
  { names: ["tofu"], family: "mass", pack: 400, weight: 1.3 },
  { names: ["silken tofu"], family: "mass", pack: 300, weight: 1.3 },
  { names: ["tempeh"], family: "mass", pack: 200, weight: 1.2 },
  { names: ["chickpea", "black bean", "kidney bean", "butter bean",
      "cannellini bean", "mixed bean", "baked bean", "chopped tomato",
      "crushed tomato", "passata"], family: "mass", pack: 400, weight: 0.9 },
  { names: ["coconut milk"], family: "volume", pack: 400, weight: 1.0 },
  { names: ["coconut milk"], family: "mass", pack: 400, weight: 1.0 },
  { names: ["spinach", "kale", "rocket", "salad", "mixed salad",
      "watercress"], family: "mass", pack: 200, weight: 1.5 },
  { names: ["mushroom"], family: "mass", pack: 300, weight: 1.4 },
  { names: ["carrot", "parsnip", "courgette", "aubergine", "pepper",
      "red pepper", "green pepper", "yellow pepper", "orange pepper"],
    family: "mass", pack: 500, weight: 1.2 },
  { names: ["potato", "sweet potato", "onion", "red onion"],
    family: "mass", pack: 1000, weight: 0.7 },
  { names: ["tomato", "cherry tomato"], family: "mass", pack: 400, weight: 1.3 },
  { names: ["broccoli"], family: "mass", pack: 500, weight: 1.3 },
  { names: ["cauliflower", "cabbage", "red cabbage", "lettuce"],
    family: "mass", pack: 800, weight: 1.3 },
  { names: ["yoghurt", "greek yoghurt", "coconut yoghurt", "soy yoghurt"],
    family: "mass", pack: 500, weight: 1.1 },
  { names: ["yoghurt", "greek yoghurt"], family: "volume", pack: 500, weight: 1.1 },
  { names: ["parmesan", "feta", "halloumi", "ricotta", "mascarpone",
      "cream cheese", "goat cheese"], family: "mass", pack: 200, weight: 0.9 },
  { names: ["cheddar", "cheese", "mozzarella"], family: "mass", pack: 350, weight: 0.9 },
  { names: ["mozzarella"], family: "mass", pack: 125, weight: 1.1 },
  { names: ["butter", "vegan butter", "margarine"], family: "mass", pack: 250, weight: 0.8 },
  { names: ["cream", "double cream", "single cream", "sour cream",
      "creme fraiche"], family: "volume", pack: 300, weight: 1.2 },
  { names: ["milk", "oat milk", "soy milk", "almond milk"],
    family: "volume", pack: 1000, weight: 0.8 },
  { names: ["bread", "sourdough"], family: "mass", pack: 800, weight: 1.1 },
  { names: ["hummus"], family: "mass", pack: 200, weight: 1.2 },
  { names: ["pesto"], family: "mass", pack: 190, weight: 0.8 },
  { names: ["ginger"], family: "mass", pack: 100, weight: 0.9 },
  { names: ["basil", "coriander", "parsley", "mint", "dill", "chive",
      "spring onion"], family: "mass", pack: 30, weight: 1.4 },
  // Whole produce bought by count: using half leaves half.
  { names: ["lemon", "lime", "onion", "red onion", "pepper", "red pepper",
      "green pepper", "yellow pepper", "orange pepper", "aubergine",
      "courgette", "avocado", "apple", "banana", "orange", "carrot",
      "parsnip", "tomato", "potato", "sweet potato", "cucumber", "leek",
      "celery", "fennel", "mango", "pear", "peach", "nectarine"],
    family: "count", unit: "", pack: 1, weight: 1.25 },
  { names: ["cabbage", "red cabbage", "cauliflower", "broccoli",
      "lettuce", "garlic"], family: "count", unit: "head", pack: 1, weight: 1.3 },
  { names: ["cabbage", "red cabbage", "cauliflower", "broccoli", "lettuce"],
    family: "count", unit: "", pack: 1, weight: 1.3 },
  { names: ["basil", "coriander", "parsley", "mint", "dill", "thyme",
      "rosemary", "sage", "chive", "spring onion"],
    family: "count", unit: "bunch", pack: 1, weight: 1.4 },
  { names: ["thyme", "rosemary", "sage", "parsley", "coriander", "mint",
      "basil", "dill"], family: "count", unit: "sprig", pack: 6, weight: 1.2 },
  { names: ["garlic"], family: "count", unit: "clove", pack: 10, weight: 0.7 },
  { names: ["garlic"], family: "count", unit: "bulb", pack: 1, weight: 0.9 },
  { names: ["tortilla", "wrap"], family: "count", unit: "", pack: 8, weight: 1.0 },
  { names: ["pitta", "pita", "naan", "flatbread"],
    family: "count", unit: "", pack: 4, weight: 1.0 },
  { names: ["bagel", "bread roll", "roll", "bun", "burger bun"],
    family: "count", unit: "", pack: 4, weight: 1.0 },
  { names: ["tofu", "silken tofu"], family: "count", unit: "block", pack: 1, weight: 1.3 },
  { names: ["spinach", "kale", "salad"], family: "count", unit: "bag", pack: 1, weight: 1.5 }
];

function leftoverPackFor(item) {
  if (!item || isStapleIngredient(item.name)) return null;
  let best = null;
  for (const rule of LEFTOVER_PACKS) {
    if (rule.family !== item.family || !rule.names.includes(item.name)) continue;
    if (rule.unit !== undefined && rule.unit !== (item.unit || "")) continue;
    // Prefer the smallest pack that fits the rule set (e.g. mozzarella).
    if (!best || rule.pack < best.pack) best = rule;
  }
  return best;
}

function formatLeftoverAmount(entry) {
  if (entry.family === "count") {
    const amount = formatShoppingAmount(entry.leftoverAmount, "count");
    return entry.unit
      ? `${amount} ${entry.leftoverAmount === 1 ? entry.unit : pluraliseWord(entry.unit)}`
      : amount;
  }
  return formatShoppingAmount(entry.leftoverAmount, entry.family);
}

// From aggregated shopping items, work out likely leftovers.  Every
// non-staple item is also a "common" ingredient worth matching, but
// only items with a pack heuristic and a part-used pack count as
// leftovers.  Spoon quantities are almost always staples/seasoning.
function computeLeftovers(items) {
  const entries = [];
  for (const item of items || []) {
    if (!item || !item.name || item.family === "spoon") continue;
    if (isStapleIngredient(item.name)) continue;
    const rule = leftoverPackFor(item);
    let leftoverAmount = 0;
    let leftoverFraction = 0;
    if (rule && item.amount !== null && item.amount > 0) {
      const remainder = item.amount % rule.pack;
      const tolerance = Math.max(0.01, rule.pack * 0.01);
      if (remainder > tolerance && rule.pack - remainder > tolerance) {
        leftoverAmount = rule.pack - remainder;
        leftoverFraction = leftoverAmount / rule.pack;
      }
    }
    entries.push({
      name: item.name,
      displayName: item.displayName || item.name,
      family: item.family,
      unit: item.unit || "",
      plannedAmount: item.amount,
      packSize: rule ? rule.pack : null,
      leftoverAmount,
      leftoverFraction,
      isLeftover: leftoverAmount > 0,
      weight: rule ? rule.weight : 0.8
    });
  }
  entries.sort((a, b) =>
    (b.isLeftover - a.isLeftover) ||
    (b.weight * b.leftoverFraction - a.weight * a.leftoverFraction) ||
    a.name.localeCompare(b.name, "en-GB"));
  return entries;
}

function escapeRegExp(text) {
  return String(text).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function normaliseCandidateText(text) {
  let value = String(text || "").toLowerCase()
    .normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
    .replace(/[-_/]/g, " ")
    .replace(/\s+/g, " ");
  for (const [pattern, replacement] of NAME_SYNONYMS) {
    value = value.replace(pattern, replacement);
  }
  return value;
}

// Phrases that would otherwise false-match a plainer ingredient name.
const MISLEADING_PHRASES = {
  tofu: [/\b(?:silken|soft) tofu\b/g],
  milk: [/\b(?:coconut|oat|soy|almond|rice|cashew|hazelnut) milk\b/g],
  tomato: [/\b(?:chopped|crushed|tinned|canned) tomatoes?\b/g,
    /\btomato (?:puree|paste)\b/g],
  pepper: [/\b(?:black|white) pepper\b/g, /\bpepper flakes?\b/g,
    /\b(?:chilli|chili) pepper\b/g],
  onion: [/\bspring onions?\b/g],
  cheese: [/\b(?:cream|goat) cheese\b/g],
  cream: [/\bcream cheese\b/g, /\bcoconut cream\b/g],
  spinach: [],
  bean: [/\b(?:black|kidney|butter|cannellini|baked|mixed|green) beans?\b/g]
};

const candidateNameRegexCache = new Map();

function candidateNameRegex(name) {
  let regex = candidateNameRegexCache.get(name);
  if (regex) return regex;
  const words = name.split(" ");
  const variants = new Set([name]);
  const plural = [...words];
  plural[plural.length - 1] = pluraliseWord(plural[plural.length - 1]);
  variants.add(plural.join(" "));
  // "parmesan cheese" in a candidate still uses parmesan, etc.
  if (words.length === 1) variants.add(`${name} cheese`);
  regex = new RegExp(
    `(?<![a-z])(?:${[...variants].map(escapeRegExp).join("|")})(?![a-z])`);
  candidateNameRegexCache.set(name, regex);
  return regex;
}

function normalisedTextMatchesName(haystack, name) {
  if (!haystack.includes(name.split(" ")[0])) return false;
  let text = haystack;
  for (const pattern of MISLEADING_PHRASES[name] || []) {
    text = text.replace(pattern, " ");
  }
  return candidateNameRegex(name).test(text);
}

function candidateTextMatchesName(text, name) {
  return normalisedTextMatchesName(normaliseCandidateText(text), name);
}

// Match one candidate recipe against leftover/common entries.  Uses
// parsed ingredient lines when available (quantities known), otherwise
// the search index's ingredientText (names only).
const candidateTextCache = new WeakMap();
const candidateParsedCache = new WeakMap();

function matchCandidateIngredients(recipe, entries) {
  const byName = new Map();
  const consider = (entry, candidateAmount) => {
    const current = byName.get(entry.name);
    const score = scoreLeftoverMatch(entry, candidateAmount);
    if (!current || score > current.score) {
      byName.set(entry.name, { entry, candidateAmount, score });
    }
  };
  if (Array.isArray(recipe.ingredients) && recipe.ingredients.length) {
    let parsed = candidateParsedCache.get(recipe);
    if (!parsed) {
      parsed = recipe.ingredients
        .map(line => parseShoppingIngredient(line, 1)).filter(Boolean);
      candidateParsedCache.set(recipe, parsed);
    }
    for (const entry of entries) {
      let amount = null;
      let matched = false;
      for (const item of parsed) {
        if (item.name !== entry.name) continue;
        matched = true;
        if (item.family === entry.family &&
            (item.unit || "") === (entry.unit || "") &&
            item.amount !== null) {
          amount = (amount || 0) + item.amount;
        }
      }
      if (matched) consider(entry, amount);
    }
  } else if (recipe.ingredientText) {
    let haystack = candidateTextCache.get(recipe);
    if (!haystack) {
      haystack = normaliseCandidateText(recipe.ingredientText);
      candidateTextCache.set(recipe, haystack);
    }
    for (const entry of entries) {
      if (normalisedTextMatchesName(haystack, entry.name)) {
        consider(entry, null);
      }
    }
  }
  return [...byName.values()].sort((a, b) => b.score - a.score);
}

function scoreLeftoverMatch(entry, candidateAmount) {
  let score = entry.weight; // common planned ingredient
  if (entry.isLeftover) {
    score += entry.weight * (2 + 3 * entry.leftoverFraction);
    if (candidateAmount !== null && candidateAmount !== undefined &&
        entry.leftoverAmount > 0) {
      score += entry.weight * 2 *
        Math.min(candidateAmount, entry.leftoverAmount) / entry.leftoverAmount;
    } else {
      score += entry.weight * 0.75; // quantity unknown from the index
    }
  }
  return score;
}

function suggestionReason(matches) {
  const leftovers = matches.filter(match => match.entry.isLeftover);
  const common = matches.filter(match => !match.entry.isLeftover);
  const parts = [];
  if (leftovers.length) {
    parts.push("Uses leftover " + leftovers.slice(0, 4).map(match =>
      `${match.entry.displayName} (~${formatLeftoverAmount(match.entry)})`
    ).join(", "));
  }
  if (common.length) {
    const names = common.slice(0, 4).map(match => match.entry.displayName)
      .join(", ");
    parts.push(leftovers.length
      ? `and ${names} from your plan`
      : `Uses ${names} from your plan`);
  }
  return parts.join(" ");
}

// Rank candidate recipes.  Primary: leftover/common score (number and
// quantity of matched ingredients).  Then favourite status, then
// matched-ingredient count, then title for stability.
function suggestRecipes(recipes, entries, options = {}) {
  const plannedIds = new Set(options.plannedIds || []);
  const plannedUrls = new Set((options.plannedUrls || []).filter(Boolean));
  const favouriteIds = new Set(options.favouriteIds || []);
  const diets = options.diets || [];
  const limit = options.limit || 8;
  if (!entries || !entries.length) return [];
  const suggestions = [];
  for (const recipe of recipes || []) {
    if (!recipe || !recipe.id || plannedIds.has(recipe.id)) continue;
    if (recipe.url && plannedUrls.has(recipe.url)) continue;
    if (recipe.extractionStatus === "metadata") continue;
    if (!(recipe.ingredients || []).length && !recipe.ingredientText) continue;
    if (!diets.every(diet => recipe.dietary && recipe.dietary[diet] === true)) {
      continue;
    }
    const matches = matchCandidateIngredients(recipe, entries);
    if (!matches.length) continue;
    const score = matches.reduce((total, match) => total + match.score, 0);
    suggestions.push({
      recipe,
      matches,
      score,
      favourite: favouriteIds.has(recipe.id),
      reason: suggestionReason(matches)
    });
  }
  suggestions.sort((a, b) =>
    (b.score - a.score) ||
    (b.favourite - a.favourite) ||
    (b.matches.length - a.matches.length) ||
    String(a.recipe.title || "").localeCompare(
      String(b.recipe.title || ""), "en-GB"));
  return suggestions.slice(0, limit);
}

function suggestedRecipesForPlan(recipes, dishes, manualItems, options = {}) {
  const items = aggregateShoppingList(dishes, manualItems);
  const excluded = new Set(options.excludedKeys || []);
  const entries = computeLeftovers(
    items.filter(item => !excluded.has(item.key)));
  return {
    entries,
    suggestions: suggestRecipes(recipes, entries, {
      ...options,
      plannedIds: (dishes || []).map(dish => dish.id).filter(Boolean),
      plannedUrls: (dishes || []).map(dish => dish.url).filter(Boolean)
    })
  };
}

// Metadata-only entries stay visible/searchable but rank after any
// extracted or partial recipe, whatever the chosen sort order.
function metadataRank(recipe) {
  return recipe && recipe.extractionStatus === "metadata" ? 1 : 0;
}
function compareSearchResults(a, b, sort, tokens, relevanceFn) {
  const demoted = metadataRank(a) - metadataRank(b);
  if (demoted) return demoted;
  if (sort === "title") return (a.title || "").localeCompare(b.title || "", "en-GB");
  if (sort === "newest") return String(b.publishedAt || "").localeCompare(String(a.publishedAt || ""));
  return relevanceFn(b, tokens) - relevanceFn(a, tokens) ||
    String(b.publishedAt || "").localeCompare(String(a.publishedAt || ""));
}

// --- Favourites -------------------------------------------------------
// Favourite recipe ids (catalogue ids and local-capture ids alike) are
// stored in this browser as a plain array of strings.
function cleanFavouriteIds(value) {
  if (!Array.isArray(value)) return [];
  const ids = [];
  for (const entry of value) {
    const id = String(entry || "").trim().slice(0, 100);
    if (id && !ids.includes(id)) ids.push(id);
    if (ids.length >= 1000) break;
  }
  return ids;
}

function toggleFavouriteId(ids, id) {
  const clean = cleanFavouriteIds(ids);
  const key = String(id || "").trim().slice(0, 100);
  if (!key) return clean;
  return clean.includes(key)
    ? clean.filter(entry => entry !== key)
    : [...clean, key];
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    convertIngredient, convertMethodTemperature, isHttpsUrl, parseQuantity,
    slugify, normaliseDataPayload, mergeRecipeBody,
    cleanImportedText, canonicaliseImportedUrl, sourceForHostname,
    sanitiseImportedRecipe, validateImportPayload, mergeImportedRecipes,
    recipeRichness, classifyDietaryJs, bookmarkletMain, BOOKMARKLET_CODE,
    parseShoppingIngredient, aggregateShoppingList, normaliseIngredientName,
    canonicaliseIngredientName, cleanIngredientVariant,
    bringListPayload, bringItemFor, BRING_DEEPLINK_URL, BRING_LIST_PAGE_URL,
    ourGroceriesText, ourGroceriesCsv, encodeBase64Url, normaliseWorkerUrl,
    cleanBridgeSettings, bringBridgePageUrl, bringBridgeDeeplink,
    ourGroceriesPayload, cleanHouseholdState, householdStateFromLocal,
    mergeHouseholdState, householdStateUrl, householdInviteLink,
    parseHouseholdInvite, householdSyncReady, householdAuthHeaders,
    DEFAULT_BRIDGE_WORKER_URL,
    cleanFavouriteIds, toggleFavouriteId, metadataRank, compareSearchResults,
    isStapleIngredient, leftoverPackFor, computeLeftovers,
    formatLeftoverAmount, candidateTextMatchesName,
    matchCandidateIngredients, scoreLeftoverMatch, suggestionReason,
    suggestRecipes, suggestedRecipesForPlan
  };
}

if (typeof document !== "undefined") {
  const state = {
    recipes: [],
    catalogueRecipes: [],
    localRecipes: loadLocalRecipes(),
    permanentSources: [],
    localSources: loadLocalSources(),
    health: [],
    currentRecipe: null,
    multiplier: 1,
    shardCache: new Map(),
    bodyCache: new Map(),
    mealPlan: null,
    favourites: loadFavourites(),
    sync: {
      status: "local",
      updatedAt: loadSyncUpdatedAt(),
      timer: null,
      suppress: false
    },
    suggestionEnriched: new Set(),
    suggestionToken: 0
  };

  function loadFavourites() {
    try {
      return cleanFavouriteIds(JSON.parse(
        localStorage.getItem("cleanrecipe.favourites") || "[]"));
    } catch (_error) {
      return [];
    }
  }

  function loadSyncUpdatedAt() {
    try {
      const value = Number(
        localStorage.getItem("cleanrecipe.householdUpdatedAt"));
      return Number.isFinite(value) && value > 0 ? value : 0;
    } catch (_error) {
      return 0;
    }
  }

  function saveFavourites() {
    try {
      localStorage.setItem("cleanrecipe.favourites",
        JSON.stringify(state.favourites));
    } catch (_error) { /* storage full; favourites work for this session */ }
    markHouseholdChanged();
  }

  function isFavourite(recipe) {
    return Boolean(recipe && recipe.id &&
      state.favourites.includes(recipe.id));
  }

  function updateFavouritesCount() {
    const count = document.getElementById("favourites-count");
    if (count) {
      count.textContent = state.favourites.length
        ? `(${state.favourites.length})` : "";
    }
  }

  function paintFavouriteButton(button, recipe, withText = false) {
    const favourite = isFavourite(recipe);
    button.textContent = withText
      ? (favourite ? "★ Favourited" : "☆ Favourite")
      : (favourite ? "★" : "☆");
    button.setAttribute("aria-pressed", String(favourite));
    button.setAttribute("aria-label", favourite
      ? `Remove ${recipe.title || "recipe"} from favourites`
      : `Add ${recipe.title || "recipe"} to favourites`);
    button.title = favourite ? "Remove from favourites" : "Add to favourites";
  }

  function toggleFavourite(recipe, button, withText = false) {
    if (!recipe || !recipe.id) return;
    state.favourites = toggleFavouriteId(state.favourites, recipe.id);
    saveFavourites();
    updateFavouritesCount();
    if (button) paintFavouriteButton(button, recipe, withText);
    // Keep the detail-page button in step when toggled from a card.
    if (state.currentRecipe && state.currentRecipe.id === recipe.id) {
      const detail = document.getElementById("favourite-button");
      if (detail && detail !== button) {
        paintFavouriteButton(detail, state.currentRecipe, true);
      }
    }
    const favouritesOnly = document.getElementById("favourites-only");
    if (favouritesOnly && favouritesOnly.checked &&
        !document.getElementById("search-view").hidden) {
      renderRecipes();
    }
    renderSuggestions();
  }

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

  function loadLocalRecipes() {
    try {
      const parsed = JSON.parse(localStorage.getItem("cleanrecipe.localRecipes") || "[]");
      if (!Array.isArray(parsed)) return [];
      const recipes = [];
      for (const item of parsed.slice(0, MAX_LOCAL_RECIPES)) {
        try { recipes.push(sanitiseImportedRecipe(item)); } catch (_error) { /* skip invalid */ }
      }
      return recipes;
    } catch (_error) {
      return [];
    }
  }

  function saveLocalRecipes() {
    try {
      localStorage.setItem("cleanrecipe.localRecipes", JSON.stringify(state.localRecipes));
      return true;
    } catch (_error) {
      return false;
    }
  }

  function refreshRecipes() {
    state.recipes = mergeImportedRecipes(state.catalogueRecipes, state.localRecipes);
  }

  function exportableRecipe(recipe) {
    return {
      title: recipe.title, description: recipe.description, url: recipe.url,
      image: recipe.image, author: recipe.author, publishedAt: recipe.publishedAt,
      categories: recipe.categories, yield: recipe.yield,
      prepMinutes: recipe.prepMinutes, cookMinutes: recipe.cookMinutes,
      totalMinutes: recipe.totalMinutes, ingredients: recipe.ingredients,
      method: recipe.method, capturedAt: recipe.capturedAt
    };
  }

  function capturedPayload(recipes) {
    return { schemaVersion: 1, recipes: recipes.map(exportableRecipe) };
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
    state.catalogueRecipes = payload.recipes;
    refreshRecipes();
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
    const listed = new Set();
    for (const source of allSources()) {
      listed.add(source.id);
      select.append(new Option(source.permanent ? source.name : `${source.name} (local only)`, source.id));
    }
    for (const recipe of state.localRecipes) {
      if (!listed.has(recipe.sourceId)) {
        listed.add(recipe.sourceId);
        select.append(new Option(`${recipe.sourceName} (captured)`, recipe.sourceId));
      }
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
    const favouritesOnly = document.getElementById("favourites-only").checked;
    const sort = document.getElementById("sort-select").value;
    const results = state.recipes.filter(recipe => {
      const text = searchableText(recipe);
      return tokens.every(token => text.includes(token)) &&
        (!sourceId || recipe.sourceId === sourceId) &&
        (!status || recipe.extractionStatus === status) &&
        diets.every(diet => recipe.dietary && recipe.dietary[diet] === true) &&
        (!favouritesOnly || state.favourites.includes(recipe.id));
    });
    results.sort((a, b) => compareSearchResults(a, b, sort, tokens, relevance));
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
      const cardTop = element("div", "card-top");
      cardTop.append(element("p", "eyebrow", recipe.sourceName || "Unknown source"));
      const favouriteButton = element("button", "favourite-button");
      favouriteButton.type = "button";
      paintFavouriteButton(favouriteButton, recipe);
      favouriteButton.addEventListener("click", event => {
        event.preventDefault();
        event.stopPropagation();
        toggleFavourite(recipe, favouriteButton);
      });
      cardTop.append(favouriteButton);
      body.append(cardTop);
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
      const addToPlan = element("button", "secondary", "Add to meal plan");
      addToPlan.type = "button";
      addToPlan.addEventListener("click", () => addRecipeToPlan(recipe, 1, addToPlan));
      body.append(open, addToPlan);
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
    paintFavouriteButton(document.getElementById("favourite-button"), recipe, true);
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
    renderCapturedRecipes();
  }

  function githubRecipeIssueUrl(recipe) {
    const body = [
      "Please import this browser-captured CleanRecipe recipe permanently.",
      "",
      "```json",
      JSON.stringify(capturedPayload([recipe]), null, 2),
      "```",
      "",
      "A repository collaborator approves this by applying the `import-recipe-approved` label."
    ].join("\n");
    const params = new URLSearchParams({
      title: `Import captured recipe: ${recipe.title}`.slice(0, 200),
      body,
      labels: "import-recipe"
    });
    return `https://github.com/Shamrayev365/Recipe-Scraper/issues/new?${params}`;
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_error) {
      return false;
    }
  }

  function renderCapturedRecipes() {
    const list = document.getElementById("captured-list");
    if (!list) return;
    list.replaceChildren();
    document.getElementById("captured-count").textContent = state.localRecipes.length
      ? `${state.localRecipes.length} captured recipe${state.localRecipes.length === 1 ? "" : "s"} stored in this browser.`
      : "No captured recipes stored in this browser yet.";
    document.getElementById("export-captured").disabled = !state.localRecipes.length;
    document.getElementById("clear-captured").disabled = !state.localRecipes.length;
    for (const recipe of state.localRecipes) {
      const row = element("div", "source-row");
      row.append(element("h3", "", recipe.title));
      row.append(element("p", "hint",
        `${recipe.sourceName} · ${statusLabel(recipe)} · ${recipe.url}`));
      const actions = element("div", "button-row");
      const open = element("a", "", "Open recipe");
      const merged = state.recipes.find(item =>
        canonicaliseImportedUrl(item.url || "") === recipe.url);
      open.href = `#/recipe/${encodeURIComponent(merged ? merged.id : recipe.id)}`;
      const submit = element("button", "secondary", "Submit for permanent import");
      submit.type = "button";
      submit.addEventListener("click", async () => {
        const message = document.getElementById("capture-message");
        const issueUrl = githubRecipeIssueUrl(recipe);
        if (issueUrl.length <= 7000) {
          window.open(issueUrl, "_blank", "noopener,noreferrer");
          return;
        }
        const copied = await copyText(JSON.stringify(capturedPayload([recipe]), null, 2));
        const params = new URLSearchParams({
          title: `Import captured recipe: ${recipe.title}`.slice(0, 200),
          labels: "import-recipe"
        });
        window.open(`https://github.com/Shamrayev365/Recipe-Scraper/issues/new?${params}`,
          "_blank", "noopener,noreferrer");
        message.textContent = copied
          ? "That recipe is too large for a prefilled link, so its JSON was copied. Paste it into the issue inside a ```json fenced block."
          : "That recipe is too large for a prefilled link. Export captured recipes and paste the JSON into the issue inside a ```json fenced block.";
      });
      const remove = element("button", "secondary", "Delete");
      remove.type = "button";
      remove.addEventListener("click", () => {
        state.localRecipes = state.localRecipes.filter(item => item.url !== recipe.url);
        saveLocalRecipes();
        refreshRecipes();
        populateSourceFilter();
        renderSources();
      });
      actions.append(open, submit, remove);
      row.append(actions);
      list.append(row);
    }
  }

  function importCapturedText(text) {
    const message = document.getElementById("capture-message");
    try {
      const incoming = validateImportPayload(JSON.parse(text));
      const merged = mergeImportedRecipes(state.localRecipes, incoming);
      if (merged.length > MAX_LOCAL_RECIPES) {
        throw new Error(`This browser stores at most ${MAX_LOCAL_RECIPES} captured recipes. Export and clear some first.`);
      }
      state.localRecipes = merged;
      if (!saveLocalRecipes()) {
        throw new Error("Browser storage is full; export captured recipes before importing more.");
      }
      refreshRecipes();
      populateSourceFilter();
      renderSources();
      message.textContent =
        `Imported ${incoming.length} captured recipe${incoming.length === 1 ? "" : "s"}. ` +
        "They are searchable now; submit each one to GitHub to make it permanent.";
      return true;
    } catch (error) {
      message.textContent = `Import failed: ${error.message}`;
      return false;
    }
  }


  // --- Meal planning & shopping list -----------------------------------
  function loadMealPlan() {
    try {
      const parsed = JSON.parse(
        localStorage.getItem("cleanrecipe.mealPlan") || "{}");
      const dishes = Array.isArray(parsed.dishes) ? parsed.dishes : [];
      return {
        dishes: dishes.slice(0, 50).filter(dish => dish &&
          typeof dish.title === "string" && Array.isArray(dish.ingredients))
          .map(dish => ({
            id: cleanImportedText(dish.id, 100),
            title: cleanImportedText(dish.title, 300),
            sourceName: cleanImportedText(dish.sourceName, 120),
            url: isHttpsUrl(dish.url || "") ? dish.url : "",
            multiplier: Math.min(20, Math.max(0.1, Number(dish.multiplier) || 1)),
            ingredients: dish.ingredients.slice(0, 200)
              .map(line => cleanImportedText(line, 500)).filter(Boolean)
          })),
        manual: (Array.isArray(parsed.manual) ? parsed.manual : [])
          .slice(0, 100).map(line => cleanImportedText(line, 200)).filter(Boolean),
        excluded: (Array.isArray(parsed.excluded) ? parsed.excluded : [])
          .slice(0, 500).map(key => cleanImportedText(key, 200)).filter(Boolean)
      };
    } catch (_error) {
      return { dishes: [], manual: [], excluded: [] };
    }
  }

  function saveMealPlan() {
    try {
      localStorage.setItem("cleanrecipe.mealPlan", JSON.stringify(state.mealPlan));
    } catch (_error) { /* storage full; plan still works for this session */ }
    markHouseholdChanged();
  }

  async function addRecipeToPlan(recipe, multiplier, button) {
    const full = await loadRecipeBody(recipe);
    const ingredients = (full.ingredients || []).filter(Boolean);
    if (button) {
      if (!ingredients.length) {
        button.textContent = "No ingredients captured";
        setTimeout(() => { button.textContent = "Add to meal plan"; }, 2500);
        return false;
      }
    }
    if (!ingredients.length) return false;
    const existing = state.mealPlan.dishes.find(dish =>
      (full.id && dish.id === full.id) || (full.url && dish.url === full.url));
    if (existing) {
      existing.multiplier = Math.min(20, existing.multiplier + multiplier);
      existing.ingredients = ingredients;
    } else {
      state.mealPlan.dishes.push({
        id: full.id || "", title: full.title || "Untitled recipe",
        sourceName: full.sourceName || "", url: full.url || "",
        multiplier, ingredients
      });
    }
    saveMealPlan();
    renderSuggestions();
    if (button) {
      button.textContent = "Added to meal plan ✓";
      setTimeout(() => { button.textContent = "Add to meal plan"; }, 2500);
    }
    return true;
  }

  function includedShoppingItems() {
    return aggregateShoppingList(state.mealPlan.dishes, state.mealPlan.manual)
      .filter(item => !state.mealPlan.excluded.includes(item.key));
  }

  function renderMealPlan() {
    const planList = document.getElementById("plan-list");
    if (!planList) return;
    planList.replaceChildren();
    document.getElementById("plan-empty").hidden = state.mealPlan.dishes.length !== 0;
    document.getElementById("clear-plan").disabled =
      !state.mealPlan.dishes.length && !state.mealPlan.manual.length;
    state.mealPlan.dishes.forEach((dish, index) => {
      const row = element("div", "source-row");
      const dishHeading = element("h3");
      if (dish.id) {
        const dishLink = element("a", "", dish.title);
        dishLink.href = `#/recipe/${encodeURIComponent(dish.id)}`;
        dishHeading.append(dishLink);
      } else {
        dishHeading.textContent = dish.title;
      }
      row.append(dishHeading);
      if (dish.sourceName) row.append(element("p", "hint", dish.sourceName));
      const actions = element("div", "button-row");
      const label = element("label", "", "Multiplier ");
      const input = element("input", "plan-multiplier");
      input.type = "number";
      input.min = "0.1"; input.max = "20"; input.step = "0.25";
      input.value = String(dish.multiplier);
      input.setAttribute("aria-label", `Multiplier for ${dish.title}`);
      input.addEventListener("change", () => {
        const value = Number(input.value);
        if (value > 0 && value <= 20) {
          dish.multiplier = value;
          saveMealPlan();
          renderMealPlan();
        } else {
          input.value = String(dish.multiplier);
        }
      });
      label.append(input);
      const remove = element("button", "secondary", "Remove dish");
      remove.type = "button";
      remove.addEventListener("click", () => {
        state.mealPlan.dishes.splice(index, 1);
        saveMealPlan();
        renderMealPlan();
      });
      actions.append(label, remove);
      row.append(actions);
      planList.append(row);
    });
    const manualList = document.getElementById("manual-list");
    manualList.replaceChildren();
    state.mealPlan.manual.forEach((line, index) => {
      const row = element("div", "source-row");
      row.append(element("p", "", line));
      const remove = element("button", "secondary", "Remove item");
      remove.type = "button";
      remove.addEventListener("click", () => {
        state.mealPlan.manual.splice(index, 1);
        saveMealPlan();
        renderMealPlan();
      });
      row.append(remove);
      manualList.append(row);
    });
    const shopping = document.getElementById("shopping-list");
    shopping.replaceChildren();
    const items = aggregateShoppingList(state.mealPlan.dishes, state.mealPlan.manual);
    document.getElementById("shopping-empty").hidden = items.length !== 0;
    const gotCount = items.filter(item =>
      state.mealPlan.excluded.includes(item.key)).length;
    document.getElementById("shopping-count").textContent = items.length
      ? `${items.length - gotCount} to buy · ${gotCount} got` : "";
    for (const item of items) {
      const got = state.mealPlan.excluded.includes(item.key);
      const row = element("div", got ? "source-row shopping-row got" : "source-row shopping-row");
      const main = element("div", "shopping-main");
      main.append(element("span", "shopping-item", item.line));
      const contributions = element("p", "hint");
      item.contributions.forEach((contribution, index) => {
        if (index) contributions.append(document.createTextNode(" · "));
        if (contribution.dishId) {
          const link = element("a", "", contribution.title);
          link.href = `#/recipe/${encodeURIComponent(contribution.dishId)}`;
          contributions.append(link);
        } else {
          contributions.append(document.createTextNode(contribution.title));
        }
        if (contribution.amountText) {
          contributions.append(
            document.createTextNode(`: ${contribution.amountText}`));
        }
      });
      main.append(contributions);
      const button = element("button", "secondary got-button",
        got ? "Got ✓" : "Got");
      button.type = "button";
      button.setAttribute("aria-pressed", String(got));
      button.setAttribute("aria-label", got
        ? `Undo got for ${item.line}` : `Mark ${item.line} as already got`);
      button.addEventListener("click", () => {
        state.mealPlan.excluded = got
          ? state.mealPlan.excluded.filter(key => key !== item.key)
          : [...state.mealPlan.excluded, item.key];
        saveMealPlan();
        renderMealPlan();
      });
      row.append(main, button);
      shopping.append(row);
    }
    renderSuggestions();
  }

  // --- Suggested Recipes ----------------------------------------------
  function activeDietaryFilters() {
    return [...document.querySelectorAll("[data-diet]:checked")]
      .map(input => input.dataset.diet);
  }

  function renderSuggestionList(container, suggestions) {
    container.replaceChildren();
    container.className = "suggested-list";
    for (const suggestion of suggestions) {
      const recipe = suggestion.recipe;
      const card = element("article", "suggestion-card");
      const cardTop = element("div", "card-top");
      cardTop.append(element("p", "eyebrow",
        recipe.sourceName || "Unknown source"));
      const favouriteButton = element("button", "favourite-button");
      favouriteButton.type = "button";
      paintFavouriteButton(favouriteButton, recipe);
      favouriteButton.addEventListener("click", event => {
        event.preventDefault();
        event.stopPropagation();
        toggleFavourite(recipe, favouriteButton);
      });
      cardTop.append(favouriteButton);
      card.append(cardTop);
      const heading = element("h3");
      const link = element("a", "", recipe.title || "Untitled recipe");
      link.href = `#/recipe/${encodeURIComponent(recipe.id)}`;
      heading.append(link);
      card.append(heading);
      card.append(element("p", "suggestion-reason", suggestion.reason));
      card.append(element("div", "spacer"));
      const addToPlan = element("button", "secondary", "Add to meal plan");
      addToPlan.type = "button";
      addToPlan.addEventListener("click", async () => {
        addToPlan.disabled = true;
        const added = await addRecipeToPlan(recipe, 1, addToPlan);
        if (added) {
          // Plan changed: re-render shopping list and re-rank.
          renderMealPlan();
        } else {
          addToPlan.disabled = false;
        }
      });
      card.append(addToPlan);
      container.append(card);
    }
  }

  function renderSuggestions() {
    const searchList = document.getElementById("suggested-search-list");
    const mealList = document.getElementById("suggested-meal-list");
    if (!searchList || !mealList || !state.mealPlan) return;
    const token = ++state.suggestionToken;
    const searchEmpty = document.getElementById("suggested-search-empty");
    const mealEmpty = document.getElementById("suggested-meal-empty");
    if (!state.mealPlan.dishes.length) {
      searchList.replaceChildren();
      mealList.replaceChildren();
      const text = "Add dishes to your meal plan first and " +
        "suggestions will appear here.";
      searchEmpty.textContent = text;
      mealEmpty.textContent = text;
      searchEmpty.hidden = false;
      mealEmpty.hidden = false;
      return;
    }
    const { suggestions } = suggestedRecipesForPlan(
      state.recipes, state.mealPlan.dishes, state.mealPlan.manual, {
        favouriteIds: state.favourites,
        diets: activeDietaryFilters(),
        excludedKeys: state.mealPlan.excluded,
        limit: 8
      });
    renderSuggestionList(searchList, suggestions);
    renderSuggestionList(mealList, suggestions);
    const emptyText = !state.recipes.length
      ? "Loading recipes…"
      : "No suggestions yet — your planned quantities use whole packs, " +
        "or no other recipe uses those ingredients.";
    searchEmpty.textContent = emptyText;
    mealEmpty.textContent = emptyText;
    searchEmpty.hidden = suggestions.length !== 0;
    mealEmpty.hidden = suggestions.length !== 0;
    // Enrich top candidates with real ingredient quantities from their
    // shards (cached), then re-rank once.  Each recipe is fetched at
    // most once per session.
    const toEnrich = suggestions
      .map(suggestion => suggestion.recipe)
      .filter(recipe => recipe.shard && !recipe.ingredients &&
        !state.suggestionEnriched.has(recipe.id))
      .slice(0, 8);
    if (toEnrich.length) {
      for (const recipe of toEnrich) state.suggestionEnriched.add(recipe.id);
      Promise.allSettled(toEnrich.map(recipe => loadRecipeBody(recipe)))
        .then(() => {
          if (state.suggestionToken === token) renderSuggestions();
        })
        .catch(() => {});
    }
  }

  function githubBringIssueUrl(items) {
    const body = [
      "Send this CleanRecipe shopping list directly to Bring.",
      "",
      "```json",
      JSON.stringify(bringListPayload(items), null, 2),
      "```",
      "",
      "Only issues opened by the repository owner with the `bring-list` label are sent."
    ].join("\n");
    const params = new URLSearchParams({
      title: "Send shopping list to Bring",
      body,
      labels: "bring-list"
    });
    return `https://github.com/Shamrayev365/Recipe-Scraper/issues/new?${params}`;
  }


  function loadBridgeSettings() {
    try {
      return cleanBridgeSettings(JSON.parse(
        localStorage.getItem("cleanrecipe.bridge") || "{}"));
    } catch (_error) {
      return cleanBridgeSettings({});
    }
  }

  function saveBridgeSettings(settings) {
    try {
      localStorage.setItem("cleanrecipe.bridge",
        JSON.stringify(cleanBridgeSettings(settings)));
    } catch (_error) { /* storage full; settings work for this session */ }
  }

  function fillBridgeSettingsForm() {
    const settings = loadBridgeSettings();
    document.getElementById("bridge-worker-url").value = settings.workerUrl;
    document.getElementById("bridge-key").value = settings.key;
    const toggle = document.getElementById("household-sync-toggle");
    if (toggle) toggle.checked = settings.syncEnabled;
    refreshHouseholdControls(settings);
  }

  // Non-technical household controls: fresh devices see one
  // "Create household" button; devices already sharing (legacy key
  // or household token) just see "Share with family".  Rotate/delete
  // only apply to created households, never the original one.
  function refreshHouseholdControls(settings) {
    const clean = cleanBridgeSettings(settings || loadBridgeSettings());
    const created = Boolean(clean.householdId && clean.householdToken);
    const sharing = householdSyncReady(clean);
    const create = document.getElementById("create-household");
    if (create) create.hidden = sharing;
    const share = document.getElementById("share-with-family");
    if (share) share.hidden = !sharing;
    for (const id of ["rotate-household", "delete-household"]) {
      const button = document.getElementById(id);
      if (button) button.hidden = !created;
    }
  }

  async function createHousehold() {
    const message = document.getElementById("meal-message");
    const existing = loadBridgeSettings();
    const workerUrl = existing.workerUrl || DEFAULT_BRIDGE_WORKER_URL;
    setSyncStatus("syncing");
    try {
      const response = await fetch(`${workerUrl}/household/create`,
        { method: "POST" });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.householdId || !data.token) {
        throw new Error(data.error ||
          `Could not create household (${response.status})`);
      }
      saveBridgeSettings({
        ...existing, workerUrl,
        householdId: data.householdId, householdToken: data.token,
        syncEnabled: true
      });
      fillBridgeSettingsForm();
      state.sync.updatedAt = Date.now();
      persistSyncUpdatedAt();
      await pushHouseholdState();
      message.textContent = "Household created. Tap Share with " +
        "family to send the invite link to your household.";
    } catch (error) {
      setSyncStatus("offline", error.message);
      message.textContent = `Could not create household: ${error.message}`;
    }
  }

  async function copyHouseholdInvite() {
    const message = document.getElementById("meal-message");
    const saved = loadBridgeSettings();
    const settings = cleanBridgeSettings({
      ...saved,
      workerUrl: document.getElementById("bridge-worker-url").value ||
        saved.workerUrl,
      key: document.getElementById("bridge-key").value || saved.key,
      syncEnabled: true
    });
    const link = householdInviteLink(
      `${location.origin}${location.pathname}`, settings);
    if (!link) {
      message.textContent =
        "Create a household first, then share the invite link.";
      return;
    }
    message.textContent = await copyText(link)
      ? "Invite link copied. Send it privately to your family: " +
        "anyone with it can read and change the shared plan."
      : "Copy failed; your browser blocked clipboard access.";
  }

  // --- Household shared sync (DOM side) -------------------------------
  // Local storage is the offline cache.  When sync is on, changes push
  // (debounced) to the Worker and the shared state is pulled on load
  // and on demand; last write wins by updatedAt.  The key is only ever
  // sent to the configured Worker, in the X-CleanRecipe-Key header.

  function setSyncStatus(status, detail) {
    state.sync.status = status;
    const labels = {
      shared: "Shared plan synced",
      syncing: "Syncing shared plan…",
      offline: "Offline — changes saved on this device only",
      local: "Local only — household sync is off"
    };
    const text = (labels[status] || labels.local) +
      (detail ? ` (${detail})` : "");
    for (const id of ["household-sync-status",
        "household-sync-status-settings"]) {
      const node = document.getElementById(id);
      if (node) node.textContent = text;
    }
  }

  function persistSyncUpdatedAt() {
    try {
      localStorage.setItem("cleanrecipe.householdUpdatedAt",
        String(state.sync.updatedAt));
    } catch (_error) { /* ignore */ }
  }

  function markHouseholdChanged() {
    if (state.sync.suppress) return;
    state.sync.updatedAt = Date.now();
    persistSyncUpdatedAt();
    if (!householdSyncReady(loadBridgeSettings())) {
      setSyncStatus("local");
      return;
    }
    if (state.sync.timer) clearTimeout(state.sync.timer);
    state.sync.timer = setTimeout(() => { pushHouseholdState(); }, 800);
  }

  function applyHouseholdState(remote) {
    const clean = cleanHouseholdState(remote);
    state.sync.suppress = true;
    try {
      state.mealPlan = clean.mealPlan;
      state.favourites = clean.favourites;
      state.sync.updatedAt = clean.updatedAt;
      persistSyncUpdatedAt();
      saveMealPlan();
      saveFavourites();
    } finally {
      state.sync.suppress = false;
    }
    updateFavouritesCount();
    renderMealPlan();
    if (!document.getElementById("search-view").hidden) renderRecipes();
  }

  async function pushHouseholdState() {
    const settings = loadBridgeSettings();
    if (!householdSyncReady(settings)) {
      setSyncStatus("local");
      return false;
    }
    setSyncStatus("syncing");
    try {
      const response = await fetch(householdStateUrl(settings.workerUrl), {
        method: "PUT",
        headers: {
          "content-type": "application/json",
          ...householdAuthHeaders(settings)
        },
        body: JSON.stringify(householdStateFromLocal(
          state.mealPlan, state.favourites, state.sync.updatedAt))
      });
      const data = await response.json().catch(() => ({}));
      if (response.status === 409 && data.state) {
        // Someone else wrote a newer plan; adopt it.
        applyHouseholdState(data.state);
        setSyncStatus("shared", "updated from household");
        return true;
      }
      if (!response.ok) {
        throw new Error(data.error || `Worker returned ${response.status}`);
      }
      setSyncStatus("shared");
      return true;
    } catch (error) {
      setSyncStatus("offline", error.message);
      return false;
    }
  }

  async function pullHouseholdState() {
    const settings = loadBridgeSettings();
    if (!householdSyncReady(settings)) {
      setSyncStatus("local");
      return false;
    }
    setSyncStatus("syncing");
    try {
      const response = await fetch(householdStateUrl(settings.workerUrl), {
        headers: householdAuthHeaders(settings)
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.error || `Worker returned ${response.status}`);
      }
      if (!data.state) {
        // First device to sync seeds the shared state from local.
        if (!state.sync.updatedAt) {
          state.sync.updatedAt = Date.now();
          persistSyncUpdatedAt();
        }
        return pushHouseholdState();
      }
      const local = householdStateFromLocal(
        state.mealPlan, state.favourites, state.sync.updatedAt);
      const winner = mergeHouseholdState(local, data.state);
      if (winner.updatedAt === cleanHouseholdState(data.state).updatedAt &&
          winner.updatedAt > local.updatedAt) {
        applyHouseholdState(winner);
        setSyncStatus("shared", "updated from household");
        return true;
      }
      if (local.updatedAt > winner.updatedAt) return pushHouseholdState();
      setSyncStatus("shared");
      return true;
    } catch (error) {
      setSyncStatus("offline", error.message);
      return false;
    }
  }

  // Invite link (#/settings?bridge=…&key=…&sync=1): save the settings,
  // then strip the key out of the address bar/history straight away.
  function consumeHouseholdInvite() {
    const invite = parseHouseholdInvite(location.hash);
    if (!invite) return false;
    saveBridgeSettings(invite);
    try {
      history.replaceState(null, "", `${location.pathname}#/meal-plan`);
    } catch (_error) { location.hash = "#/meal-plan"; }
    return true;
  }

  function showView(name) {
    document.getElementById("search-view").hidden = name !== "search";
    document.getElementById("recipe-view").hidden = name !== "recipe";
    document.getElementById("sources-view").hidden = name !== "sources";
    document.getElementById("meal-view").hidden = name !== "meal";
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
    if (hash === "#/meal-plan" || hash.startsWith("#/settings")) {
      showView("meal");
      renderMealPlan();
      if (hash.startsWith("#/settings")) {
        document.getElementById("shopping-settings").open = true;
      }
      return;
    }
    if (hash === "#/sources") {
      showView("sources");
      renderSources();
      return;
    }
    showView("search");
    renderRecipes();
    renderSuggestions();
  }

  function initialiseControls() {
    const invited = consumeHouseholdInvite();
    state.mealPlan = loadMealPlan();
    if (invited) {
      document.getElementById("meal-message").textContent =
        "Household sharing set up from invite link. " +
        "You now share the meal plan and shopping list.";
    }
    document.getElementById("search-form").addEventListener("submit", event => event.preventDefault());
    for (const id of ["search-input", "source-filter", "status-filter", "sort-select"]) {
      document.getElementById(id).addEventListener("input", renderRecipes);
      document.getElementById(id).addEventListener("change", renderRecipes);
    }
    document.querySelectorAll("[data-diet]").forEach(input =>
      input.addEventListener("change", () => {
        renderRecipes();
        renderSuggestions();
      }));
    document.getElementById("favourites-only")
      .addEventListener("change", renderRecipes);
    updateFavouritesCount();
    document.getElementById("favourite-button")
      .addEventListener("click", event => {
        if (state.currentRecipe) {
          toggleFavourite(state.currentRecipe, event.currentTarget, true);
        }
      });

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

    const bookmarkletLink = document.getElementById("bookmarklet-link");
    bookmarkletLink.href = BOOKMARKLET_CODE;
    bookmarkletLink.addEventListener("click", event => {
      event.preventDefault();
      document.getElementById("capture-message").textContent =
        "Drag the bookmarklet to your bookmarks bar, then click it while viewing a recipe page on Allrecipes or Serious Eats.";
    });
    const bookmarkletCode = document.getElementById("bookmarklet-code");
    bookmarkletCode.value = BOOKMARKLET_CODE;
    document.getElementById("copy-bookmarklet").addEventListener("click", async () => {
      const message = document.getElementById("capture-message");
      if (await copyText(BOOKMARKLET_CODE)) {
        message.textContent = "Bookmarklet code copied. Create a bookmark and paste it as the bookmark URL.";
      } else {
        bookmarkletCode.select();
        message.textContent = "Copy the selected bookmarklet code and paste it as a bookmark URL.";
      }
    });

    document.getElementById("import-recipes-file").addEventListener("change", async event => {
      const file = event.target.files[0];
      if (!file) return;
      try {
        importCapturedText(await file.text());
      } finally {
        event.target.value = "";
      }
    });
    document.getElementById("import-recipes-button").addEventListener("click", () => {
      const paste = document.getElementById("import-recipes-paste");
      if (importCapturedText(paste.value)) paste.value = "";
    });
    document.getElementById("export-captured").addEventListener("click", () => {
      const blob = new Blob([JSON.stringify(capturedPayload(state.localRecipes), null, 2)],
        { type: "application/json" });
      const link = element("a");
      link.href = URL.createObjectURL(blob);
      link.download = "cleanrecipe-captured-recipes.json";
      link.click();
      URL.revokeObjectURL(link.href);
    });
    document.getElementById("clear-captured").addEventListener("click", () => {
      if (!window.confirm("Delete all captured recipes stored in this browser?")) return;
      state.localRecipes = [];
      saveLocalRecipes();
      refreshRecipes();
      populateSourceFilter();
      renderSources();
      document.getElementById("capture-message").textContent =
        "Captured recipes cleared from this browser.";
    });

    document.getElementById("add-to-plan-button").addEventListener("click", event => {
      if (state.currentRecipe) {
        addRecipeToPlan(state.currentRecipe, state.multiplier, event.currentTarget);
      }
    });
    document.getElementById("bring-import-link").href = BRING_DEEPLINK_URL;
    document.getElementById("clear-plan").addEventListener("click", () => {
      if (!window.confirm("Clear the meal plan and manual items?")) return;
      state.mealPlan = { dishes: [], manual: [], excluded: [] };
      saveMealPlan();
      renderMealPlan();
    });
    document.getElementById("manual-item-form").addEventListener("submit", event => {
      event.preventDefault();
      const input = document.getElementById("manual-item-input");
      const line = input.value.trim().slice(0, 200);
      if (!line) return;
      state.mealPlan.manual.push(line);
      saveMealPlan();
      input.value = "";
      renderMealPlan();
    });
    document.getElementById("copy-shopping-list").addEventListener("click", async () => {
      const message = document.getElementById("meal-message");
      const lines = includedShoppingItems().map(item => item.line);
      if (!lines.length) {
        message.textContent = "Nothing to copy yet.";
        return;
      }
      message.textContent = await copyText(lines.join("\n"))
        ? "Shopping list copied."
        : "Copy failed; your browser blocked clipboard access.";
    });
    document.getElementById("copy-ourgroceries").addEventListener("click", async () => {
      const message = document.getElementById("meal-message");
      const items = includedShoppingItems();
      if (!items.length) {
        message.textContent = "Nothing to copy yet.";
        return;
      }
      message.textContent = await copyText(ourGroceriesText(items))
        ? "Copied for OurGroceries: paste into Import items on its website."
        : "Copy failed; your browser blocked clipboard access.";
    });
    document.getElementById("download-ourgroceries-csv").addEventListener("click", () => {
      const message = document.getElementById("meal-message");
      const items = includedShoppingItems();
      if (!items.length) {
        message.textContent = "Nothing to download yet.";
        return;
      }
      const blob = new Blob([ourGroceriesCsv(items)], { type: "text/csv" });
      const link = element("a");
      link.href = URL.createObjectURL(blob);
      link.download = "cleanrecipe-ourgroceries.csv";
      link.click();
      URL.revokeObjectURL(link.href);
      message.textContent =
        "OurGroceries CSV downloaded: import it on the OurGroceries website.";
    });

    fillBridgeSettingsForm();
    setSyncStatus(householdSyncReady(loadBridgeSettings())
      ? "syncing" : "local");
    document.getElementById("bridge-settings-form")
      .addEventListener("submit", event => {
        event.preventDefault();
        const settings = cleanBridgeSettings({
          ...loadBridgeSettings(),
          workerUrl: document.getElementById("bridge-worker-url").value,
          key: document.getElementById("bridge-key").value,
          syncEnabled:
            document.getElementById("household-sync-toggle").checked
        });
        saveBridgeSettings(settings);
        fillBridgeSettingsForm();
        document.getElementById("meal-message").textContent =
          settings.workerUrl
            ? "Shopping settings saved in this browser."
            : "Worker URL must be a valid https:// address; not saved.";
        if (householdSyncReady(settings)) {
          pullHouseholdState();
        } else {
          setSyncStatus("local");
        }
      });
    document.getElementById("refresh-shared-plan")
      .addEventListener("click", async event => {
        const button = event.currentTarget;
        button.disabled = true;
        try {
          await pullHouseholdState();
        } finally {
          button.disabled = false;
        }
      });
    document.getElementById("copy-household-invite")
      .addEventListener("click", copyHouseholdInvite);
    document.getElementById("share-with-family")
      .addEventListener("click", copyHouseholdInvite);
    document.getElementById("create-household")
      .addEventListener("click", async event => {
        const button = event.currentTarget;
        button.disabled = true;
        try { await createHousehold(); }
        finally { button.disabled = false; }
      });
    document.getElementById("rotate-household")
      .addEventListener("click", async () => {
        const message = document.getElementById("meal-message");
        const settings = loadBridgeSettings();
        if (!window.confirm("Replace the invite link? The old link " +
            "will stop working; family already set up will need " +
            "the new link.")) return;
        try {
          const response = await fetch(
            `${settings.workerUrl}/household/rotate`, {
              method: "POST",
              headers: householdAuthHeaders(settings)
            });
          const data = await response.json().catch(() => ({}));
          if (!response.ok || !data.token) {
            throw new Error(data.error || `Worker returned ${response.status}`);
          }
          saveBridgeSettings({ ...settings, householdToken: data.token });
          fillBridgeSettingsForm();
          message.textContent = "New invite link ready: tap Share " +
            "with family to copy it. The old link no longer works.";
        } catch (error) {
          message.textContent = `Could not replace invite link: ${error.message}`;
        }
      });
    document.getElementById("delete-household")
      .addEventListener("click", async () => {
        const message = document.getElementById("meal-message");
        const settings = loadBridgeSettings();
        if (!window.confirm("Delete this household and its shared " +
            "plan? This cannot be undone.")) return;
        try {
          const response = await fetch(
            `${settings.workerUrl}/household`, {
              method: "DELETE",
              headers: householdAuthHeaders(settings)
            });
          const data = await response.json().catch(() => ({}));
          if (!response.ok) {
            throw new Error(data.error || `Worker returned ${response.status}`);
          }
          saveBridgeSettings({ ...settings, householdId: "",
            householdToken: "", syncEnabled: false });
          fillBridgeSettingsForm();
          setSyncStatus("local");
          message.textContent = "Household deleted. This device " +
            "keeps its local copy of the plan.";
        } catch (error) {
          message.textContent = `Could not delete household: ${error.message}`;
        }
      });
    document.getElementById("send-bring-bridge")
      .addEventListener("click", () => {
        const message = document.getElementById("meal-message");
        const items = includedShoppingItems();
        if (!items.length) {
          message.textContent = "Add a dish or item first; there is nothing to send.";
          return;
        }
        const settings = loadBridgeSettings();
        const deeplink = bringBridgeDeeplink(settings.workerUrl, items);
        if (!deeplink) {
          message.textContent =
            "Set your bridge Worker URL in Shopping settings below first " +
            "(one-time setup; see the worker README in the repository).";
          document.getElementById("shopping-settings").open = true;
          document.getElementById("bridge-worker-url").focus();
          return;
        }
        window.open(deeplink, "_blank", "noopener,noreferrer");
        message.textContent =
          "Opening Bring: confirm the items there to add them to your list.";
      });
    document.getElementById("send-ourgroceries")
      .addEventListener("click", async event => {
        const message = document.getElementById("meal-message");
        const items = includedShoppingItems();
        if (!items.length) {
          message.textContent = "Add a dish or item first; there is nothing to send.";
          return;
        }
        const settings = loadBridgeSettings();
        if (!settings.workerUrl || !settings.key) {
          message.textContent =
            "Set your bridge Worker URL and key in Shopping settings " +
            "below first (one-time setup).";
          document.getElementById("shopping-settings").open = true;
          return;
        }
        const button = event.currentTarget;
        button.disabled = true;
        message.textContent = "Sending to OurGroceries…";
        try {
          const response = await fetch(`${settings.workerUrl}/ourgroceries`, {
            method: "POST",
            headers: {
              "content-type": "application/json",
              "x-cleanrecipe-key": settings.key
            },
            body: JSON.stringify(ourGroceriesPayload(items))
          });
          const data = await response.json().catch(() => ({}));
          if (!response.ok) {
            throw new Error(data.error || `Worker returned ${response.status}`);
          }
          message.textContent =
            `Sent ${data.added} item${data.added === 1 ? "" : "s"} to ` +
            `OurGroceries${data.list ? ` list “${data.list}”` : ""}.`;
        } catch (error) {
          message.textContent =
            `OurGroceries send failed: ${error.message}. ` +
            "Copy/CSV import below still works.";
        } finally {
          button.disabled = false;
        }
      });

    document.getElementById("publish-bring-list").addEventListener("click", async () => {
      const message = document.getElementById("meal-message");
      const items = includedShoppingItems();
      if (!items.length) {
        message.textContent = "Add a dish or item first; there is nothing to send.";
        return;
      }
      const issueUrl = githubBringIssueUrl(items);
      if (issueUrl.length <= 7000) {
        window.open(issueUrl, "_blank", "noopener,noreferrer");
        message.textContent =
          "Submit the GitHub issue and the items will be sent straight to your Bring list (the issue comments when done).";
        return;
      }
      const copied = await copyText(JSON.stringify(bringListPayload(items), null, 2));
      const params = new URLSearchParams({
        title: "Send shopping list to Bring",
        labels: "bring-list"
      });
      window.open(`https://github.com/Shamrayev365/Recipe-Scraper/issues/new?${params}`,
        "_blank", "noopener,noreferrer");
      message.textContent = copied
        ? "That list is too large for a prefilled link, so its JSON was copied. Paste it into the issue inside a ```json fenced block and submit; the items will be sent straight to Bring."
        : "That list is too large for a prefilled link and copying failed. Remove some items and try again.";
    });

    window.addEventListener("hashchange", route);
    renderCapturedRecipes();
  }

  initialiseControls();
  pullHouseholdState();
  loadData().catch(error => {
    document.getElementById("result-summary").textContent = error.message;
    document.getElementById("empty-state").hidden = false;
    document.getElementById("empty-message").textContent =
      "Check that data/search-index.json (or legacy data/recipes.json) and data/sources.json were deployed with the site.";
  });
}
