# CleanRecipe

CleanRecipe is a private household recipe search and reader for James and
potentially a few friends. It searches recipe titles, descriptions and
ingredients across configured sources, then presents a simplified recipe page
with photo, ingredients, method, metric conversion and serving multipliers.

## Architecture

The recipe index deliberately avoids a separate server and database;
an optional Cloudflare Worker (`worker/`) bridges shopping lists to
Bring and OurGroceries:

```text
Recipe sources
  RSS/Atom feeds + sitemaps advertised in robots.txt
            |
            v
GitHub Actions Python indexer (scripts/indexer.py)
  URL filtering -> unseen backfill -> due retries
  JSON-LD -> embedded JSON -> microdata/plugin/DOM -> metadata fallback
            |
            v
data/search-index.json + data/recipe-shards/*.json
+ data/index-state.json + data/fetch-state.json committed to main
            |
            v
GitHub Pages static app (index.html + assets/)
  compact search index; recipe bodies loaded lazily by shard
```

The indexer uses only the Python standard library. It applies timeouts,
response-size caps, retries with backoff, per-source request delays and
conditional requests using ETag/Last-Modified where a source provides them.
Previously extracted recipes are preserved if a later refresh is blocked or
fails; the app shows source health and whether each recipe was fully captured,
partly captured or metadata-only.

Phase 1 adds per-source recipe URL filtering, cursor-based backfill and
selective budgets. BBC Good Food only indexes `/recipes/...` pages (not
advertisements, competitions, articles or collections) and processes up to
400 candidates per run, with up to 20,000 sitemap candidate URLs considered.
BBC discovery starts from its configured `sitemap.xml` index and traverses
only `sitemaps/{YYYY}-Q{1-4}-recipe.xml` child sitemaps, newest first,
skipping post/editorial/page/review/glossary and Google News sitemaps.
Robots and sitemap discovery are fetched unconditionally (no
ETag/Last-Modified validators), and an empty sitemap queue is reseeded even
when saved state already lists seen sitemap files, so a 304 or migrated
state cannot strand historical backfill. Source health records sitemap
files fetched/queued/filtered and sitemap URLs discovered.
The Cozy Cook and Connoisseurus Veg process up to 150 each; Allrecipes and
Serious Eats, which currently block GitHub Actions with HTTP 403 (their child
sitemaps also present human checks), process up to 25 retries each. Both are
configured with their main `sitemap.xml` and only traverse generic
`sitemap_{n}.xml` children, excluding Google News sitemaps, so discovery
works immediately if automated access ever opens up. Stored pending backfill
URLs are capped per source (`pendingUrlLimit`, default 10,000; BBC 20,000)
so a suddenly accessible huge sitemap cannot bloat index state; source
health still reports the honest queued total, and unstored candidates are
rediscovered on the next run. Budgets and URL patterns live in
`data/sources.json`.

`data/index-state.json` records processed URLs, pending unseen URLs, sitemap
traversal progress and retry times. Unseen candidates are processed first,
then due metadata/partial retries, then stale extracted recipes. Blocked
pages back off (7, 14, then up to 30 days) rather than being marked done.
HTTP 429 responses are not retried inside a fetch; `Retry-After` is honoured
when it is longer than the normal backoff, and a source stops for the run
after repeated consecutive 429s (`rateLimitStopAfter`, default 3), keeping
unattempted candidates queued. Source health records `rateLimited`,
`rateLimitStopped` and `rateLimitRetryAfterSeconds`.
Existing recipes from the old full `data/recipes.json` count as known during
migration, and non-matching metadata records are pruned. Conditional
(ETag/Last-Modified) requests are only used to refresh already-extracted
recipes; metadata-only and partial retries always fetch the full page, so
an extractor fix can take effect on unchanged pages instead of a 304
reusing the old metadata record.

