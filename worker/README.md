# CleanRecipe bridge Worker

One small Cloudflare Worker powers both shopping integrations:

- **Bring (one tap):** `GET /bring/<encoded list>` renders a
  schema.org Recipe page that Bring's import deeplink fetches.
  Stateless — the list is encoded in the URL, nothing is stored.
- **OurGroceries (backup):** `POST /ourgroceries` with header
  `X-CleanRecipe-Key` adds items to your shared OurGroceries list
  using its unofficial web API.

## One-time setup

1. Create a free Cloudflare account if you do not have one.
2. Deploy the Worker, either way:
   - **Dashboard:** Workers & Pages → Create → Worker → name it
     `cleanrecipe-bridge` → Edit code → replace the contents with
     `cleanrecipe-bridge.js` → Deploy. Note the `*.workers.dev` URL.
   - **Wrangler:** from this folder, `npx wrangler deploy`
     (uses `wrangler.toml`).
3. Add secrets (dashboard: Worker → Settings → Variables and
   Secrets → Add → Secret; or `npx wrangler secret put NAME`):
   - `CLEANRECIPE_KEY` — a long random string you invent. The same
     value goes into CleanRecipe's meal-plan settings.
   - `OUR_GROCERIES_EMAIL` — your OurGroceries account email.
   - `OUR_GROCERIES_PASSWORD` — your OurGroceries password.
4. Optional plain variables:
   - `OUR_GROCERIES_LIST_NAME` — exact list name to add to
     (default: first shopping list).
   - `ALLOWED_ORIGIN` — browser origin allowed to POST
     (default `https://shamrayev365.github.io`).
5. Create an OurGroceries account (email + password), create a
   shopping list, and share it with your household from the app.
6. In CleanRecipe → Meal Planning & Shopping List → Shopping
   settings, paste the Worker URL (e.g.
   `https://cleanrecipe-bridge.<you>.workers.dev`) and the
   `CLEANRECIPE_KEY` value. Saved in that browser only.

## Check it works

- Open the Worker URL: it should say `CleanRecipe bridge OK`.
- CleanRecipe → **Send to Bring** should open Bring's import screen.
- CleanRecipe → **Send to OurGroceries** should report how many
  items were added and to which list.

## Notes

- The Bring link contains your shopping list in encoded form.
  Anyone with the link can read it, so treat it like the list
  itself; it is not stored anywhere by the Worker.
- The OurGroceries API is unofficial and may change; if it breaks,
  the copy/CSV import in CleanRecipe still works.
- Never put the secrets in this repository or in chat.
