# Architecture

Twiggy runs a single FastAPI application on Vercel. An immutable catalog is small enough to load per worker. Neon PostgreSQL holds all mutable production state. Local development uses SQLite with the same commerce operations.

```mermaid
flowchart LR
  Browser[Genie web app] -->|NDJSON chat and UI actions| Agent[Turn controller]
  Agent -->|Unfamiliar wording| Gemini[Gemini function selection]
  Agent -->|Authenticated JSON-RPC via ASGI HTTP| MCP[Official MCP server]
  Assistant[Remote assistant or Inspector] -->|Streamable HTTP and bearer| MCP
  MCP --> Commerce[Commerce service]
  REST[Commerce REST routes] --> Commerce
  Commerce --> Catalog[Indexed official JSON]
  Commerce --> DB[(User state and snapshots)]
  Agent --> DB
  Browser -->|SSE status stream| Status[Order simulator]
  Browser -->|Browse kitchens and menus| REST
  Status --> DB
```

## Follow an order

1. The browser starts a guest session through the evaluator token endpoint, or signs in. Sessions have random bearer tokens, seven-day expiry and stored token digests. Passwords use Argon2. Browser credentials live in tab-scoped session storage.
2. An HTTP chat turn loads the authenticated profile and previous offers. The controller extracts constraints and recognizes common English/Hinglish intents. If the intent remains unclear it can request a Gemini search function call. An atomic database counter limits attempts per UTC day. If neither path yields a meaningful search, Genie asks one question.
3. The agent sends JSON-RPC requests through the same MCP ASGI application that serves external clients. In-process HTTP avoids an outbound round trip on every internal call. The endpoint validates the bearer and binds the owner to the request context. No tool accepts an owner identifier.
4. Commerce filters the menu using both profile and turn restrictions. It excludes restaurants outside the current city, applies the open flag, validates every dish and computes whole-rupee totals. Small catalog scans keep the code auditable for 3,000 dishes. No restaurant description reaches the model.
5. Cart changes are transactional. Writes lock the user's row in PostgreSQL. SQLite uses BEGIN IMMEDIATE. Optional expected versions reject stale edits. A failed mutation rolls back. Replacing a dish removes and adds inside the same transaction.
6. A preview creates a random owner-bound ID that expires in five minutes. Its cart version covers the address, profile and cart edits. The browser associates each confirmation button with its specific review. Genie calls place_order after yes. Above ₹2,000 the server records a first approval on that quote, asks for another and creates the order only when a subsequent call carries the extra confirmation. Remote clients present both human approval prompts.
7. Commerce checks the owner, time, version, bill and high-value flag again. Order creation, immutable bill snapshot, group-link expiry and cart clearing commit together. A unique quote reference and cart version prevent duplicate orders on concurrent placement. A replay after success reports a stale confirmation. The client can read order history to reconcile.
8. The simulator calculates status from persisted order creation time, 20 seconds per stage. Cancellation before preparation is terminal. The order stream pushes changes to the chat. Refreshing recovers status from the database, including after a cold start.

## Clients and conversation state

The turn controller handles confirmation, cancellation and cart edits against the current user's state before interpreting a new dish search. “Make it two” can change the quantity of a selected dish. An empty bag leaves no dish to change, so the agent asks which one the user wants. For a cheaper replacement, it credits the original line when calculating the remaining budget and keeps that line until the user picks a replacement.

The two discovery views share the same query filters in `web/catalog.js`. Restaurant and menu HTTP routes validate the same parameters and use `commerce.search`. Choosing a dish sends a structured one-portion action to Genie and uses the same MCP cart and preview tools as a typed request. The receipt displays the returned total and delivery address. The browser checks quote age and cart version and refreshes on tab focus. The commerce service validates the quote again when placing the order.

The timeline in `web/orders.js` uses the order status received from the server. The Orders panel and chat update from the same SSE events. A named-kitchen recall looks up the signed-in user's uncancelled order history for their current city. A question about that history reads it. When a previous order had multiple items, Genie asks which dish to repeat.

## Data model

| Entity | Fields and relationships |
| --- | --- |
| Catalog | 120 original restaurant IDs with city, coordinates, cuisine, rating and open flag. Each has 25 original dish IDs with dietary category, declared allergens, price and preparation time. |
| users | Random primary key, optional unique email and password hash, validated profile, JSON cart, integer version, JSON conversational state and optional unique group key. |
| sessions | Primary-key token digest, user foreign key and expiry. Logout removes the active token. |
| meal_rules | One row per owner with current meal exclusions, dietary category, rupee and minute limits, and any ingredient the catalog cannot verify. |
| quotes | Random confirmation ID, owner foreign key, reviewed cart version, total, expiry and first high-value approval flag. |
| orders | Order ID, owner, unique quote foreign key, creation time, immutable JSON snapshot and optional cancellation time. Indexed by owner and time. |
| auth_attempts | Hashed operation, identity and five-minute window with an atomic attempt count. |
| daily_model_calls | UTC date primary key and atomic request count. Shared by all production workers. |

A group link grants permission to view menu options and add items subject to the host's profile and budget. It exposes no bearer credential and gives no checkout permissions. Issuing another link rotates the old key.