Starting sources are BBC Good Food, Serious Eats, Allrecipes, The Cozy Cook
and Connoisseurus Veg (retained from the earlier version of the app).
Vegetarian/vegan expansion sources added after audit are School Night Vegan
and Lazy Cat Kitchen (75 candidates/run each; Lazy Cat prioritises due
metadata retries), Rainbow Plant Life, Minimalist Baker and Madeleine
Olivia (50 each), plus Vegan Richa and Easy Cheesy Vegetarian (25 each with
longer request delays after HTTP 429 rate limiting in the first live run).
Second-wave sources added 9 December 2026: Love and Lemons (sitemap at
`/sitemap.xml` per robots.txt, not `sitemap_index.xml`), Tinned Tomatoes
(sitemap discovery only — its Blogger feed redirects to plain-HTTP
FeedBurner, which fails HTTPS validation; 25 candidates/run at a 3s delay
after HTTP 429s) and Jessica in the Kitchen after audit. Cookie and Kate
and Vegan Huggs were added in the same batch but removed the same day:
both returned HTTP 403 to GitHub Actions for sitemap/feed and pages,
yielding only metadata-only records, and reliably indexable sources are
preferred. Removing a source prunes its non-extracted records on the next
indexer run. An explicit empty `feedUrls` list disables homepage feed
discovery.
Trial/deferred after audit: It Doesn't Taste Like Chicken and Nora Cooks
(named AI crawlers disallowed), Pick Up Limes (no feed, premium/app content,
text/data-mining reservation), The Veg Space (schema/copyright concerns),
Chocolate Covered Katie (dessert-heavy, many nutrition/duplicate pages),
Oh My Veggies (older roundup/aggregator content), Oh She Glows and
Hurry The Food Up (see source audit). Metadata-only results are demoted
below extracted/partial recipes in search but remain visible. Each source
has a `timeBudgetSeconds` wall-clock budget (Allrecipes and Serious Eats:
60s, with a circuit breaker stopping after 3 consecutive HTTP 401/403
responses); source health records elapsed time and whether the time budget
or blocked circuit breaker stopped the source.

All of the WordPress-blog sources except the two rate-limited ones opt in
to the WordPress REST cascade step below; Vegan Richa and Easy Cheesy
Vegetarian stay opted out so the fallback's extra requests cannot worsen
their HTTP 429s.

## GitHub setup

After this code reaches `main`, check these repository settings once:

1. **Settings → Pages → Build and deployment → Source:** choose
   **GitHub Actions**.
2. **Settings → Actions → General → Workflow permissions:** choose
   **Read and write permissions**. The indexer needs this to commit updated
   recipe data; the source-approval workflow needs it to commit
   `data/sources.json` and comment on the issue.
3. Optionally create the labels `add-source`, `add-source-approved`,
   `import-recipe`, `import-recipe-approved` and `bring-list`. The app
   submission links use `add-source` / `import-recipe` / `bring-list`; only
   a repository collaborator should apply the `-approved` labels, and the
   Bring workflow only publishes issues opened by the repository owner.
4. Run **Actions → Index recipes and deploy → Run workflow** for the first
   index. It also runs daily at 05:17 UTC.

The Pages workflow deploys on pushes to `main`. The indexer commits data with
`[skip ci]` and deploys Pages itself in the same run, avoiding a workflow
loop. The approved-source workflow also commits with `[skip ci]`; the new
source is picked up by the next scheduled index or a manual indexer run.

## Adding sources

In the app, open **Sources → Add a source**.

- Saving stores the source immediately in that browser only. It is listed as
  “local only” and is not indexed yet.
- **Submit for permanent indexing** opens a prefilled GitHub issue. No access
  token is requested.
- A repository collaborator approves the issue by applying the
  `add-source-approved` label. The workflow validates the HTTPS URLs, adds the
  source to `data/sources.json`, comments and closes the issue.
- Local sources can be exported and imported as JSON. Importing affects only
  the current browser.

A feed URL is optional if a website URL is supplied: the indexer looks for an
RSS/Atom feed advertised by the homepage and sitemaps advertised in
`robots.txt`. Sources may also configure `sitemapUrls` plus
`sitemapIncludePatterns`/`sitemapExcludePatterns` to traverse only
recipe child sitemaps.

New permanent sources are added with `"wordpressRest": true` and
`"prioritiseMetadataRetries": true` by default, so they get the full
extraction cascade below without further configuration. Both are safe
no-ops where they do not apply: the REST step only runs after a successful
page fetch that still yields metadata/partial data (it never bypasses
401/403/429 blocks), validates host, slug and canonical link, and shares
the source's delay, budget and rate-limit stops; metadata-retry priority
simply reprocesses known metadata-only recipes before unseen backfill.

## Capturing blocked recipes (Allrecipes and Serious Eats)

