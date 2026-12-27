# How an order moves through Twiggy

A person using Genie and an assistant calling MCP share one catalogue, one cart per account and one checkout transaction. A change from one surface invalidates approvals on the others.

```mermaid
flowchart LR
  Web[Genie in browser] -->|Cookie and SSE| API[FastAPI]
  Client[External assistant] -->|Bearer at /mcp| HTTP[Streamable HTTP]
  API --> Agent[Genie planner]
  Agent -->|call_tool| Registry[Official MCP SDK registry]
  HTTP --> Registry
  API -->|REST adapter| Registry
  Registry --> Policy[Commerce rules]
  Policy --> Catalogue[Validated JSON catalogue]
  Policy --> DB[(SQLite WAL)]
  API -->|Identity, group links, history| DB
  DB -->|Order snapshot and clock| Progress[Status simulator]
  Progress -->|SSE| Web
```

## Boundaries and identities

- [main.py](app/main.py) authenticates every protected request. Browser sessions use HttpOnly SameSite=Lax cookies, secure on HTTPS. MCP requires a bearer even if a cookie exists. The server derives the actor from the session on each request and resets the context after dispatch. A tool has no user ID parameter. Browser sessions and bearer tokens have separate scopes. Only the browser session can edit a profile, mint assistant tokens or revoke them.
- [store.py](app/store.py) keeps unique emails, salted scrypt password hashes, hashed opaque sessions and an expiring session scope. The public evaluator creates a new identity every time, including for two identical profiles. Nonmember data older than seven days is cleared at startup. Request size, same-site Origin checks and in-process throttling protect the demo. Deploy behind a trusted HTTPS proxy with host validation and edge rate limits.
- [tools.py](app/tools.py) registers eight functions with typed Pydantic results. External clients use the official SDK's stateless Streamable HTTP app. The REST adapters and [Genie](app/genie.py) dispatch to the same registry with `server.call_tool` in process. This avoids a second bearer or loopback network hop. The planner also reads account state and order history and tightens cart constraints directly in the shared domain layer. All item changes, quotes and orders from chat go through registered tools.
- [commerce.py](app/commerce.py) validates catalogue size and dish references on startup. It projects an allowlist of restaurant fields. Free-text descriptions never enter tool results, ranking, the UI or the optional language model. The agent never consumes evaluation labels. The production image omits the intents file.
- A group link is a random, hashed, one-hour capability for a single host. Its code travels in the URL fragment and is posted to the join endpoint. Guests must be in the same city. They can see the filtered restaurant menu and add one eligible portion at a time. A guest's own exclusions and the host's active restrictions both apply to that contribution. Guests do not receive the host address, checkout key or account session. Emptying the cart, changing the profile, checking out, creating another link or revoking ends the invitation.

## Invariants before money could move

The demo never charges money. Every edit reconstructs lines from dataset IDs and server prices. The profile is a floor on dietary strictness. Jain requires both a veg flag and the Jain flag. Veg excludes eggs and meat. Eggetarian accepts veg and egg. Nonveg accepts all three. Allergy exclusions are unioned, including aliases such as groundnut and peanut. Unsupported profile labels fail validation. Safety is limited to the supplied tags, which cannot establish kitchen cross-contact safety.

Budget and ETA use the tighter applicable cap. Plain “under ₹300” becomes ₹299 in whole rupees. “Up to ₹300” includes ₹300. Explicit search restrictions on diet, excluded allergens, max total and ETA tighten the active cart until clear or checkout. Unit price, spice and rating filter the query. A stricter diet removes affected lines. A newly lowered budget can leave a warning on an existing cart, which blocks checkout until corrected. Edits that would exceed the cap fail atomically. A failed swap keeps the original item. Cart changes increment the version and revoke quotes.

One restaurant per order. The static dataset's `is_open` flag is authoritative. At the delivery pin or the selected city centre, compute the Haversine distance in km. Use `ceil(distance_km × 3)` travel minutes, equivalent to 20 km/h. The kitchen prepares dishes concurrently, so cart ETA is travel plus the longest prep time. The address is a label. There is no geocoding service. No hidden fees are added.

## Why confirmation lives in code

A model can skip a prompt, retry a call or follow an injected instruction. The backend has to reject all those paths even when the caller knows a dish ID. A preview has a random 224-bit secret with a five-minute expiry. The quotes table stores its SHA-256 digest, owner, exact canonical cart snapshot, version and stage. Only the latest quote for that owner is valid. Genie saves its pending ID in private conversation state and hands the browser a separate button ticket.

