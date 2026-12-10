# CleanRecipe bridge Worker

One small Cloudflare Worker powers the shopping integrations and
household sharing:

- **Bring (one tap):** `GET /bring/<encoded list>` renders a
  schema.org Recipe page that Bring's import deeplink fetches.
  Stateless — the list is encoded in the URL, nothing is stored.
- **OurGroceries (backup):** `POST /ourgroceries` with header
  `X-CleanRecipe-Key` adds items to your shared OurGroceries list
  using its unofficial web API.
- **Household sync:** `GET`/`PUT /household/state` with header
  `X-CleanRecipe-Key` stores one shared state document (meal plan,
  manual items, Got items, favourites) in a Cloudflare KV namespace
  bound as `HOUSEHOLD_KV`. The whole household uses the same key and
  acts as a single user; last change wins. Without the KV binding
  the endpoint returns a clear 501 and the app stays local-only.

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

## Household sync setup (share the plan with your wife)

The app code and Worker code support sharing already; these one-time
Cloudflare steps switch it on:

1. **Create a KV namespace:** Cloudflare dashboard → Storage &
   Databases → KV → Create a namespace → name it e.g.
   `cleanrecipe-household`. (Wrangler alternative:
   `npx wrangler kv namespace create HOUSEHOLD_KV`, then add the
   printed `[[kv_namespaces]]` block to `wrangler.toml` — a commented
   template is already there.)
2. **Bind it to the Worker as `HOUSEHOLD_KV`:** Workers & Pages →
   `cleanrecipe-bridge` → Settings → Bindings → Add → KV namespace →
   variable name exactly `HOUSEHOLD_KV`, select the namespace → Save.
3. **Redeploy the updated Worker code:** Workers & Pages →
   `cleanrecipe-bridge` → Edit code → replace the contents with the
   current `cleanrecipe-bridge.js` from this repository → Deploy.
   (Bindings and secrets survive a code redeploy.)
4. **Set the household key if it is not set yet:** Worker → Settings
   → Variables and Secrets → Add → Secret → name `CLEANRECIPE_KEY`,
   value a long random string you invent. This one key is the whole
   household login — the same value on every device. (It is also the
   OurGroceries key; no separate account system.)
5. **On your phone:** CleanRecipe → Meal Planning & Shopping List →
   Shopping settings → paste the Worker URL and the key, tick
   **Share meal plan & shopping list with my household**, save. The
   status line should say “Shared plan synced”; your current local
   plan seeds the shared state.
6. **On your wife's phone:** either repeat step 5 with the same URL
   and key, or on your phone tap **Copy household invite link** in
   Shopping settings and send her the link privately. Opening it
   configures her phone and turns sharing on. The link contains the
   key in its `#` fragment (never sent to a server), but treat it as
   a password — anyone holding it can read and change the shared
   plan, so do not post it publicly. The app strips it from the
   address bar after setup.

Day to day: changes push automatically a moment after you make them,
the shared plan is pulled when the app loads, and **Refresh shared
plan** on the meal-plan page pulls on demand. If two people edit at
once, the later change wins the whole plan. Offline edits stay in
that browser and push on the next change or refresh once back online.