Allrecipes and Serious Eats block automated access from GitHub Actions
(HTTP 403, and human checks on their child sitemaps), so the indexer can
only record metadata for them. CleanRecipe does not try to evade that: no
proxies, user-agent spoofing or CAPTCHA bypass. Instead, capture recipes in
your own browser, where you can already read them:

1. In the app, open **Sources → Capture blocked recipes** and drag the
   **Capture recipe for CleanRecipe** bookmarklet to your bookmarks bar
   (desktop browsers). The bookmarklet code is also shown copyable if you
   prefer to create the bookmark manually.
2. Open an Allrecipes or Serious Eats recipe page and click the bookmark.
   It extracts the page's schema.org `Recipe` JSON-LD (ingredients, method,
   photo, yield, times, categories), downloads a
   `cleanrecipe-<title>.json` file and copies the same JSON to the clipboard
   where the browser allows. It makes no external requests.
3. Back in CleanRecipe, import the JSON file or paste the copied JSON.
   The recipe is validated/sanitised, stored in that browser's local
   storage, merged into search and the recipe view (deduplicated by
   canonical URL, preferring the fuller record), and can be exported,
   deleted or cleared from the same panel.

On Android this is clunkier: Chrome has no bookmarks bar, and running a
bookmarklet generally means typing its name in the address bar and tapping
the bookmark suggestion. The reliable route is to capture on desktop, move
the JSON file to the phone (or paste the JSON), and import it there.

To make a captured recipe permanent for everyone, use **Submit for
permanent import** beside it. That opens a prefilled GitHub issue containing
the recipe JSON (label `import-recipe`); if the recipe is too large for a
prefilled link, the JSON is copied instead for pasting into the issue inside
a fenced `json` block. A repository collaborator approves by applying
`import-recipe-approved`. The import workflow strictly validates the
payload and merges it into `data/imported-recipes.json` (created on first
use; there is deliberately no empty seed file). The indexer merges imported
recipes into the catalogue, search index, shards and source health on its
next run, preserves them against later blocked/metadata fetches, and does
not refetch them from the blocked source.

## Meal Planning & Shopping List

The **Meal Planning & Shopping List** page builds a weekly shopping list
from planned dishes. Add a dish from search results or from its recipe
page (which uses the multiplier currently selected there); the dish's
ingredients are snapshotted into this browser's local storage, so the plan
survives index updates. Each dish's multiplier can be adjusted, dishes and
manual items can be removed, and the whole plan can be cleared.

Quantities are aggregated across dishes accounting for multipliers:
integers, decimals, fractions, mixed numbers and ranges (shopped at the
upper end) are parsed, converted to metric, and summed by normalised
ingredient within a unit family — mass in grams/kilograms, volume in
millilitres/litres, spoons in teaspoons/tablespoons, and count units
(cloves, tins, onions) only with the same unit. A tin or can with a known
weight counts as that weight, so `400g tin chickpeas` plus `200g
chickpeas` totals `600 g chickpeas`. Preparation notes are stripped and
names are generalised to the item you would buy, so variants merge and
waste is cut: extra-firm and firm tofu total as tofu, vegan parmesan
lists as parmesan (sourcing alternatives is your choice), potato
varieties become potatoes, "X or Y" alternatives shop for the first
term, and frozen vegetables merge with fresh. The original variant is
kept in each dish's contribution note. Genuinely distinct products stay
distinct: silken tofu, chickpea flour, coconut milk, chopped tomatoes,
tomato puree, icing and brown sugar, and plain versus self-raising
flour are not merged into their neighbours. Quantity-free lines list
just the item name with no quantity text, and fold into a quantified
item of the same name when one exists. Count-unit inversions merge too, so
`2 garlic cloves` totals with `7 cloves garlic` as `9 cloves garlic`
(likewise thyme sprigs, celery sticks and lasagna sheets), while a
head of garlic stays separate. Water and ice are left off the list
entirely; coconut water and similar are still shopped for. Each list
item shows which dishes contributed to it. Under **Stock Check**, tap
**Got** on anything already in the cupboard to leave it out of the
copied or published list (tap again to undo); the heading counts how
many items are still to buy versus got. Manual items can be added
and the list copied as text.

### Suggested Recipes

