# Twiggy Genie

Order a simulated meal from Genie's web chat or any assistant that supports remote MCP with bearer authentication. Both use the same eight tools. The catalog contains the organizer's 120 restaurants and 3,000 dishes across six Indian cities.

[Live app](https://twiggy-genie-ansh-ai.vercel.app) · [API docs](https://twiggy-genie-ansh-ai.vercel.app/docs) · [Architecture](ARCHITECTURE.md) · [Production results](eval-live.json) · [CI runs](https://github.com/Anshuu-Sharma/twiggy-genie-ansh/actions/workflows/verify.yml)

**Remote MCP endpoint** `https://twiggy-genie-ansh-ai.vercel.app/mcp` uses Streamable HTTP. Create a separate test identity with the [token instructions below](#test-token). The app, REST endpoints and MCP tools share one Neon PostgreSQL database.

The public deployment runs without a Gemini key. Chat uses the local language parser and catalog. Browser dictation and spoken replies depend on browser support. Uploaded recordings and Gemini-based search interpretation require a separately configured local server. All orders are simulated.

## Try an order

1. Open the running app in a private window. A fresh guest gets an isolated bag. Choose **Bengaluru** in the delivery preferences.
2. Ask **“Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian.”** Expand the tool trace and inspect the dish, declared allergens, ETA and bill.
3. Try **“make it two.”** Genie reprices the whole bag. Review a valid bill and say **“yes.”** Orders over ₹2,000 require a second approval. Watch the status change in chat or open **Orders**.
4. To try group ordering, share a bag link and add a dish from another browser. The host sees the revised bag and reviews the new total before placing the order.

For isolated demo sessions open [Bengaluru vegetarian](https://twiggy-genie-ansh-ai.vercel.app/?demo=veg) or [Mumbai eggetarian](https://twiggy-genie-ansh-ai.vercel.app/?demo=egg) in a fresh private window. Each new session receives a separate user and empty bag. A demo link preserves an existing session. To try another profile use a new browser context or sign out first.

**Explore menus** lets you filter by cuisine, vegetarian dishes, price, rating and ETA. “No peanuts for this meal” applies across chat, MCP and shared edits. “I’m allergic to peanuts” also updates the saved profile.

**Account** also lets you copy the current user's MCP URL and token to use the same bag in another client.

## Run locally

Use **Python 3.12**. SQLite and the committed catalog are sufficient for the core ordering flow. From a fresh clone, run the commands for your shell.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8765
```

**macOS or Linux**

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
cp .env.example .env
.venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8765
```

Open the [local app](http://127.0.0.1:8765). A new server creates its own tables and indexes the catalog. FastAPI serves the bundled web assets.

| Setting | Behavior |
| --- | --- |
| `TWIGGY_DB` | Local SQLite path, default `twiggy.sqlite`. |
| `DATABASE_URL` | A configured PostgreSQL connection selects that database. Production uses Neon in Singapore. |
| `PUBLIC_HOST` | Additional hostname accepted by MCP. Vercel deployment hostnames are discovered automatically. |
| `STAGE_SECONDS` | Seconds between order stages, default 20. |
| `GENIE_MODEL`, `GEMINI_API_KEY` | Optional server-side interpretation and audio transcription. Both production and the template default to `off`. Local provider tests used `gemini-3.1-flash-lite`. A configured database allows 50 provider attempts per UTC day. |

[Environment template](.env.example) · [Dataset field definitions](data/twiggy_genie_v1/README.md) · [Organizer's dataset ZIP](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip)

## Connect a real MCP client

<a id="test-token"></a>

**Local endpoint** `http://127.0.0.1:8765/mcp` · **Transport** Streamable HTTP · **Authentication** `Authorization: Bearer <token>`

`POST /api/eval/token` accepts a JSON profile directly and returns `{"token":"..."}` for a **new user on every call**. Supported diet values are `veg`, `jain`, `eggetarian` and `nonveg`. This PowerShell example obtains a token and lists the tools using MCP Inspector 2.20.0. Use a supported Node.js release such as 24.22.1.

```powershell
$base = 'https://twiggy-genie-ansh-ai.vercel.app'
$profile = '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$session = Invoke-RestMethod -Method Post -Uri "$base/api/eval/token" -ContentType 'application/json' -Body $profile
npx --yes @modelcontextprotocol/inspector@2.20.0 --cli "$base/mcp" --transport http --header ("Authorization: Bearer " + $session.token) --method tools/list
```

For a graphical client, set the same endpoint, transport and header in MCP Inspector. To exercise all eight tools from Python, run `python verify_mcp.py --url http://127.0.0.1:8765`.

| Tool | Contract |
| --- | --- |
| `search_restaurants` | Filter by city, cuisine, text, diet, allergens, price, quantity, rating, spice or ETA. Returns restaurants and dishes with original IDs. |
| `get_menu` | Takes `restaurant_id`, such as `R001`. Returns open status and eligible dishes. |
| `add_to_cart` | Takes `dish_id` and quantity. Supports add, set, remove, replace and clear. Clients can send `expected_version` to detect concurrent edits. |
| `view_cart` | Returns the current user's lines, quantities, total, ETA and version. |
| `preview_order` | Returns the bill, address and a five-minute `confirmation_id`. Present the bill and ask for approval. |
| `place_order` | Requires that user's current `confirmation_id`. Above ₹2,000 the first call requests a second approval. Ask again, then pass the same ID with `confirm_high_value=true`. |
| `track_order` | Takes an owned `order_id` and returns its status and order snapshot. |
| `cancel_order` | Cancels an owned order while it is `PLACED` or `ACCEPTED`. |

Search exclusions in external MCP clients persist for this account across calls. Diet, allergens, full-bag price and ETA can tighten during a meal. Get explicit permission before resetting them with `add_to_cart(action="clear", dish_id="")`, which also empties the bag. Placement ends the meal. Profile restrictions always remain. Rating, cuisine, query and spice are discovery filters. Search and menu results account for the current bag. For a swap, pass the old dish ID as `replace_id` to search or menu, then use `action="replace"` with that same ID on the cart tool.

## Feature status

| Organizer requirement | Delivered | Source |
| --- | --- | --- |
| M1 · Auth and profile | Signup, login, per-user tokens, address, coordinates, diet, exclusions and default budget. | [Profiles and storage](store.py) |
| M2 · Commerce | Search and menu filters, prep time plus distance-based travel, cart edits and closed-restaurant checks. The simulator advances PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED. | [Commerce](commerce.py) · [HTTP routes](server.py) |
| M3 · MCP | Eight tools with typed inputs and outputs, user-bound access, expiring confirmation IDs and validation on placement. | [MCP server](protocol.py) · [SDK verification](verify_mcp.py) |
| M4 · Agent | Multi-turn quantity changes and substitutions, one question on ambiguous requests, a bill before placing and affirmative confirmation. | [Turn controller](genie.py) · [Ordering language](ordering_language.py) |
| M5 · Guardrails | Diet, declared allergens and full-bag budget are checked in commerce. An unverifiable ingredient pauses ordering. Restaurant descriptions are excluded from MCP and model input. | [Commerce](commerce.py) · [Cross-client checks](verify_meal_safety.py) |
| M6 · Evaluation | All 40 supplied intents run through the chat endpoint and its MCP calls with fresh profiles. | [Runner](evaluate.py) · [Per-case results](eval-live.json) |
| G1–G3 | Streaming replies with tool calls, preference recall from past orders at a named kitchen and live order updates in chat over SSE. | [Web client](web/) · [Journeys](journey_test.py) |
| Bonus | Speech input and output, Hinglish ordering, shared bags and meal suggestions by time of day in India. | [Voice](voice.py) · [Browser journeys](product_test.py) |

For voice, dictate into the composer. On a Gemini-enabled server you can also choose **Account → Transcribe a voice recording**. A submitted recording goes to Gemini for transcription. Review the editable text and press **Send**. Spoken replies use the browser's speech service.

## Evaluation and tests

**Group quantities and simultaneous chat turns.** Regression tests cover counted groups, individual allocations and per-person portions through dish selection and cart preview. Genie adds allocations for individual recipients and multiplies a per-person serving by the party size. Counts use catalog vocabulary and numeric units such as pairs and dozens. When groups have different serving counts, Genie calculates each group separately and adds the subtotals. An unknown party size prompts for a total. A quantity range prompts for an explicit total. A reply such as “four portions in total” resumes the dish request. Separate counted dishes prompt for the first dish and its quantity. Each account serializes chat turns across workers before loading conversation state. A two-process PostgreSQL test sends concurrent increments to the same cart and checks both previews. Set `TWIGGY_TEST_POSTGRES` to an isolated PostgreSQL database to include it in pytest. The PostgreSQL dataset run passed 40/40 with zero measured violations, 3.25 calls per task, 0.508 s mean latency, 0.816 s p95 and $0 inference cost. [PostgreSQL evaluation](eval-postgres-local.json)

**Updated local build, 27 December 2026.** The local SQLite run passed 40/40 organizer cases with zero measured violations, an average of 3.25 tool calls, 0.470 s mean latency and 0.767 s p95. All used deterministic handling, with zero model attempts and $0 in inference charges. The [local report](eval-local.json) includes each outcome. These timings describe one local run.

The separate [extended suite](verify_extended.py) passed 110/110 journeys. It covers 20 exclusion phrases, 15 city and diet combinations, 15 budget boundaries, 15 quantity edits, 10 checks of five restaurants with injected descriptions, 10 approval flows, 10 Hinglish requests, five mild requests, five alternative searches and five cross-client checks. These are parameterized checks, not 110 distinct prompts. See the [per-case results](extended-local.json). Neither suite predicts the hidden score.

All 223 Python tests passed on 26 December with the PostgreSQL integration test enabled. The [offline description checks](semantic-local.json) passed 15/15. The independent MCP, safety, group, browser, accessibility and interrupted checkout journeys also passed locally. The PostgreSQL adapter was exercised against PGlite over a local socket with pooling enabled. An earlier local run used Gemini 3.1 Flash-Lite for [15/15 standard descriptions and 5/5 additional descriptions](semantic-gemini.json). The report summary covers the standard run. The separate extra_results cover five more dish families without local keyword or preparation matches. Both runs required matching offers, an empty bag and no orders. A synthetic WAV passed live transcription through the browser to catalog results. Production latency and availability still require a deployment check.

**Direct MCP assessment, 26 December 2026.** The independent [15 ordering tasks](verify_mcp_orders.py) passed 14/15 on first exposure and 15/15 after correction. The runner uses fresh evaluation profiles and the official SDK over Streamable HTTP. One task could not buy two eligible desserts because the dataset includes spice level zero. The default filter now includes the entire observed range. The suite exercises cross-account isolation, allergy changes, substitutions, injection, approval boundaries and cancellation. The separate [15 chat journeys](verify_challenges.py) went from 12/15 to 15/15. Both are local simulations. Neither contains organizer hidden tests.

**Provider checks, 26 December.** An earlier local run used 20 live calls. All eight indirect hard prompts, ten semantic prompts (five provider-only and one per standard family), one ordering journey and one browser voice check passed. The other ten standard prompts were not repeated live in this run. The daily counter reached its configured cap.

**Challenge runs, 25 December 2026.** Each scenario has equal weight within its suite. The independent sets were written before their first runs and became regression cases after review.

| Suite | First attempt | After fixes |
| --- | ---: | ---: |
| [Chat and MCP](verify_hard.py) | 72/82 | 82/82 |
| [Indirect descriptions with Gemini](verify_hard.py) | 4/8 | 8/8 |
| [Independent set 1](verify_followups.py) | 20/25 | 25/25 |
| [Independent set 2](verify_followups.py) | 15/20 | 20/20 |

The initial misses included allergy restrictions lost between chat and MCP, unsupported quantity edits and overly broad cuisine searches. The independent sets also checked conditional approvals, multi-item ambiguity, stale approvals and high-value checkout. Rerun the offline cases with `python verify_hard.py` and `python verify_followups.py`. Each creates a temporary database. For the eight live cases, start a Gemini-enabled test server on localhost port 8774 and run `python verify_hard.py --live`. That run consumes provider quota.

**Browser walkthrough, 25 December 2026.** The [24 browser journeys](walkthrough_test.py) use fresh local guest accounts with Gemini off. The first set passed 6/16 on first exposure. After revisions, the second set passed 7/8 on first exposure. All 24 passed on replay. The walkthrough covers desktop and mobile conversations, late allergy declarations, conditional consent, revised quantities, pricing questions, checkout and order history after reload. Run it on localhost port 8765. It saves a transcript and two screenshots in the ignored artifacts directory. All transactions are simulated. A catalog entry cannot establish the absence of cross-contact.

**Conversation audit, 25 December 2026.** The [46 follow-up conversations](verify_conversations.py) test changed goals, offer comparisons, questions about the current bag, unknown restrictions and approval. Three successive local builds passed 6/22, 10/12 and 5/12 conversations on first exposure. One scoring error expected dosa after an idli request. The corrected evaluator checks the family requested. After fixes, the final local build passed 138/138 checks in these same conversations with Gemini off.

[Conversation reasoning](reasoning.py) ranks real offers and calculates totals from the current bag. Informational questions and estimates have no cart write authority. A new turn retires an abandoned confirmation ID, and a revised bill needs fresh approval. Rule-based parsing still has limits with unfamiliar phrasing. The benchmark measures regression coverage only.

**Follow-up tests, 26 December.** The first live review completed 4 of 8 conversations correctly. The four failures reproduced locally and passed after changes to the language parser. An independent set of 15 longer conversations then passed 9 on first exposure, with two interrupted conversations counted among the six failures. The revised implementation passed all 15 on local replay. These are regression results. First attempts include network and service errors.

**Live checks on bd52b72.** A separate reviewer froze eight new conversations before this release. All eight passed all 24 checks on first exposure. The previous 15 conversations passed 12/15 on the first production replay. Two timeouts and one interrupted response passed on individual retries. The direct MCP suite passed 14/15 on its first live run. A read failed after one simulated placement, and the scenario passed with a fresh account. Keep retries separate from first-attempt scores. Check order history before retrying a real checkout. Concurrent response reliability remains a risk. The deployment used the optional PostgreSQL connection pool (`TWIGGY_POOL=1`).

**Production evaluation after the concurrency fix, 26 December 2026.** The Streamable HTTP server now runs blocking commerce tools in worker threads. Database-backed authentication and chat state operations also run off the event loop. Three overlapping live suites completed with 40/40 dataset cases, 15/15 frozen conversations and 15/15 direct MCP simulations on first attempts. Each of the 40 published cases ran as a fresh account against the public Vercel URL. The samples contain 13 distinct request texts across different profiles. A pass can be a completed order, the expected clarification or refusal, a high-value prompt, or an unavailable result checked against the catalog. The organizer's 15 hidden tasks are a separate evaluation.

| Metric | Live result |
| --- | --- |
| Tasks passed | 40 / 40 |
| Measured constraint violations | 0 |
| Average tool calls per task, including follow-ups | 3.25 |
| Mean / p95 end-to-end latency per task | 2.154 s / 3.458 s |
| Model inference cost for this run | $0. All 40 used the deterministic path. Hosting is excluded. |

The runner checks offers against the source catalog, requires selection to reach a preview, and compares the saved order's items and total with the approved bill. It writes a timestamped JSON report and exits with a failing status if a case fails. [Measured report](eval-live.json) · [Evaluation code](evaluate.py)

With the local server on port 8765, run these commands using the virtual environment's Python. The product browser suite uses Node.js and axe. On Windows it uses installed Chrome when available. Elsewhere install Playwright Chromium with `python -m playwright install chromium`.

```sh
python -m pytest -q
python verify_mcp.py
python verify_mcp_orders.py
python verify_challenges.py
python verify_meal_safety.py
python journey_test.py
python verify_extended.py
python verify_semantic.py --offline
python evaluate.py --output eval-results.json
npm ci --ignore-scripts
python browser_test.py
python product_test.py
python walkthrough_test.py
python verify_conversations.py
python recovery_test.py
```

Pass `--url` to the MCP, safety, journey and eval scripts to target the live deployment. For browser tests set `TEST_URL`. To exercise real provider calls, use `python journey_test.py --url <base-url> --require-model` and `python voice_test.py --url <base-url>`. The audio test uploads the included spoken fixture and checks the editable transcript. Browser tests cover fresh sessions, mobile layouts, keyboard interaction, accessibility rules, group edits, confirmation and tracking. [Verification workflow](.github/workflows/verify.yml)

### Interpreting the scores

The Pune request for ten paneer biryanis has a ₹400 cap. The agent checks local availability, leaves the cart unchanged and asks whether to reduce the quantity. That response alone cannot prove two-step consent. The evaluator also creates a separate Bengaluru account with a ₹3,000 budget and checks that a ₹2,744 bill needs two approvals. Its timing, calls and usage are recorded under `separate_high_value_control` and excluded from the sample averages. Either failure fails the combined check.

With Gemini off, `verify_semantic.py --offline` tests a small set of known preparation descriptions. The same 15 descriptions are also used for the optional provider benchmark. They are regression examples, not an independent measure of generalization.

### Optional provider evaluation

Run `python verify_semantic.py --url <configured-test-server>` to test 15 indirect descriptions across five dish families. Add `--extra` to include five more descriptions. This consumes shared provider quota and can make up to 30 attempts with retries (40 with extras). It checks the selected family, records latency, attempts, validated interpretations and reported tokens, and verifies that no order was placed. It stops early if interpretation is unavailable. Missing token reports do not imply free calls. Check the provider bill for actual costs. Never publish a fixture run as model accuracy.

## AI usage log

| Where AI helped | What was verified |
| --- | --- |
| Codex interpreted the brief, drafted the architecture and implemented the services, web UI and tests. | Compared the interface with the organizer's eight names, exercised the official Inspector and tested the same bag through independent clients. |
| Codex investigated an initial 39/40 result. The ten-biryani request had no local match and omitted the high-value follow-up. | Replayed the sample. A separate ₹2,744 checkout verifies that two approvals precede a real simulated order. |
| Codex investigated new wording and provider failures. “I can’t eat peanuts” and “under three hundred rupees” exposed missed exclusions and incorrect quantities. A semantic search matched a restaurant name instead of the requested food. | Replayed the new phrases across browser and MCP, checked a catalog-grounded Gemini response and tested a recalculated cart after a shared edit. |
| Codex reproduced a missed peanut exclusion, negative spice requests, combined edits and failed alternative searches. It added parser fixes, a meal editor, checkout recovery, timing logs and extended tests. | Verified that “I do not want peanuts. Order lemon rice” produced no unsafe offers and blocked a direct addition of D0015. “Yes, but make it two” generated a fresh preview without an order. |
| Codex investigated the crepe request and external MCP restrictions. | Tested indirect requests with price limits, stale previews, cleared meals and restrictions across separate MCP requests. |
| Codex and a separate judge found missing spice-zero dishes, lost replacement intent and missed polite selections. | Checked every open menu against its original IDs and replayed the three failures and 15 direct MCP journeys. |
| A live judge exposed four conversation failures. Codex separated refusals from exclusions and improved Hindi ingredient boundaries, quantity estimates and cart questions. | Reproduced all four before editing. Tested budget enforcement after a Hindi increment, empty approval state after declining, hypothetical prices without writes and recall after a blocked swap. |
| When configured, Gemini proposes search arguments for unfamiliar requests or transcribes submitted audio. | The server validates arguments against the catalog. Commerce owns prices, diet rules and checkout. Each provider attempt reserves a slot in a shared daily counter. |

## Walkthrough and deployment

For the walkthrough, trace a request from `genie.py` through `protocol.py` to `commerce.py`. Demonstrate **“make it two”** on an empty bag and again after a selection. Review a bill, change the bag in a second session and show why the old confirmation ID becomes stale after that edit. Finish with the ten-biryani evaluation case and one fix from the AI usage log. [Order flow, schema and trade-offs](ARCHITECTURE.md)

The live app uses Vercel and Neon PostgreSQL. To deploy your own copy, set the environment in the hosting project, link the checkout with the Vercel CLI, run `vercel deploy --prod`, and verify both demo links on your URL. Set the GitHub Actions variable `TWIGGY_BASE_URL` to the new HTTPS origin after deployment. The scheduled workflow then checks its health daily through 31 January 2027. Keep the hosting project and database active throughout judging.

The four illustrative food photos are from Unsplash (image IDs `1565557623262-b51c2513a641`, `1631452180519-c014fe946bc7`, `1631515243349-e0cb75fb8d3a`, `1603894584373-5ac82b2ae398`). The bundled font and icons have accompanying licenses. [DM Sans license](web/font-license.txt) · [Lucide license](web/lucide-license.txt)
