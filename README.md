# Twiggy Genie

Ask for a spicy vegetarian meal under ₹300, within 30 minutes, without peanuts. Genie checks the official catalog, shows the cart and waits for approval. Orders are simulated. [Open the live app](https://twiggy-genie-ansh.vercel.app) · [Remote MCP endpoint](https://twiggy-genie-ansh.vercel.app/mcp) · [HTTP API schema](https://twiggy-genie-ansh.vercel.app/docs)

## Try it

Open the app in an incognito window for a fresh, isolated guest. Select the city in the header to edit the address, coordinates, diet, allergens and budget. Try the example above, then “make it two” or “swap it for something less spicy.” The projected full cart must still satisfy your constraints. Review the bill and say “yes.” Over ₹2,000, Genie asks a second time. Use Orders to track or cancel before preparation.

The account menu supports signup, login, speech output and copying the current account’s MCP URL and bearer token. To compare clients, copy the token from the account whose bag you want to see.

**Explore menus** shows open restaurants near your saved delivery location. Filter by cuisine, vegetarian dishes, price per dish, restaurant rating and delivery time. Filters carry into each menu. Use **Add** to bring a dish into Genie for a bill and confirmation. Orders show a five-stage delivery timeline. A new review is available when a friend changes the shared bag. **Your last pick** recalls one dish from a prior order in your city. In chat, try “What was my usual from Chaat Hub 1?” using a kitchen from your history.

The bag shows the active meal budget, ETA and exclusions. “No peanuts for this meal” applies to the bag across chat, MCP and shared edits. “I’m allergic to peanuts” also saves peanut in Preferences and Genie tells you it did so. You can edit saved allergens in Preferences. For an ingredient absent from the dataset, such as sesame, Genie pauses ordering because it cannot verify the request.

For voice input, use the microphone for browser dictation or choose **Account → Transcribe a voice recording**. Submitting a recording sends it to Gemini for transcription. Review the editable transcript and press Send. The server processes the clip in memory. Audio transcription shares the project's daily Gemini limit.

| Shared test login | Password | Initial profile |
| --- | --- | --- |
| mira@twiggy.example | TwiggyDemo26! | Bengaluru, vegetarian |
| kabir@twiggy.example | TwiggyDemo26! | Mumbai, eggetarian |

These deliberately public logins are for repeatable demos. Use a fresh guest for isolated testing and fictional delivery details.

## Run on your machine

Requires Python 3.12. The web assets and official dataset are included. Windows PowerShell commands follow.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8765
```

Open [the local app](http://127.0.0.1:8765). In a second terminal, run `.\.venv\Scripts\python.exe seed_demo.py` to create the shared logins. On macOS/Linux use `.venv/bin/python`. Startup validates and indexes the JSON catalog, creates missing tables and preserves existing orders. A frontend compilation step is unnecessary. Optional frontend tooling uses `npm ci`.

| Variable | Purpose |
| --- | --- |
| `TWIGGY_DB` | SQLite file path for local development. Defaults to twiggy.sqlite. |
| `DATABASE_URL` | Production PostgreSQL URL. A nonempty value selects PostgreSQL. |
| `PUBLIC_HOST` | Custom public hostname permitted by MCP. Vercel-provided deployment hostnames are read automatically. |
| `GEMINI_API_KEY`, `GENIE_MODEL` | Optional server-side Gemini interpretation for unfamiliar requests. Production uses gemini-3.1-flash-lite. Set the model to off for deterministic-only runs. Limited to 50 attempted model requests per UTC day globally. |
| `STAGE_SECONDS` | Seconds per simulated order stage. Defaults to 20. |

## Connect an MCP client

The evaluator bootstrap creates a **new user every time**. All eight tools use the returned token. The following PowerShell works against the deployed app.

```powershell
$base = 'https://twiggy-genie-ansh.vercel.app'
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$session = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType 'application/json' -Body $profile
npx --yes @modelcontextprotocol/inspector --cli "$base/mcp" --transport http --header ("Authorization: Bearer "+$session.token) --method tools/list
```

Use a Node version supported by the installed Inspector. For its graphical interface, start `npx @modelcontextprotocol/inspector`, select Streamable HTTP, enter the remote URL and set the Authorization header to Bearer followed by the token. Clients must support remote Streamable HTTP and custom bearer authentication.

| Exact tool | Main arguments | Result |
| --- | --- | --- |
| search_restaurants | Optional city, cuisine, query, veg, diet, allergens, max_price, min_rating, max_eta, quantity and spice filters | Open restaurants and ranked dishes with source IDs, full catalog price and ETA |
| get_menu | restaurant_id, e.g. R001 | Profile-compatible dishes and open status |
| add_to_cart | dish_id, quantity, optional expected_version and action | Updated protected cart. Actions include add, set, remove, replace and clear. |
| view_cart | None | Lines, quantities, restaurant, total, ETA and version |
| preview_order | None | Cart, address, confirmation_id and expiry |
| place_order | confirmation_id, optional confirm_high_value | Receipt after an approved, current preview. Above ₹2,000 the first call returns SECOND_CONFIRMATION_REQUIRED. Ask again, then repeat with the same id and confirm_high_value=true. |
| track_order | order_id | Receipt and current simulated status |
| cancel_order | order_id | Cancellation up to and including ACCEPTED |

## Feature status

| Brief | Implemented behavior |
| --- | --- |
| M1–M2 | Signup/login, user-scoped profile and persistence, six cities, stable IDs, filters, distance-based ETA, closed-restaurant checks and all five order stages. |
| M3 | Eight typed tools with input/output schemas at /mcp. Verified with the official MCP Inspector and a separate Python SDK client. |
| M4 | Stateful ordering, ranked offers, clarifying questions, quantity edits, swaps, preview and affirmative checkout. Gemini proposes read-only search arguments for unfamiliar wording. |
| M5 | Server-side diet, allergen, full-cart budget, ownership, quote expiry and high-value checks. Restaurant descriptions are excluded from tool responses and model inputs. |
| M6 | All 40 official intents run through the actual chat HTTP endpoint, the same MCP tools and commerce operations. Per-task evidence is checked in. |
| G1–G3 | Streamed replies and tool activity, previous-order meal recall, and live status updates pushed to the chat via SSE. |
| Bonus | Browser speech input and output, common Hinglish ordering phrases, group links for adding dishes to the host’s bag, and meal suggestions by Indian Standard Time. |

## Verification

With the local server on port 8765 and the virtual environment active:

```sh
python -m pytest -q
python verify_mcp.py
python verify_meal_safety.py
python evaluate.py --output eval-results.json
python journey_test.py
python browser_test.py
npm ci --ignore-scripts
python product_test.py
```

Browser testing uses installed Chrome on Windows and Playwright Chromium elsewhere. Install Chromium using `python -m playwright install chromium` when needed. Pass `--url` to the MCP, evaluation and journey scripts for remote checks. Set `TEST_URL` for browser checks. With a configured model, add `--require-model` to the journey test. Headless testing exercises speech API callbacks with test doubles. Actual audio requires a supported browser, microphone access and available speech services.

`product_test.py` uses fresh browser contexts and a generated test account. It covers sign-up and sign-in, empty and filtered restaurant searches, request recovery, dietary declarations, a guest changing a reviewed bag, confirmation, pushed tracking and order history. It exercises keyboard selection and 320, 390, 768 and 1,365 px layouts, and runs axe checks for WCAG 2.0/2.1 A and AA rules on those screens. Screenshots are written under the ignored `artifacts/` directory.

**Production evaluation, 23 December 2026 (UI release `1214b3a`).** The live run completed all 40 sample tasks with 0 measured constraint violations. Each task starts with a fresh account. “Success” includes an appropriate clarification, refusal or independently checked unavailable result. It does not imply 40 purchases. Exact timing, average tool usage and the per-case outcomes are in [eval-live.json](eval-live.json).

The 40 cases contain 13 distinct request texts across different profiles. Separate regression journeys exercise new wording, a budget spelled out in rupees, a missing ingredient declaration, and a second client editing the same bag after a chat restriction. Reproduce those checks with `python verify_meal_safety.py --url https://twiggy-genie-ansh.vercel.app`.

| Metric | Production run |
| --- | --- |
| Task success | 40 / 40 |
| Measured constraint violations | 0 |
| Average tool calls per task, including checkout follow-ups | 3.27 |
| Average and p95 wall-clock time | 2.491 s mean, 3.831 s at the 95th percentile |
| Model inference cost for these 40 tasks | $0. The structured path handled the suite. Hosting cost is excluded. |

[Production report](eval-live.json) · [Architecture and data model](ARCHITECTURE.md) · [Build and verification record](IMPLEMENTATION.md) · [Walkthrough notes](WALKTHROUGH.md)

A separate live journey exercises Gemini generation. Hidden grader results are unavailable. The catalog describes declared ingredients and an is_open snapshot. ETA uses straight-line distance and a simulated travel speed. The single-restaurant cart has no added fees or taxes. Browser speech availability, remote model quota and free hosting limits affect the corresponding features.

The live audio test uploads a synthetic Windows-generated WAV through the UI, verifies the editable transcript and submits it to search the catalog. Run `python voice_test.py --url https://twiggy-genie-ansh.vercel.app`. Audio playback on a physical speaker requires a device check.

## AI usage log

| Work | AI contribution | Verification |
| --- | --- | --- |
| Initial plan | Codex drafted screens, contracts and test cases from the overview. | Compared with the complete organizer brief and replaced provisional tools with all eight exact names. |
| Implementation | Codex wrote the Python services, MCP handlers, browser UI, database adapter and tests. | Ran the app locally, executed ownership and concurrency checks, connected the official Inspector and exercised desktop/mobile checkout. |
| Fixes | Codex investigated bulk-order handling and model availability. | Replayed the failed official case, tested a high-value order through both approvals and made a real provider-backed search on the live URL. |
| Runtime AI | Gemini proposes validated search arguments for unfamiliar wording. | Commerce validates eligibility. The model receives the request and allowed public dish and cuisine labels. Every attempted provider call, including a retry, reserves a slot in the daily limit. |
| Additional regression testing | Codex found that “I can’t eat peanuts” could add peanut chikki and “under three hundred rupees” could request three portions. | Separate language tests and HTTP/MCP journeys check both failures and replay earlier checkout previews after a preference changes. |
| Product UI | Codex implemented catalog discovery, readable reviews, order progress and restaurant-specific order memory. | Replayed the ordering flow with a second browser session editing the shared bag and checked the layouts in Chrome. |

## Deployment

Production runs on Vercel with dedicated Neon PostgreSQL. Configure production secrets with the Vercel CLI, link the project, then run `vercel deploy --prod`. Run the anonymous health, browser, MCP and eval checks against the stable alias. Keep the project, database and hosting account active through 31 January. Public Git history records actual work dates. The competition portal requires the candidate to review the links and complete the personal attestation.

Photographs are served locally from Unsplash images 1565557623262-b51c2513a641, 1631452180519-c014fe946bc7, 1631515243349-e0cb75fb8d3a and 1603894584373-5ac82b2ae398. They illustrate meal ideas. Menu cards use the actual catalog descriptions and values. DM Sans and Lucide license files are in web/.