Both the search page and the meal-plan page show **Suggested
Recipes**: dishes that use up likely leftovers from the plan.
Aggregated quantities are compared with typical UK pack sizes
(400 g tofu block or tin, 400 ml coconut milk, 200 g spinach bag,
500 g yoghurt tub, herb bunch, whole lemon/onion/pepper and so on);
the part of the last pack the plan does not use counts as a
leftover. Dry store-cupboard staples (flour, rice, pasta, oils,
spices) are excluded because they keep. Candidate recipes are
matched by generalised ingredient name — vegan parmesan matches
parmesan, firm tofu matches tofu, silken tofu stays distinct —
using the search index, with top candidates enriched from their
shards for real quantities. Ranking is by number and quantity of
leftover/common planned ingredients used (perishables weighted
higher), then favourite status; already-planned and metadata-only
recipes are excluded and active dietary filters are respected.
Each suggestion shows its reason, a favourite star and an
**Add to meal plan** button; adding one re-ranks the list. Pack
sizes are heuristics, so treat leftovers as estimates.

### Household sharing

Meal plan, manual items, Got items and favourites can be shared
across a household as a single user. The original household uses
the bridge Worker URL and `CLEANRECIPE_KEY` exactly as before.
Other families need no Cloudflare account or key: **Create
household** on the meal-plan page mints an isolated household on
the same Worker (random id + token, only the token hash stored in
the `HOUSEHOLD_KV` namespace), and **Share with family** copies a
one-tap invite link for their household. State lives in Cloudflare
KV (`GET`/`PUT /household/state`); each browser keeps a local
offline copy, changes push automatically (debounced), the shared
plan is pulled on load and via **Refresh shared plan**, and last
change wins. Invite links carry credentials in their URL fragment,
so treat them as passwords; created households can replace their
invite link (token rotation) or delete the household from settings.
Full one-time Cloudflare steps for the Worker owner are in
`worker/README.md`. Without the KV binding the Worker returns 501
and the app stays local-only.

### Send to Bring (one tap) and OurGroceries (backup)

Both go through a small Cloudflare Worker in `worker/` (see
`worker/README.md` for the one-time deploy and secret setup). Paste
the Worker URL and key into **Shopping settings** on the meal-plan
page; they are saved in that browser only.

- **Send to Bring** encodes the aggregated list into a Worker URL
  that renders a schema.org Recipe page, then opens Bring's import
  deeplink for it. Confirm the items in Bring and they land on the
  shared list. No Bring email/password and no GitHub issue involved;
  the list is not stored by the Worker.
- **Send to OurGroceries** posts the items to the Worker, which adds
  them to the shared OurGroceries list via its unofficial web API
  (credentials held as Worker secrets), using OurGroceries' own
  category guess with a keyword aisle fallback. The app reports how
  many items were added and to which list.

Fallbacks remain under **Fallbacks: copy, CSV and GitHub issue**:
**Copy for OurGroceries** (paste into **Import items** on its
website), **Download OurGroceries CSV** (`Item,Category,Note` rows
with dish contributions in the note), and the older GitHub-issue
route, where a workflow tries Bring's unofficial API with
`BRING_EMAIL`/`BRING_PASSWORD` Actions secrets and otherwise
publishes `data/bring-shopping-list.html` for manual deeplink
import. The Worker routes can only be fully verified once deployed
against the real accounts.

## Local development

Run the tests:

```sh
python -m unittest discover -s tests -v
node --check assets/app.js
node --test tests/app.test.cjs tests/worker.test.mjs
```

Serve the static app locally:

```sh
python -m http.server 8000
```

Then open <http://localhost:8000>. The seed search index is intentionally
empty until the first indexer run, so the app shows an explanatory empty state
rather than fabricated recipes. The app still falls back to a legacy full
`data/recipes.json` if `data/search-index.json` is absent.

Run the indexer locally (this fetches the configured live sources):

```sh
python scripts/indexer.py
```

Optional manual caps (these only lower the per-source budgets):

```sh
python scripts/indexer.py --max-recipes-per-source 40 --max-sitemap-urls 150
```

## Extraction and limitations

Extraction is attempted in this order:

1. RSS/Atom and sitemap discovery, filtered by per-source recipe URL patterns.
2. schema.org `Recipe` JSON-LD, including `@graph`, arrays and `mainEntity`.
3. Embedded JSON such as `__NEXT_DATA__`, searched recursively for recipe data.
4. Microdata, WP Recipe Maker/Tasty Recipes markup and BBC recipe DOM classes.
5. A guarded visible recipe-card fallback: paired
   `ingredients-section`/`method-section` card classes, or exact
   Ingredients and Method/Instructions headings with list items and nearby
   yield/prep/cooking context (for Lazy Cat Kitchen-style cards without
   extractable schema, including duplicated mobile/desktop headers and
   section labels). The card parser recovers from malformed markup, such
   as Lazy Cat Kitchen's print-icon `/>/svg>` close, instead of discarding
   every block after it.
