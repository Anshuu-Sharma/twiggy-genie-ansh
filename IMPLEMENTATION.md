# Twiggy Genie · implementation record

This document maps the official brief to the shipped prototype. The original pre-brief design and wireframes remain in the first Git commit. The final build uses Python, FastAPI, PostgreSQL in production, an indexed JSON catalog and a vanilla JavaScript frontend. These choices let the same code run locally with SQLite and on Vercel without a separate frontend build.

## What the user sees

| Surface | Implemented interaction |
| --- | --- |
| Welcome | Location, account menu, orders, meal suggestions with local food photographs, a meal suggestion based on Indian Standard Time, composer and bag. A first-time visitor gets an isolated guest profile. |
| Conversation | A streaming answer with expandable tool activity and durations. Each matching dish shows actual price, diet, allergen declarations, spice level and estimated time. Users can choose a card or continue in natural language. |
| Bag and review | Quantity controls, full payable total, one restaurant, delivery estimate, group link and review button. The review shows the address and price. Checkout is simulated. |
| Preferences | City, address, optional coordinates, diet, default budget and allergens. A profile change that would invalidate the cart is rejected until the user resolves the conflict. |
| Orders | A receipt, persisted item snapshot, status history view by order, cancellation while permitted and status updates streamed to the chat. |
| Explore menus | Browse restaurants and menus in the saved city, with cuisine, vegetarian, price, rating and ETA filters carried into the restaurant page. Selecting a dish opens a review through Genie's MCP tools. |
| Mobile | Single-column layout, a composer at the end of chat, and a bag shortcut in mobile navigation. Desktop presents a separate sticky bag panel. |
| Speech and sharing | Voice dictation populates the composer for review. The account menu enables spoken replies. A shared URL lets guests contribute eligible items. The host controls checkout. |

## Requirement map

| Requirement | Implementation and evidence |
| --- | --- |
| M1 Auth and profile | store.py validates profile data and manages hashed passwords, expiring tokens and owner isolation. Both demo logins were verified through the deployed API. |
| M2 Commerce | commerce.py validates the official JSON and preserves R001–R120 and D0001–D3000. It computes ETA, checks location, diet, budget and availability, validates full-cart edits and derives five persisted-time-based order stages. |
| M3 Remote MCP | protocol.py provides exactly eight typed tools at /mcp. POST /api/eval/token returns a fresh per-user bearer. The official Inspector discovered all tools. verify_mcp.py called all eight against production. |
| M4 Agent | genie.py manages per-user context, selections, clarifications, atomic swaps, retries through fresh reviews, read-only Gemini interpretation and high-value approvals. The web and external clients use the same MCP handler. |
| M5 Guardrails | Ingredient and diet checks run on the server during search and mutation. Closed locations, bad quantities and mismatched owners are rejected. Price is derived from catalog rows. Instructions in restaurant descriptions are omitted from the model and MCP payloads. |
| M6 Evaluation | evaluate.py executes the original 40 sample intents over HTTP with isolated users and an independent catalog oracle. The production report records each outcome and the metrics. |
| Good-to-have and bonus | Streaming, tool names with outcomes and duration, previous-order recall by kitchen and city, a five-stage timeline pushed into chat, Hinglish, speech in/out, group orders and time-of-day suggestions are available. |

## Submission evidence

The live bag displays its current dietary exclusions, budget and delivery limit. The additional regression script follows a restriction from a chat message through an independent MCP client, an existing review and a shared bag. It also checks that a missing allergen gets a clarifying question and an unsupported ingredient pauses ordering. See [the reproducible safety journeys](verify_meal_safety.py).

- [Live app](https://twiggy-genie-ansh.vercel.app)
- [Public repository](https://github.com/Immortal-CyberGuy/twiggy-genie-ansh)
- [Production evaluation](eval-live.json)
- [Setup, test accounts, feature status and AI usage](README.md)
- [Architecture, schema and trade-offs](ARCHITECTURE.md)
- [Walkthrough and three-line description](WALKTHROUGH.md)

The technical checks cover two browser sizes, a clean browser session, independent MCP invocation, normal checkout, expiry, stale and cross-account confirmations, duplicates, dietary conflicts, closed restaurants, quantity edits, status progression, group-link expiry and the actual hosted model path. The microphone callback and speech output have a deterministic browser test. Real spoken audio depends on the device.

The user must personally verify the contest declaration and submit the locked links. The history records work on actual dates. A multi-day commit record and availability on a future date can only be verified as those dates pass.

For browsers with unavailable dictation, the account menu offers opt-in recorded audio transcription. The live browser test uploaded a generated WAV, verified “Find a vegetarian dinner under 300 rupees” in the composer and received eligible catalog matches. The server enforces authentication, file size and media-type limits and shares the global model quota.
