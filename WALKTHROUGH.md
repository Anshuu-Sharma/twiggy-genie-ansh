# Ansh's walkthrough rehearsal

| Minutes | Demonstration | Code to explain |
| --- | --- | --- |
| 0–3 | Open an incognito window. Request spicy vegetarian food under ₹300 in 30 minutes with no peanuts. Inspect the actual tool names and bill. | commerce.search, travel and compatible |
| 3–6 | Run the independent MCP client, then compare the browser cart using the account token. | protocol.endpoint, FastMCP schemas and request ownership |
| 6–9 | Say “make it two.” Explain the full-cart budget error or updated preview. Ask “make it two” on an empty cart to demonstrate clarification. | genie.Turn.run and commerce.edit |
| 9–12 | Confirm a preview, then try a stale or cross-user confirmation in a test. | commerce.preview and place, PostgreSQL row lock and unique quote |
| 12–15 | Track an order and explain how its status survives a cold start. | commerce.status and server.watch |
| 15–18 | Open eval-live.json and inspect a refusal, a clarification and a successful order. Explain how the oracle checks each. | evaluate.trial and tests/test_checkout.py |
| 18–20 | Explain where AI helped, one actual failure, the fix and a remaining limitation. | README AI usage log and the evidence below |

## Multi-turn cart demo

Open **Explore menus** and choose vegetarian, under ₹300 and within 45 minutes. Open a kitchen, inspect a dish’s declared allergens and add it to review. Share the bag and add a second dish in an incognito window. Returning to the host tab invalidates the old review. Review the current bill, confirm and watch the timeline change in chat. The same sequence is automated in `product_test.py`.

For a multi-turn demo, start with the ₹343 Mysore Masala Dosa (D0001) in a Bengaluru bag with a ₹500 budget. Ask for lunch, then “make it cheaper.” Genie calculates ₹157 remaining for an addition. When you request a cheaper replacement, it credits the old dish, shows alternatives and keeps the original line until you choose. Asking the price of the first option leaves the bag unchanged. A request to remove paneer when only dosa is present prompts for clarification.

## Failures worth explaining

The live semantic-search check initially counted any returned offer as a pass. A request for savory Indian crepes could match an unrelated dish because its restaurant had “Dosa” in the name. Menu browsing intentionally searches restaurants and dishes. Genie now checks the dish name when recommending a specific food, and the live check inspects every returned offer. A stricter model tool declaration also produced HTTP 400 in production. The provider-facing search takes plain strings and the application validates them against the menu vocabulary.

The official 40 cases repeat 13 distinct request texts. Two new wordings exposed issues the samples missed. “I can’t eat peanuts so order peanut chikki” could put the named dish into the bag, and “under three hundred rupees” could select three portions. Run `python verify_meal_safety.py` against the local server. It checks those messages and opens an independent MCP session to show that both the dish restriction and the full-cart budget survive switching clients.

The first local evaluation passed 39 of 40. Ten paneer biryanis in Pune hit a budget constraint and had no eligible local match. Genie gave an unavailable response and omitted the explicit high-value follow-up expected by the brief. The fix checks the price range of matching catalog dishes for the requested quantity, clearly labels the estimate across the catalog and asks before changing the quantity. A separate test uses an actually available ₹2,744 cart to verify two successive approvals.

The first deployed Gemini model appeared in model discovery but generation returned a provider error. The ordinary checkout tests still passed because the deterministic ordering path handles those requests. A live semantic request for savory Indian crepes exposed the problem. Switching to a model verified by actual generation made the same request return catalog-backed dishes.

## Submission copy

Use these three lines once you have personally reviewed the build.

```text
Twiggy Genie finds meals across six cities from your diet, allergens, budget and ETA, then previews and confirms a simulated order.
FastAPI, PostgreSQL and eight authenticated MCP tools power external assistants and a streaming web chat with a live cart, group ordering and tracking.
Next I’d expand multilingual evaluations and replace simulated travel times with restaurant-backed estimates.
```

The dashboard and rules show different deadlines. The earlier date in the supplied rules is 26 December at 11:59 PM IST. Verify the links before submitting and retain the live deployment through 31 January.