6. WordPress REST fallback, for sources with `"wordpressRest": true`
   (the default for newly added sources, and enabled for the existing
   WordPress blogs Connoisseurus Veg, The Cozy Cook, School Night Vegan,
   Lazy Cat Kitchen, Rainbow Plant Life, Minimalist Baker and Madeleine
   Olivia). If a successfully fetched page still yields metadata/partial
   data, the public WordPress REST post is fetched by slug — the final URL
   path segment, so nested permalinks such as School Night Vegan's
   `/home/<slug>` work — and its `content.rendered` is run through the
   same extractors. This exists because GitHub Actions sometimes receives
   pages without the recipe card (Lazy Cat Kitchen), while the REST post
   content contains it; robots.txt does not disallow `/wp-json/`. The
   fallback uses no authentication, validates host, slug and canonical
   link (exact path, ignoring a `www.` host prefix), caps content size,
   and shares the source's request delay, candidate budget and HTTP 429
   stop/backoff. It is deliberately not enabled for BBC Good Food,
   Allrecipes or Serious Eats (not WordPress blogs; the latter two block
   automated access), nor for Vegan Richa and Easy Cheesy Vegetarian,
   whose repeated HTTP 429s extra requests could worsen. Source health
   records `wordpressRest` attempt/extracted/partial/no-match/error
   counts, with no-matches split into `noMatchReasons` (`empty`,
   `slugMismatch`, `linkMismatch`, `noContent`, `extractionMetadata`),
   plus `contentDiagnostics` counts over the REST content received.
7. Metadata-only fallback with a link to the original recipe. For sources
   that block automated access outright (HTTP 403), the browser-capture
   bookmarklet above is the route in; CleanRecipe does not evade blocks.

Fetches advertise and decode `gzip`/`deflate` bodies (urllib does not
decompress automatically). Source health records `domCardDiagnostics`
counts for pages that ended metadata/partial — heading, context, section
list-item and class-card counts, with no recipe content — so a card miss
can be distinguished from a consent/bot variant page.

No indexer can guarantee access to a site that blocks automated requests,
requires JavaScript or a login, or changes its markup. CleanRecipe records
that honestly as metadata-only instead of pretending the recipe was captured,
and it keeps any earlier successful extraction.

Metric conversion covers weight, volume, common cup-to-gram ingredient
densities, serving multipliers and Fahrenheit temperatures in the method.
Cup conversions are necessarily approximate for some ingredients; the recipe
page can switch back to original quantities. Dietary filters use publisher
labels where available and ingredient keyword inference otherwise, so treat
them as a finding aid rather than an allergen guarantee.

## Files

- `index.html`, `assets/app.css`, `assets/app.js` — static app.
- `data/sources.json` — permanent source configuration.
- `data/recipes.json` — Phase 1 manifest pointing at the search index/shards.
- `data/search-index.json` — compact searchable records and source health.
- `data/recipe-shards/shard-*.json` — full recipe bodies, 250 per shard.
- `data/index-state.json` — backfill cursor, pending URLs and retry state.
- `data/fetch-state.json` — ETag/Last-Modified state for conditional requests.
- `data/imported-recipes.json` — browser-captured recipes for blocked
  sources, created by the approved import workflow (absent until first use).
- `scripts/indexer.py` — scheduled indexer/extractor.
- `scripts/add_source_from_issue.py` — approved-source automation.
- `scripts/import_recipe_from_issue.py` — approved captured-recipe import.
- `scripts/send_to_bring_from_issue.py` — sends the aggregated shopping
  list directly to Bring via its unofficial API (Actions secrets).
- `scripts/publish_bring_list_from_issue.py` — fallback: publishes the
  aggregated shopping list page for Bring deeplink import.
- `data/bring-shopping-list.html` — published shopping list (created by
  the Bring workflow; absent until first publish).
- `.github/workflows/` — indexing, Pages deployment, source approval,
  captured-recipe import and Bring list sending.
- `worker/` — Cloudflare bridge Worker for Bring/OurGroceries sending.
- `index.js` — retained legacy note; the former Cloudflare open proxy is gone.