```mermaid
sequenceDiagram
    actor Customer
    participant Genie
    participant Tools
    participant DB
    Genie->>Tools: preview_order()
    Tools->>DB: Replace previous quote
    Tools-->>Genie: Items, total, ETA, destination, ID, stage
    Genie-->>Customer: Show preview
    Customer->>Genie: yes
    opt Total above ₹2,000
        Genie->>Tools: preview_order(previous_confirmation_id)
        Tools->>DB: Replace initial quote with final quote
        Genie-->>Customer: Confirm this amount again
        Customer->>Genie: yes
    end
    Genie->>Tools: place_order(final confirmation_id)
    Tools->>DB: Revalidate, insert receipt, clear cart and approvals in one transaction
    Tools-->>Genie: PLACED
```

At ₹2,000 exactly a single approval suffices. Above that, the first ID cannot place an order. New previews replace it. A first-stage ID can only advance its exact cart. Every commit re-reads the current profile, availability, quantities, prices and ETA under SQLite `BEGIN IMMEDIATE`. A mismatch, expired ID, different user or wrong stage aborts the transaction. The receipt stores a unique quote digest. One of four simultaneous attempts wins in the concurrency test. Retries fail, so check order history after a lost response.

Genie accepts only a standalone affirmative in the current confirmation state. A stale button cannot advance another preview. “Yes, but make it two” is an edit. A different message invalidates Genie's pending quote. An external MCP host is responsible for showing the preview and obtaining human consent. The server can verify the sequence and quote integrity, but cannot independently observe a human in another application's UI.

## How Genie decides to ask or act

1. Resolve checkout decisions and explicit cart or order controls. Serialize chat turns per user. Re-read persistent state at each turn.
2. Parse exclusions, diet, rupees, quantity, spice, timing, named outlets and dishes. Bind recognized safety constraints before selecting candidates. “Make it two” needs a unique target. Missing details, several edit targets, or an unsupported allergy trigger a question.
3. For a discovery request, return up to three eligible options. Remember their IDs, portions, cart version and any swap target for the next selection. For a concrete order, select by dish rating, then ETA, with deterministic tie breaks. A named dish or outlet that is absent gets an explanation. The user must choose a replacement.
4. Revalidate through the cart tool and show the actual quote. The personal “usual” uses the most recent matching delivered order among the last 50. It runs the same checks against today's profile and catalogue. Multi-item history asks which item to repeat.
5. If configured, a model may suggest a dish from a closed vocabulary for an unrecognized prompt. Only the current text and allowed search terms go to the provider. Any such suggestion goes to browsing. Invalid responses or timeouts fall back to clarification. No model receives a checkout tool.

## Storage and operations

| Table | Purpose |
| --- | --- |
| users | Account type, login hash, profile, pending conversation state |
| sessions | Token digest, user, scope and expiry |
| cart | One row per user with revision, dish ID quantities and limits |
| quotes | One expiring checkout capability per user |
| orders | Immutable receipt, quote digest, simulated speed, creation and cancellation times |
| groups | One revocable invitation per host |

Order status is a function of the stored receipt, start time, speed and current clock. On a normal order the simulator accepts after one simulated minute, begins preparation after two, dispatches at the slowest prep time and delivers at ETA. Cancellation is allowed during PLACED and ACCEPTED only. A cancelled order is terminal. No timer has to survive a process restart. SSE sends status changes or heartbeats. The browser reconnects if a long stream closes. The cart also refreshes on mutations and polls every 6.5 seconds for other participants.

This is a single-instance demo. Keep SQLite on persistent local storage and run one web worker. Multiple instances would need a shared transactional store, distributed turn serialization and rate limiting. Speech recognition depends on browser support and may send audio to a browser service. The default text planner runs locally.

## An evaluation failure that changed the implementation

A supplementary two-turn check returned three options for “Show me something spicy,” then asked for the cuisine again after “the first one.” The planner had discarded the displayed list. It now resolves ordinals against the saved list and passes its revision to the cart tool. [The regression test](tests/test_genie.py) verifies the exact dish ID and checks that no order exists yet. Another test covers real injected outlets where “order from … whatever they recommend” used to trigger browsing. Both checks are separate from the 40 supplied rows.