Ordering language separates rupee amounts and delivery times before counting portions. “Under three hundred rupees” means one portion by default with a ₹299 whole-cart ceiling. Chat writes the meal rules under the same owner lock used by commerce and expires outstanding quotes when a rule changes. Search, cart additions, review and placement consult the stored rules whichever client calls them. Removing conflicts remains possible. Clearing the bag or placing the order ends the meal. A first-person declaration such as “I’m allergic to peanuts” also updates the saved profile and appears in the chat response.

The authenticated voice endpoint accepts a short audio file only after the user chooses Transcribe. It bounds the stream to 2 MiB, checks the media type, reserves a model call and returns editable plain text. The user must submit that text to start a chat turn. Uploaded audio is never written to the application database.

## Product decisions and limits

- Use the catalog's is_open flag as the simulator's availability snapshot. Displayed delivery times are prep_minutes plus the ceiling of great-circle distance divided by 24 km/h, converted to minutes. Supply both delivery coordinates for a precise destination. Otherwise the city center is the documented default.
- Use diet categories explicitly. Vegetarian excludes eggs and meat. Jain adds the jain_friendly requirement. Eggetarian permits vegetarian and egg dishes. Declared allergens exclude any matching item regardless of diet. Empty official lists mean no listed allergens and provide no cross-contact guarantee.
- Store whole rupees because the source contains integer rupee amounts. Under ₹300 is strictly below 300. A stated budget covers every quantity and line in the bag. A separate high-value approval never overrides a user's lower budget.
- Browser templates assemble prices, receipts and order IDs from structured tool outputs. The text renderer uses textContent for user and menu strings. The only fixed markup snippets are application-owned.
- Prefer a small JSON cart in the user row for atomic single-restaurant writes. A larger service would use cart-line tables and inventory reservations. Catalog updates currently require a redeploy. Venue travel times, billing fees, stock and courier assignment are simulated or absent from the dataset.
- The public evaluation route deliberately creates fresh test profiles. Before using this for real commerce, add stronger abuse controls, payment authorization, retention policies and restaurant-backed availability.

## Constraint handling and recovery

Genie normalizes negative spice preferences before the ingredient parser runs. “No spicy food” selects levels 1–3. “No peanuts” becomes an exclusion stored against the user’s current meal. Explicit personal allergies also update the profile. The meal editor sends a new request through the same parser. It cannot remove saved allergies. Clearing the bag clears meal restrictions but keeps the profile.

For up to three alternative dish searches, the controller passes the same limits to each MCP call and interleaves eligible results. The user selects a dish. A qualified approval such as “yes, but make it two” triggers a cart edit and new quote. The earlier quote cannot authorize the revised amount.

The browser shows a delayed response notice after five seconds. Ordinary API requests time out at 30 seconds and chat at 55 seconds. On interrupted approval the client refreshes state and directs the user to Orders. It never automatically resends an approval. The recovery test interrupts an actual browser request and verifies that only one attempt was made.

## Database timing and rollout

The profile endpoint reads the profile, bag, active quote and order history using one database transaction after authentication. PostgreSQL transactions over 500 ms log acquisition, SQL execution and total time without logging parameters. The default uses direct connections. Set `TWIGGY_POOL=1` to try a pool of up to four connections per worker with idle recycling. Size the total across workers against the database connection limit. Check both cold and warm requests before enabling pooling in production. A local PGlite run exercises the SQL path but does not measure Neon latency.

## Search intent and meal rules

The controller separates what to find from the constraints on it. A budget cannot resolve an unfamiliar dish description. The read-only interpreter in `semantic.py` accepts catalog search terms, with a small fallback for familiar preparations when the provider is unavailable. Inferred matches require a user selection. The model cannot authorize a purchase or change quantities. For unsupported nutritional or texture claims Genie asks a question.

External MCP searches and additions tighten meal-level safety limits before returning results. Changes invalidate existing quotes. Cart and order code reads those rules again from storage. Genie has already declared the user's full budget before it computes the amount left for a new line. An internal ASGI scope flag keeps this temporary search amount from replacing the full budget. The flag is not a tool parameter or request header. Both paths enforce the same stored constraints.

External catalog calls price each requested quantity with the current bag. An optional `replace_id` excludes exactly one existing line for a hypothetical swap. This read leaves the cart unchanged. The server rechecks the actual write against the current cart, independent of the earlier search.


## Discovery and conversational edits

The supplied catalog has 430 dishes with spice level zero. Search, menu discovery and the MCP schema accept levels 0 through 5. Explicit spice filters narrow that range. A test compares every open menu against its source IDs for a profile without dietary restrictions.

A selection must resolve to a displayed option. Questions and conditional instructions stay read-only. A conversational change of dish proposes options and binds a replacement to the current cart version. With multiple lines Genie asks which line to change. Selection after a concurrent edit requires another review. The commerce transaction checks the expected version again before changing the bag. Gemini cannot authorize checkout.

Each fresh demo browser session receives a separate evaluation identity. Login and signup reserve attempts before password hashing. Within each five-minute window, each operation allows 10 attempts per normalized email and 60 per connecting host. Both SQLite and PostgreSQL enforce atomic increments. Shared proxy addresses may group clients together. The evaluation endpoint stays separate from password login.
