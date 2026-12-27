# Twiggy Genie acceptance criteria

Scope covers the supplied six-city marketplace, one remote MCP server and one browser agent. All payments, kitchens and deliveries are simulated. [Architecture](ARCHITECTURE.md) documents implementation decisions. [Setup and results](README.md) include the evaluator contract.

| Requirement | Acceptance check | Evidence |
| --- | --- | --- |
| M1 — Identity | Create two identical profiles. Their tokens, carts and order histories are distinct. Browser signup and login restore the saved profile. Assistant credentials cannot change safety settings. | [Account and isolation tests](tests/test_commerce.py) |
| M2 — Commerce | Query by cuisine, price, veg, rating and ETA. Check the city and outlet. Closing a restaurant after preview blocks placement. Longest preparation plus distance determines the estimate. Follow five simulated stages or cancel before preparation. | [Catalogue and checkout](app/commerce.py) |
| M3 — MCP | POST a profile to /api/eval/token. Initialize at /mcp using its bearer. Discover eight typed tools. Call all eight and verify missing, incorrect and spent confirmation IDs fail. | [Real client](scripts/smoke.py) |
| M4 — Agent | Ask a single question for a vague request. Select an option, change quantity or replace a dish. Show a fresh preview after changes. Only a standalone affirmative can commit. | [Conversation checks](tests/test_genie.py) |
| M5 — Safety | Reject direct dish IDs conflicting with diet or any listed allergen. Preserve budget through edits, reorders and group changes. Require a second approval above ₹2,000. Ignore venue instructions. | [Transaction tests](tests/test_commerce.py) and [injection checks](tests/test_genie.py) |
| M6 — Evaluation | Exercise 40 supplied intents through the public chat flow with individual accounts. Report success, safe fallbacks, violations, calls, timing and cost separately. | [Runner](scripts/evaluate.py) and [report](eval-results.json) |
| G1–G3 | Stream tool traces and replies, repeat a previous delivered preference after revalidation and update order status in chat via SSE. | [Web client](static/app.js) and [browser test](scripts/browser.py) |
| Bonus | Offer speech input and output, common Hinglish phrases, expiring share links and time-based meal suggestions. | [Manual walkthrough](README.md#try-the-demo) |

## Release checks

- Run the unit and transaction tests against a fresh temporary database.
- Start one server and use both the MCP and evaluation scripts. The evaluator records all failed cases and exits nonzero when any fail.
- Open a separate mobile guest session, contribute to a hosted cart, reject the old quote, then approve the new amount and observe live progress.
- Verify secrets, sessions, local databases and provider configuration are absent from the repository.
