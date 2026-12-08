# CleanRecipe

CleanRecipe is a private household recipe search and reader for James and
potentially a few friends. It searches recipe titles, descriptions and
ingredients across configured sources, then presents a simplified recipe page
with photo, ingredients, method, metric conversion and serving multipliers.

## Architecture

CleanRecipe deliberately avoids a separate server, database and Cloudflare
Worker:

```text
Recipe sources
  RSS/Atom feeds + sitemaps advertised in robots.txt
            |
            v
GitHub Actions Python indexer (scripts/indexer.py)
  JSON-LD -> microdata/recipe-plugin markup -> metadata fallback
            |
            v
data/recipes.json + data/fetch-state.json committed to main
            |
            v
GitHub Pages static app (index.html + assets/)
  client-side search, filters, metric conversion and scaling
```

The indexer uses only the Python standard library. It applies timeouts,
response-size caps, retries with backoff, per-source request delays and
conditional requests using ETag/Last-Modified where a source provides them.
Previously extracted recipes are preserved if a later refresh is blocked or
fails; the app shows source health and whether each recipe was fully captured,
partly captured or metadata-only.

Starting sources are BBC Good Food, Serious Eats, Allrecipes, The Cozy Cook
and Connoisseurus Veg (retained from the earlier version of the app).

## GitHub setup

After this code reaches `main`, check these repository settings once:

1. **Settings → Pages → Build and deployment → Source:** choose
   **GitHub Actions**.
2. **Settings → Actions → General → Workflow permissions:** choose
   **Read and write permissions**. The indexer needs this to commit updated
   recipe data; the source-approval workflow needs it to commit
   `data/sources.json` and comment on the issue.
3. Optionally create the labels `add-source` and `add-source-approved`.
   The issue form and app submission link use `add-source`; only a repository
   collaborator should apply `add-source-approved`.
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
`robots.txt`.

## Local development

Run the tests:

```sh
python -m unittest discover -s tests -v
node --check assets/app.js
node --test tests/app.test.cjs
```

Serve the static app locally:

```sh
python -m http.server 8000
```

Then open <http://localhost:8000>. The seed `data/recipes.json` is intentionally
empty until the first indexer run, so the app shows an explanatory empty state
rather than fabricated recipes.

Run the indexer locally (this fetches the configured live sources):

```sh
python scripts/indexer.py
```

Useful limits:

```sh
MAX_RECIPES_PER_SOURCE=40 MAX_SITEMAP_URLS=150 python scripts/indexer.py
```

## Extraction and limitations

Extraction is attempted in this order:

1. RSS/Atom and sitemap discovery.
2. schema.org `Recipe` JSON-LD, including `@graph`, arrays and `mainEntity`.
3. Microdata and common WP Recipe Maker/Tasty Recipes markup.
4. Metadata-only fallback with a link to the original recipe.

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
- `data/recipes.json` — generated recipe index and source health.
- `data/fetch-state.json` — ETag/Last-Modified state for conditional requests.
- `scripts/indexer.py` — scheduled indexer/extractor.
- `scripts/add_source_from_issue.py` — approved-source automation.
- `.github/workflows/` — indexing, Pages deployment and source approval.
- `index.js` — retained legacy note; the former Cloudflare open proxy is gone.
