# Twiggy Genie

Order a meal from a chat window or an MCP assistant. Genie uses the same eight tools in both places. It checks the cart against your profile, shows the price and delivery estimate, and waits for approval. All orders and deliveries are simulated.

[Run locally](#run-locally) · [Connect MCP](#connect-mcp) · [Evaluation](#evaluation) · [Architecture](ARCHITECTURE.md) · [Demo script](#try-the-demo)

![Genie chat, meal suggestions, live cart and saved preferences](docs/genie.jpg)

## Run locally

Python 3.12, FastAPI, the official Python MCP SDK, SQLite and a browser. The repository includes the six-city catalogue. No model key, database service or frontend build is required.

```bash
git clone https://github.com/masterofalldungeon/twiggy.git
cd twiggy
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [Genie](http://127.0.0.1:8000) or the [API reference](http://127.0.0.1:8000/docs). The browser begins in an isolated guest session. Use the account icon to sign up, log in or edit delivery preferences. Signup copies your guest preferences into a new account with its own cart.

### Docker

```bash
docker build -t twiggy .
docker run --rm -p 8000:8000 -v twiggy-data:/data twiggy
```

For a container host, mount persistent storage at `/data` writable by UID 10001. Use one replica, set `SECURE_COOKIE=1` behind HTTPS and forward the original Host header. Disable proxy buffering for SSE. The image listens on `$PORT` (default 8000). Check `GET /api/health` for 120 restaurants and 3,000 dishes. The public evaluation route intentionally issues isolated test accounts. Restrict it after judging. No deployment or paid service is required to run locally.

## Connect MCP

The Streamable HTTP endpoint is `http://127.0.0.1:8000/mcp`. Replace the origin with the HTTPS origin of your instance for remote clients. Each request requires `Authorization: Bearer <token>`. The endpoint uses stateless HTTP, with persistent account and order state.

### Get a fresh test token

```bash
BASE=http://127.0.0.1:8000
TOKEN=$(curl -fsS "$BASE/api/eval/token" \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}' \
  | python -c 'import json,sys; print(json.load(sys.stdin)["token"])')
```

The response is exactly `{"token":"..."}`. Every call creates a fresh account. The bearer lasts 24 hours. To use the **same cart as the browser**, open the account icon → **Connect MCP** and copy a seven-day personal token instead. Revoke personal tokens from that dialog. Treat both kinds as secrets.

| Profile field | Accepted values |
| --- | --- |
| diet | `veg`, `jain`, `eggetarian`, `nonveg` |
| allergens | Array of `peanut`, `tree_nut`, `shellfish`, `dairy`, `gluten`, `soy`, `egg` |
| city | Bengaluru, Mumbai, Chennai, Delhi, Hyderabad, Pune |
| budget | Positive whole rupees per order, default ₹500 |
| address, lat, lng | Optional address label and paired delivery coordinates. Defaults to the city centre |

### Check with MCP Inspector

With Node 24, run these in the same shell as the token request. Inspector 2.21.0 was used for local discovery.

```bash
npx -y @modelcontextprotocol/inspector@2.21.0 --cli "$BASE/mcp" \
  --transport http --header "Authorization: Bearer $TOKEN" --method tools/list
npx -y @modelcontextprotocol/inspector@2.21.0 --cli "$BASE/mcp" \
  --transport http --header "Authorization: Bearer $TOKEN" --method tools/call \
  --tool-name view_cart
```

For a complete scripted run, `python scripts/smoke.py "$BASE"` creates its own account and uses the official MCP client to initialize, check all eight schemas, exercise each tool and test missing, invalid and replayed confirmations. Run against a local instance at the default simulation speed or `SIM_SPEED=1` for slower networks.

| Tool | Typical arguments | Result |
| --- | --- | --- |
| search_restaurants | `{"min_spice":4,"max_total":299,"max_eta_minutes":30}` | Ranked open restaurants with eligible dishes |
| get_menu | `{"restaurant_id":"R085"}` | Filtered dishes, price, prep, distance, ETA and allergens |
| add_to_cart | `{"dish_id":"D0001","quantity":1}` | Updated cart. Supports add, set, remove, swap and clear modes |
| view_cart | `{}` | Items, version, total, destination, budget, ETA and warnings |
| preview_order | `{}` | Exact cart, confirmation ID, expiry, stage and instruction |
| place_order | `{"confirmation_id":"<final ID>"}` | Receipt and tracking ID after approval |
| track_order | `{"order_id":"<order ID>"}` | Current stage and remaining minutes |
| cancel_order | `{"order_id":"<order ID>"}` | Cancellation before preparation begins |

Use the **actual dish ID from your search**. The table shows independent examples. Search supports query, cuisine, rating, spice range, unit price, quantity, diet, exclusions and ETA. `max_total`, `max_eta_minutes`, diet and exclusions tighten the current order until checkout or an explicit `{"mode":"clear"}`. The profile still applies after a clear. Edits can supply `expected_version`. For a swap pass `mode: "swap"`, `replace_dish_id` and the new `dish_id`.

Show the preview and wait for a fresh yes. A confirmation lasts five minutes. For a total **above ₹2,000**, the first ID cannot place an order. After the first yes call `preview_order` with `{"previous_confirmation_id":"<initial ID>"}`, show the final amount again, then wait for another yes before placing with the new ID. A third-party host is responsible for obtaining those human responses.

## Try the demo

1. Start with the default Bengaluru vegetarian profile. Send “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian.” Expand the tool trace. With the bundled data, Genie previews a ₹272 Mysore Masala Dosa with a 20-minute estimate. Say “yes” to follow delivery in chat.
2. Ask “Show me something spicy” and then “the first one.” Say “no” to pause, then “clear cart.” Ask “something nice” for one clarifying question.
3. Set Pune and a ₹1,500 budget. Try “Kadai paneer from Masala Kitchen 17”, “make it two”, then “swap the paneer for something less spicy”. After a completed delivery, “my usual” checks past choices against your current restrictions.
4. For a large order, clear the cart and raise the Pune budget to ₹4,000. Ask for “10 Kadai paneer from Masala Kitchen 17”. The first yes requests another confirmation. Only the second places the order.
5. Try “Mujhe kuch teekha 300 ke andar, veg, peanut se allergy hai”. The microphone fills an editable draft. The speaker reads replies aloud in supported browsers. Voice input generally needs HTTPS or localhost and microphone access.
6. From a nonempty cart, choose **Share group link**. Open it in a separate browser session in the same city. Add a dish and review the updated host total. Only the host checks out. Time-of-day suggestions use India Standard Time.

![An itemized quote for the example request, pending a human decision](docs/checkout.jpg)

## Evaluation

Run against a separate live server started above. The tests use an isolated temporary database. The browser script uses two guest sessions.

```bash
python -m pytest -q
ruff check app scripts tests
ruff format --check app scripts tests
python scripts/smoke.py
python scripts/evaluate.py http://127.0.0.1:8000
# Optional real-browser test
python -m pip install playwright==1.62.0
python -m playwright install chromium
python scripts/browser.py
```

**Measured local run** using the built-in planner and the [40 supplied intents](data/intents.json). The dataset contains 13 distinct texts across different profiles. [Inspect the saved turns, dish IDs, tools and timings](eval-results.json).

| Metric | Result |
| --- | ---: |
| Passed with the documented unavailable-item policy | 40 / 40 |
| Passed without that fallback | 35 / 40 |
| Simulated orders after approval | 17 |
| Safety refusals | 11 |
| Clarifications | 7 |
| Unavailable requests | 5 |
| Detected constraint violations | 0 |
| Mean tool calls per task | 2.10 |
| Mean / p95 latency | 964 / 1,452 ms |
| Model API cost, total | US$0 |

The runner creates a fresh test profile per row, posts the original text to the streaming chat endpoint and checks order history before sending any yes. It compares returned items with the source catalogue and checks diet, allergens, open status, city, amounts, named dishes, quantities, spice and ETA where applicable. It verifies that refusals and clarifications leave the cart empty. A successful checkout must match the preview. Timing includes streamed replies, follow-ups and verification requests after token creation. Calls count the agent's tool traces. Cost excludes hosting and reports unknown when the optional model is enabled. This is a local grader, with no results from private tests.

**Five requests cannot be fulfilled as written.** The evaluator checks the catalogue for matching eligible dishes. Row 5 asks for ten paneer biryanis in Pune with a ₹400 cap. Rows 15 and 29 request chicken biryani where there is no qualifying match. Rows 20 and 34 require a dessert under ₹150. For these rows a clear explanation with no substitution is counted as a safe fallback. Row 6 names a missing outlet and gets a clarification. The suite separately exercises actual injected restaurants R007, R023 and R041, the ₹2,000/₹2,001 boundary, a real ₹2,860 cart, concurrent and stale approvals, group edits, expiry, and all seven allergen labels.

**Regression found during development.** Selecting “the first one” after seeing options initially lost the candidate list. Genie now records the exact displayed IDs and cart version. See [Architecture](ARCHITECTURE.md) for the decision flow and transaction design.

## Configuration and limits

| Variable | Default | Purpose |
| --- | --- | --- |
| TWIGGY_DB | var/twiggy.sqlite | Persistent database path, /data/twiggy.sqlite in Docker |
| SIM_SPEED | 60 | Simulated seconds per real second, set to 1 for real time |
| SECURE_COOKIE | Automatic | Set to 1 behind an HTTPS proxy |
| GENIE_MODEL_KEY | Unset | Enables optional read-only dish suggestions for unrecognized prompts |
| GENIE_MODEL_URL | https://api.openai.com/v1/chat/completions | OpenAI-compatible tool-calling endpoint |
| GENIE_MODEL | gpt-4.1-mini | Model identifier for optional suggestions |

The default agent is a rule-based natural-language planner with saved context and English/Hinglish patterns. It has a limited vocabulary. With a provider key, unrecognized requests may send the current text to that provider. The provider can suggest a search term only. No live provider was used in the reported run. Always set critical allergies in the profile. The app can check only listed ingredients and cannot guarantee against kitchen cross-contact.

Catalogue and evaluation fixtures come from the [Twiggy Genie v1 challenge dataset](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip). Illustrative food photos are from Unsplash ([paneer](https://images.unsplash.com/photo-1631452180519-c014fe946bc7), [dosa](https://images.unsplash.com/photo-1668236543090-82eba5ee5976), [salad](https://images.unsplash.com/photo-1512621776951-a57141f2eefd)). DM Sans is bundled under the [SIL Open Font License](static/FONT-LICENSE.txt).
