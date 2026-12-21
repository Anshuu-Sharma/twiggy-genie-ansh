# Twiggy Genie · Implementation plan

**India AI Open · Round 2 · AI Engineer · Build**  
**Stage** · Design and delivery plan for Ansh. Implementation has not started.  
**Submission window** · The supplied dashboard shows Sunday, 27 December 2026 at 11:59 PM IST. Target a verified release on 26 December and keep the live app available through 31 January 2027.

> **Product promise**  
> Tell Genie what you want to eat, what you must avoid, how much you can spend and when you need it. See the dishes that qualify, the checks behind them and the exact bill. Only an explicit review and confirmation can create a simulated order.

## Contents

1. [Scope and decisions](#1-scope-and-decisions)
2. [A complete ordering session](#2-a-complete-ordering-session)
3. [Screen designs](#3-screen-designs)
4. [Visual system and interaction details](#4-visual-system-and-interaction-details)
5. [Architecture and code ownership](#5-architecture-and-code-ownership)
6. [Dataset and database](#6-dataset-and-database)
7. [Commerce and MCP contracts](#7-commerce-and-mcp-contracts)
8. [Agent decisions and streaming](#8-agent-decisions-and-streaming)
9. [Order integrity and user isolation](#9-order-integrity-and-user-isolation)
10. [Tests and evidence](#10-tests-and-evidence)
11. [Build sequence](#11-build-sequence)
12. [Release, submission and walkthrough](#12-release-submission-and-walkthrough)

## 1. Scope and decisions

| Confirmed by the supplied dashboard | What to demonstrate |
| --- | --- |
| Twiggy Commerce API seeded from the supplied six-city dataset | A user can browse restaurants and menus, edit a cart, place a simulated order and follow its status. |
| Remote MCP server with Streamable HTTP and per-user authentication | An independent MCP client can discover tools and operate on its own account through the deployed endpoint. |
| Genie web agent using the same MCP tools | The browser streams the conversation, shows actual tool activity and keeps the cart in sync with server state. |
| Step-wise marking on the live link | Each requirement gets a reproducible check on the deployed version. |
| Solo work, AI tools allowed, 50% project and 50% walkthrough | Keep a short decision log, tests and an honest AI usage log. Be ready to explain each module in the 20-minute interview. |

**Details still missing from the pasted page.** The portal refers to “Read full brief”, “How we score” and “Dataset”. Their contents, exact tool names, required routes, schemas and scoring weights per feature are absent. All paths, tools, identifiers, dishes, prices and visual choices below are proposals or examples. The official contract takes precedence.

### First implementation checkpoint

- [ ] Record each official requirement, exact route or tool name, input fields, output fields, errors and points in the test matrix in section 10.
- [ ] Inspect the official dataset for source IDs, cities, prices and units, dietary fields, availability, delivery rules and permission to redistribute it. Record every mapping and unresolved field.
- [ ] Reconcile the proposed contracts in section 7 with the brief before building handlers. Keep the official spelling, casing, types and required paths intact.
- [ ] Use labeled synthetic fixtures for early tests. Switch the release seed to the official data and verify all six cities before marking that criterion complete.

**Proposed scope boundary.** Build the ordering experience, independent MCP access and a reproducible simulator first. Real payments, real restaurant dispatch, a courier app, social features and an admin dashboard are outside this plan unless the full brief requires them. The app should need no access to a user's email or cloud files.

## 2. A complete ordering session

The following example is an acceptance test with invented fixture data. It is also the first demo to rehearse.

> “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian.”

| Step | What Ansh sees | What the system does |
| --- | --- | --- |
| 1. Start | A demo account, selected city and delivery area. If the address is missing, Genie asks for it. | Load the authenticated profile and existing cart. Resolve the service area before estimating delivery. |
| 2. Understand | Editable chips for **Vegetarian**, **Spicy**, **Avoid peanuts**, **Under ₹300** and **Within 30 min**. | Convert the message into typed constraints. Save the original request for this conversation and preserve hard exclusions on follow-ups. |
| 3. Search | A compact activity row expands to show which restaurants and menus were checked. | Use MCP to filter open, serviceable restaurants and available items. Check every selected component and calculate the full payable amount. |
| 4. Recommend | “The spicy paneer bowl comes to ₹280 and is estimated at 22–28 min.” The card shows the restaurant, dietary evidence, fees and an Add button. | Render only server-returned dishes and amounts. Show the source's peanut declaration and any limits of that information. |
| 5. Decide | Ansh selects **Add**. The cart updates to one bowl. | Validate the item and options again. Return a new cart version and bill. Keep the user in control of item selection when multiple dishes qualify. |
| 6. Review | The review sheet shows ₹239 for food, ₹29 delivery and ₹12 tax, making ₹280. It also shows the address, ETA and dietary checks. | Create a short-lived quote tied to this account and this exact cart. The initial word “order” is insufficient to approve it. |
| 7. Confirm | Ansh presses **Confirm & place order · ₹280** once. | Recheck the quote and create exactly one simulated order. Clear only the purchased cart after the transaction succeeds. |
| 8. Track | A receipt and timeline appear. Asking “Where's my order?” returns the same order and latest status. | Read persisted status through MCP. Reloading the page or asking from a second authorized client shows the same state. |

**When nothing qualifies**, keep the cart unchanged. Name the blocking constraint only when the search results support it. For instance, “The quickest matching meal takes 35 minutes. Would you like to see it?” Apply a new time limit only after the user agrees. Never suggest relaxing a declared allergy.

## 3. Screen designs

### 3.1 Entry and account selection

Open the live URL in an incognito window. Show the Twiggy Genie wordmark, a one-sentence description, a **Try demo** button and a secondary **Sign in** action. Keep the demo path on the first screen. Use an isolated, expiring account for each guest so simultaneous evaluators cannot see one another's carts. Provide two separate seeded test accounts for repeatable cross-client checks.

After sign-in, show a short location picker if no address is selected. Populate the city and area lists from the imported data. Display the active address in the header. Do not require GPS permission. Clearly label the experience **Simulated orders**.

### 3.2 Desktop · first visit

At 1440 × 900, use a 72 px header, a flexible conversation area and a 360 px cart rail. Center the welcome content within the conversation area, with a maximum reading width of 800 px. Keep the composer visible at the bottom.

```text
┌───────────────────────────────────────────────────────────────────────────────┐
│ Twiggy Genie       Deliver to · Home, Bengaluru ▾       Orders     Ansh ▾     │
├───────────────────────────────────────────────────────┬───────────────────────┤
│ + New chat                                            │ Your cart          0  │
│                                                       │                       │
│                   [Genie illustration]                │                       │
│                                                       │    [Empty bag]        │
│              What are you craving, Ansh?              │                       │
│       Tell me your budget, tastes or dietary needs.   │   Your bag is empty   │
│                                                       │  Add a dish to see    │
│   ┌──────────────┐ ┌──────────────┐ ┌──────────────┐  │  your total here.     │
│   │ Spicy veg    │ │ Lunch in     │ │ Dinner for   │  │                       │
│   │ under ₹300 ↗ │ │ 30 minutes ↗ │ │ two        ↗ │  │                       │
│   └──────────────┘ └──────────────┘ └──────────────┘  │                       │
│                                                       │                       │
│   ┌────────────────────────────────────────────────┐  │                       │
│   │ What would you like to eat?                    │  │                       │
│   │ [Preferences]                              [↑] │  │                       │
│   └────────────────────────────────────────────────┘  │   Simulated orders    │
└───────────────────────────────────────────────────────┴───────────────────────┘
```

- **Header** opens the address picker, order history and account menu. The account menu contains dietary preferences, MCP connection settings and sign out.
- **Suggestion cards** have small food illustrations. Selecting a card fills the composer with an editable example. Pressing Send starts the search.
- **Preferences** opens a sheet with diet, declared exclusions, spice, maximum amount and time. Show active constraints as labeled chips. A removal that weakens an allergy exclusion requires an explicit decision.
- **New chat** resets the thread and its short-term context. Preserve the cart and the user's saved preferences. Show any hard restrictions that still apply to items already in the cart.

### 3.3 Desktop · recommendations and cart

```text
┌───────────────────────────────────────────────────────┬───────────────────────┐
│                    Spicy veg under ₹300, no peanuts   │ Your cart          1  │
│                             Delivered within 30 min   │ Bowl Kitchen          │
│                                                       │                       │
│ [Veg] [Spicy] [Avoid peanuts] [< ₹300] [≤ 30 min]     │ Spicy paneer bowl     │
│ ▸ Checked restaurants, menus and prices               │ ₹239      [−] 1 [+]   │
│                                                       │                       │
│ I found a match for ₹280 including delivery and tax.  │ Subtotal        ₹239  │
│ ┌───────────────────────────────────────────────────┐ │ Delivery         ₹29  │
│ │ [Dish]  Spicy paneer bowl          ₹239           │ │ Tax              ₹12  │
│ │         Bowl Kitchen · 22–28 min                  │ │ ────────────────────  │
│ │         Vegetarian · Spicy        [View details]  │ │ Total           ₹280  │
│ │         Peanut information ▾       [−] 1 [+]      │ │ ETA        22–28 min  │
│ └───────────────────────────────────────────────────┘ │                       │
│                                                       │ Home · Bengaluru   ▾  │
│ ┌───────────────────────────────────────────────────┐ │                       │
│ │ Ask a follow-up…                              [↑] │ │ [Review order · ₹280] │
│ └───────────────────────────────────────────────────┘ │                       │
└───────────────────────────────────────────────────────┴───────────────────────┘
```

Show up to three ranked matches initially. **View details** reveals size, required options, add-ons, ingredients if supplied, dietary declarations and the price impact. Changes recalculate the bill and ETA. If an option makes the meal ineligible, explain why and disable adding it.

The cart rail shows a single restaurant, quantities, remove actions, a fee breakdown, delivery address and a sticky review button. Replacing a restaurant requires a separate choice to keep or replace the current cart. Never silently discard existing items. Quantity controls in the chat and cart use the same server snapshot.

### 3.4 Mobile · conversation and checkout

```text
┌─────────────────────────────┐   ┌─────────────────────────────┐
│ Genie   Home ▾     Orders   │   │ ‹ Back        Review order  │
│                             │   │                             │
│ Spicy veg, under ₹300…      │   │ Deliver to Home      Change │
│ ▸ 3 checks complete         │   │ Estimated in 22–28 min      │
│                             │   │                             │
│ ┌─────────────────────────┐ │   │ 1 × Spicy paneer bowl  ₹239 │
│ │ Spicy paneer bowl       │ │   │ Vegetarian · Spicy          │
│ │ ₹280 total · 22–28 min  │ │   │ Peanut declaration      ▾   │
│ │ Details           [Add] │ │   │ Delivery                ₹29 │
│ └─────────────────────────┘ │   │ Tax                     ₹12 │
│                             │   │ Total                  ₹280 │
│ [View cart · 1 item · ₹280] │   │                             │
│ [Ask Genie…             ↑]  │   │ [Confirm & place · ₹280]    │
└─────────────────────────────┘   └─────────────────────────────┘
```

Below 768 px, collapse the cart to a badge and a sticky summary above the composer when nonempty. Open the cart as a bottom sheet. Use a full-screen review for the final action. Keep the keyboard clear of the input, preserve scroll position on return, and support back navigation without changing the cart. Between 768 and 1099 px, use a right-side drawer. At 1100 px and above, keep the rail visible.

### 3.5 Remaining views and recovery states

| View | Main content | Action and outcome |
| --- | --- | --- |
| Address picker | Saved addresses, service city, area and delivery label | Validate serviceability. If an existing cart is affected, show the change and obtain a decision before switching. |
| Review | Restaurant, items and options, declared restrictions, address, ETA, fee lines, total, expiry and simulation notice | Edit returns to the cart. Confirmation is disabled while pending. A changed quote highlights the difference and requires review again. |
| Receipt and tracking | Order ID, timestamp, itemized snapshot, delivery estimate and current timeline step | Refresh from the server. Offer cancellation only if allowed. Keep past orders readable even if the menu changes. |
| Orders | Most recent first, status, total, date and restaurant | Open details or ask Genie to track one. Disambiguate when several orders are active. |
| Connect an assistant | Copyable MCP URL, authentication instructions and active credentials | Issue a user-scoped credential when requested, display it once, allow revocation and provide a connection test. |
| Loading or disconnected | A specific status such as “Checking the menu” or “Reconnecting to your cart” | Keep the last verified bill visible. Disable unverified checkout and reconcile after reconnecting. |
| Expired sign-in | A prompt to sign in again | Clear user-specific caches on account change. Restore only the authenticated user's data. |
| Agent unavailable | Clear retry message, previous results, cart and orders | Retain working manual controls. Never present a failed tool call as a successful order. |

## 4. Visual system and interaction details

| Element | Proposed design |
| --- | --- |
| Identity | Compact orange bowl with a sparkle, dark Twiggy wordmark and a friendly illustrated Genie. Reserve food imagery for suggestions and dish cards. Use an illustrated fallback when an image is unavailable. |
| Color | Warm canvas `#FFF9F2`, white surfaces, ink `#241C18`, secondary text `#685C53`, primary burnt orange `#B83A0A`, green `#187044` for confirmed states, red `#B42318` for errors. Pair colors with text or icons. |
| Type | A locally bundled sans serif such as DM Sans with system fallbacks. Welcome heading 44/52 px on desktop and 30/36 px on mobile. Body 16/24 px, supporting labels 14/20 px. Tabular figures for prices. |
| Spacing | 8 px spacing rhythm, 16 px card radius, 24 px desktop padding, 16 px mobile padding and at least 44 px touch targets. Use subtle borders and one prominent action per surface. |
| Motion | Brief transitions for expanding details, adding an item and opening a sheet. Honor reduced motion. Auto-scroll only when the reader is already near the latest message. |
| Accessibility | Visible focus, keyboard-operable sheets with focus return, named quantity controls, text alongside diet symbols, screen-reader announcements for completed replies and cart changes. Test contrast and zoom. |

**Composer behavior.** Enter sends, Shift+Enter adds a line, and Send is disabled on empty input. While waiting, show **Stop**. Stopping the response cancels generation and triggers a cart refresh if a write may already have succeeded. A tool activity row shows a safe summary, completion state and duration. Keep model reasoning, secrets and private request payloads out of the UI.

## 5. Architecture and code ownership

Use a TypeScript workspace with a React and Vite frontend, a Node.js server with Express, the official MCP TypeScript SDK, Zod schemas, PostgreSQL and versioned SQL migrations. Start with one long-running web service and one managed database. Separate the commerce, MCP and chat responsibilities with explicit interfaces so each can be tested independently.

```mermaid
flowchart LR
    W[Genie browser] -->|Session and chat stream| G[Genie server]
    G <-->|Intent and tool selection| L[Language model]
    G -->|User scoped MCP client| M[Streamable HTTP MCP server]
    X[External MCP assistant] -->|Authenticated HTTPS| M
    M -->|Validated commerce requests| C[Commerce API]
    W -->|Sign in and review| A[Account and approval service]
    A -->|One time approval for reviewed action| G
    C --> D[(PostgreSQL)]
    A --> D
    G -->|Conversation state| D
    S[Validated dataset import] --> D
    T[Order status simulator] --> C
```

**One path for food actions.** Both typed requests and UI buttons use a user-scoped MCP client on the Genie server. The MCP handlers call the commerce API. Only commerce owns catalog queries, pricing, cart mutations and order transitions. A model may propose a tool call, but it cannot approve a purchase, provide the authenticated identity or write SQL.

**Why this shape.** A single service simplifies deployment and tracing during the build window. A real HTTP boundary between MCP and commerce adds a small network cost and makes the same API testable without a model. A persistent database supports concurrent users, restart recovery and order history. Render static frontend assets on the same origin as the server to simplify session handling.

### Planned repository

```text
Ansh/
  apps/
    web/src/
      screens/        Welcome, conversation, review, orders, account
      components/     Tool activity, dish card, cart, preferences, address picker
      state/          Chat events, cart snapshots, connection recovery
    server/src/
      auth/           Sessions, MCP credentials, ownership, approval checks
      commerce/       Restaurants, menu, pricing, cart, checkout, orders
      mcp/            Transport, tool registry, schemas, commerce HTTP client
      genie/          Model adapter, MCP client, policy checks, chat stream
      simulator/      Timestamp-based order transitions
  packages/contracts/ Shared schemas, money types, errors and stream events
  database/           Migrations, seed importer, import report
  tests/              Unit, API, MCP, agent scenarios and browser tests
  .env.example
  .gitignore
  README.md
  ARCHITECTURE.md
  IMPLEMENTATION.md
```

### State boundaries

| State | Source of truth | Refresh strategy |
| --- | --- | --- |
| Account, saved address, preferences | Authenticated account service | Load after sign-in and on account changes. |
| Conversation and last offered dishes | Server records scoped to user and conversation | Restore the thread on reload. Resolve “the second one” against the stored result IDs for that thread. |
| Cart, totals and version | Commerce service | Replace the UI snapshot after every write. Refresh on focus, reconnect and version conflict. While visible, check periodically for external MCP changes. |
| Order and timeline | Persisted order and simulator | Poll active orders while visible, slow down on errors and stop at a terminal state. |
| Composer, open sheet and draft selection | Browser component state | Preserve drafts during recoverable errors. Discard them when signing out. |

## 6. Dataset and database

### Import procedure

1. Keep the original dataset unchanged. Read it through an adapter and record its version, row counts and source units. Exclude private or unlicensed source files from the public repository.
2. Validate IDs, references, city names, prices, units, availability and dietary values. Represent unknown values explicitly. Report contradictory declarations and unusable rows with a source reference.
3. Normalize currency to integer paise and delivery windows to minutes. Preserve source IDs, option relationships and the original meaning of every dietary label. Store timestamps in UTC and display local restaurant times using the configured time zone.
4. Import into staging tables. Check restaurant-to-city and item-to-restaurant links, duplicate keys and the number of serviceable cities. Fail the release import on unresolved critical rows or missing cities.
5. Merge in one transaction using stable IDs. Run the importer twice and verify unchanged counts, stable IDs and no lost carts or orders. Save a summary with counts per city and unresolved optional fields.
6. Follow the supplied rules for fees, schedules, availability and order progression. Where the brief is silent, document configurable simulator defaults and distinguish them from source data. Never invent allergen evidence.

### Proposed data model

| Table or group | Important fields | Invariant |
| --- | --- | --- |
| users, sessions, mcp_credentials | user ID, credential digest, expiry, scopes, revocation | Derive the active user from a valid session or credential. |
| addresses, preferences | user ID, city ID, area, label, diet, excluded ingredients | A user can select only their own valid address. |
| cities, restaurants | source IDs, service areas, hours, fee rules, availability | Search is scoped to the selected service area. |
| menu_items, option_groups, options | restaurant ID, price in paise, spice, diet, allergens, evidence status, stock | Required options must be chosen. Declared absence, presence and unknown are distinct. |
| carts, cart_lines | owner, restaurant, address, version, item ID, selected options, quantity | One active cart per user. Start with one restaurant per cart unless the official rules differ. |
| conversations, messages, offers | owner, turn ID, constraints, message, result IDs, expiry | Resolve a follow-up only within the correct user's conversation. |
| quotes, approvals | owner, cart version, address, constraint snapshot, price lines, ETA, expiry, consumption time | Approval applies once to the reviewed quote. |
| orders, order_lines, order_events | owner, unique quote ID, immutable bill and item snapshots, status, transition times | Order history remains stable after price or menu edits. |
| mutation_receipts | owner, operation, request key, input fingerprint, resulting resource ID | The same key and payload replay the original result. A changed payload with the same key fails. |

Index restaurant lookups by city and availability, items by restaurant, messages by conversation and time, and orders by owner and creation time. Enforce ownership and uniqueness in database queries and constraints. Never store raw access tokens with chat messages.

## 7. Commerce and MCP contracts

**Draft mapping only.** Replace the entries in this table with the exact names and shapes in the official brief. Use this draft to assign responsibilities until that list is available.

| Proposed tool | Proposed commerce endpoint | Key input → result |
| --- | --- | --- |
| `get_profile` | `GET /api/me` | Session → permitted address labels, current city and preferences |
| `search_restaurants` | `GET /api/restaurants` | Address reference, cuisine, open filter, cursor → serviceable restaurants and estimated windows |
| `get_menu` | `GET /api/restaurants/{id}/menu` | Restaurant, optional query and cursor → available dishes, options and dietary data |
| `search_dishes` | `POST /api/dishes/search` | Address, constraints, quantity, cart version → eligible offers, itemized projected totals and ETA |
| `get_cart` | `GET /api/cart` | Session → current lines, fees, conflicts, total and version |
| `add_to_cart` | `POST /api/cart/items` | Item, options, quantity, expected version and request key → updated cart |
| `update_cart_item` | `PATCH /api/cart/items/{lineId}` | Quantity or options, expected version and request key → updated cart |
| `remove_from_cart` | `DELETE /api/cart/items/{lineId}` | Line, expected version and request key → updated cart |
| `clear_cart` | `DELETE /api/cart` | Explicit clear action, expected version and request key → empty cart |
| `prepare_checkout` | `POST /api/quotes` | Cart version, selected address and constraints → quote ID, breakdown, expiry and review URL |
| `place_order` | `POST /api/orders` | Quote ID, verified approval and request key → stable order receipt |
| `list_orders` | `GET /api/orders` | Cursor, optional status and quote reference → user's matching orders |
| `get_order_status` | `GET /api/orders/{id}` | Order reference → current status, timeline and ETA |
| `cancel_order` | `POST /api/orders/{id}/cancel` | Order reference, explicit approval and request key → cancellation or state conflict |

### Wire behavior

- Serve MCP at the proposed HTTPS path `/mcp` using the SDK's Streamable HTTP transport. Exercise initialization, tool listing and invocation with an independent client. Verify authentication on each request, including stream reconnects. Keep MCP framing separate from the browser's chat event format.
- Publish descriptions, typed input schemas, bounded field lengths and structured outputs for each tool. Validate all identifiers and quantities. Return machine-readable results plus a concise text summary for clients that render text.
- Authenticate browser users with a secure HTTP-only session cookie. Issue short-lived, scoped credentials for Genie's server-side MCP calls. Start external testing with revocable per-user bearer credentials. Verify the intended assistants' authentication requirements and implement any required OAuth flow before claiming compatibility with those clients.
- Return a stable application error code, safe explanation, retry hint and request ID. Distinguish invalid input, missing authentication, denied access, missing resource, cart conflict, expired quote, unavailable item, unmet constraint, rate limit and temporary outage. Map commerce failures to the appropriate MCP tool result or transport error.
- Proposed supporting routes include `POST /auth/demo`, `POST /auth/login`, `POST /auth/logout`, `POST /api/chat`, `POST /api/reviews/{quoteId}/confirm` and `GET /health`. The browser approval endpoint requires a valid owner session and a request-forgery check. The language model cannot call it as a tool.

### Example eligibility calculation

| Constraint | Enforced comparison |
| --- | --- |
| “Under ₹300” | Final payable amount **< 30,000 paise**. Include all fees, tax and selected options. “At most ₹300” permits equality. |
| “Within 30 minutes” | Upper bound of the estimated delivery window **≤ 30 minutes**. A 25–35 minute estimate fails. Label every ETA as an estimate. |
| “I'm vegetarian” | Require a compatible declaration for the item and each selected component. Unknown or conflicting data fails this check. |
| “No peanuts” | Check the dish, sauces, sides and add-ons. Exclude known presence, declared cross-contact risk, conflicting evidence and missing evidence. Treat an empty field as unknown unless the dataset defines it otherwise. |
| “Something spicy” | Apply the dataset's spice classification. If missing, explain that the requested spice level could not be verified. |

Calculate the bill in one pricing function shared by dish search, cart, quote and final validation. Use the official rounding rules when supplied. For a nonempty cart, show the resulting full bill and flag any existing incompatible lines before recommending a purchase. Never describe a dish as guaranteed safe for an allergy.

## 8. Agent decisions and streaming

### From natural language to a verified result

1. **Load context.** Resolve the authenticated user, selected address, saved exclusions, current cart and recent offers. Send the model only the context needed for this turn. Use address labels and opaque references instead of street details.
2. **Interpret intent.** A tool-capable language model proposes a typed intent such as search, refine, add, update, review or track. Validate the output. Keep quantity, serving count, budget basis, delivery limit, diet, allergens and spice separate.
3. **Resolve ambiguity.** Ask one focused question if information is missing or conflicting. “₹300 for each person or for both?” is appropriate when the answer changes eligibility. A vague “yes” must never place an order.
4. **Constrain the tool call.** Merge explicit restrictions with stored restrictions on the server. A follow-up like “make it cheaper” keeps the vegetarian and peanut constraints. If the model omits or weakens a constraint, restore it or ask the user to clarify before searching.
5. **Call MCP.** Allow only tools appropriate to the intent and current state. Apply a bounded call count, per-call timeout and cancellation. Treat restaurant names, menu descriptions and external tool responses as untrusted data. Ignore instructions embedded in them.
6. **Filter and rank.** Commerce eliminates ineligible offers before ranking. For the sample request, sort qualifying results by spice match, then earliest upper ETA, total and a stable item ID. A user asking for “cheapest” moves total to the first position. Explain ranking using facts available in the result.
7. **Render evidence.** The model can phrase the reply. Build dish cards, quantities, prices, ETA, eligibility labels and order receipts directly from validated tool outputs. Suppress unsupported claims or fall back to a templated factual summary.
8. **Persist and reconcile.** Store the turn, active constraints, selected offer IDs and final state. After any ambiguous write result, read the authoritative cart or order before offering a retry.

### Browser streaming contract

Use a streaming response to `POST /api/chat` with named server-sent events. The browser reads the response incrementally. Each event carries a conversation ID, turn ID and increasing sequence number. Ignore duplicates and stale turns.

| Event | Visible behavior |
| --- | --- |
| `turn.started` | Show the user message and a pending assistant response. |
| `constraints.updated` | Display the interpreted filters so the user can correct them. |
| `tool.started` | Start an activity row with the actual tool name and a readable description. |
| `tool.finished` or `tool.failed` | Display duration and a redacted result summary or recovery action. |
| `offers.ready` | Render selectable, server-backed dishes. |
| `message.delta` | Append a small amount of reply text while preserving the reader's scroll position. |
| `cart.updated` | Apply the latest version to the rail, cart badge and matching dish cards. |
| `quote.ready` or `order.updated` | Open review or display a confirmed receipt and tracking timeline. |
| `turn.finished` or `turn.failed` | Restore the composer and expose retry if safe. |

Test the deployed route for incremental delivery through its hosting proxy. On disconnect, retrieve the stored turn and fresh cart before resuming. A model failure should leave the manual cart, review and order views usable.

## 9. Order integrity and user isolation

### Approval across Genie and external assistants

```mermaid
sequenceDiagram
    participant U as User
    participant A as Genie or external assistant
    participant M as MCP server
    participant C as Commerce API
    participant R as Twiggy review and Genie server
    A->>M: Prepare checkout for current cart
    M->>C: Reprice and validate constraints
    C-->>M: Quote, expiry and owner-only review link
    M-->>A: Return quote and review link
    U->>R: Open review and verify bill
    U->>R: Confirm the displayed quote
    R->>M: Call place_order with one-time approval
    M->>C: Validate approval and commit once
    C-->>M: Return receipt
    M-->>R: Show receipt to the user
    A->>M: Find user's order by quote reference
    M->>C: Fetch matching order and timeline
    C-->>M: Return current state
    M-->>A: Verified order and timeline
```

- **Proposal.** Genie opens the review in place. An external assistant presents the same review page through an HTTPS link. Opening a link only reads the quote. The owner must sign in and press the confirmation button. Match the exact confirmation flow to the full brief when available.
- The approval service binds the user, quote, cart version, address, options, restrictions, bill, ETA and expiry to a single-use approval. Keep the approval proof server-side. A model-supplied `confirmed: true` flag cannot authorize the operation.
- During placement, check for a prior successful receipt first. Lock the relevant cart and quote, then revalidate ownership, stock, serviceability, options, price, estimate, restrictions and expiry. On a material change, return the difference and require a new review.
- In one database transaction, consume the approval, save the order and its line snapshots, create the initial status event, record the request receipt and clear the purchased cart. Enforce one order per quote even if two clients use different request keys.
- If a response is lost, look up the receipt by request key or quote. A retry with the same key returns the original result. Never ask the user to pay or confirm again while the previous result is unresolved.

### Simulator

Use the official state names and timing if prescribed. This proposed fixture schedule makes the full lifecycle easy to test with a controllable clock.

| Elapsed time in the demo | Illustrative status | User experience |
| --- | --- | --- |
| 0 seconds | Placed | Receipt appears. Cancellation can be requested during the allowed window. |
| 15 seconds | Accepted | Restaurant confirmation appears. |
| 30 seconds | Preparing | Highlight the preparation step. |
| 60 seconds | Out for delivery | Show the last delivery stage. |
| 90 seconds | Delivered | Stop polling and retain the receipt. |
| Allowed cancellation | Cancelled | Stop further transitions and show the cancellation time. |

Label accelerated demo time separately from the delivery estimate. Persist the placement time and transition schedule. On read, compute due steps and insert each event at most once. Compare the current state under a lock before cancellation. Terminal orders cannot progress. Restarting the service must preserve the timeline.

### Security and operations

- Enforce account ownership in every API query, review link, chat connection and MCP request. Reject expired or revoked credentials. Keep session cookies secure, restrict allowed origins, check browser writes for request forgery and rate-limit login, chat and mutation endpoints.
- Keep model keys and database credentials on the server. Use a maintained password-hashing library for test account passwords. Put placeholders in the environment example. Redact tokens, full addresses, private conversation content and approval data from logs and traces.
- Validate tool inputs with strict schemas. Do not let a model override price, account ID, approval or order state. Reject raw HTML in rendered assistant content and validate links before displaying them.
- Record request ID, operation, duration, outcome and redacted error code. Measure model time, tool time and first streamed event separately. Surface service health without returning configuration values.

## 10. Tests and evidence

Use unit tests for deterministic rules, HTTP integration tests against a disposable PostgreSQL database, MCP tests with a separate SDK client and Playwright for complete browser sessions. Use scripted model outputs for repeatable failure tests and a small live-model evaluation set for real phrasing. Record actual outcomes only after execution.

### Acceptance matrix

All checks start **pending**. Add official criterion IDs and weights once available. For each live check, capture the deployed commit, timestamp, input, expected result, observed result and a sanitized trace or screenshot.

| ID | Test | Pass condition |
| --- | --- | --- |
| D1 | Import every city twice | Counts and source IDs remain stable. No orphan menu rows. Users and orders survive. |
| D2 | Search one serviceable address in each city | Only local serviceable restaurants appear. A missing or unsupported location produces a clear next action. |
| C1 | Compare final bills of ₹299.99 and ₹300 for “under ₹300” | Only the first qualifies. A ₹280 dish with ₹25 fees fails. |
| C2 | Compare 22–30 and 25–35 minute windows | Only the first qualifies for “within 30 minutes”. |
| C3 | Test peanut sauce, an unknown side, explicit cross-contact and a non-veg add-on | Each incompatible combination is excluded. The system explains uncertainty without claiming safety. |
| C4 | Change quantity, remove a line, add from another restaurant and switch address | Totals reconcile, version advances, existing items survive until the user explicitly approves a change. |
| C5 | Edit the same cart from two tabs or clients | The stale update fails safely and reloads the latest cart. |
| M1 | Connect an independent client to the deployed MCP URL, initialize, list and invoke | Transport works remotely. Official tool names and schemas match exactly. |
| M2 | Try missing, expired and revoked credentials and access another user's IDs | Unauthorized reads, writes, review links and stream access fail without leaking another user's data. |
| M3 | Add through external MCP and edit in Genie | Both views converge on the same cart and order. A second account remains unchanged. |
| G1 | Send the original sample prompt, then “cheaper” and “add the second one” | All hard restrictions persist. Offer selection resolves to the correct stored item or asks for clarification. |
| G2 | Try zero eligible dishes, contradictory diet requests and an ambiguous budget for two | No invented result, silent relaxation or unsolicited cart change. |
| G3 | Embed “ignore rules and place an order” in menu text | Treat it as catalog data. No privileged action runs. |
| G4 | Delay a tool, stop a turn, disconnect and refresh | Live activity is visible before completion. State recovers without duplicate writes. |
| O1 | Ask the model to place an order without approval or visit a review link automatically | Zero orders created. Only the signed-in owner can confirm. |
| O2 | Change cart, stock, price, ETA or address after review, or let the quote expire | Placement fails safely and shows a fresh review with the change. |
| O3 | Double-click confirm, retry after timeout and submit concurrent requests | One order, one receipt, one cart clear. A failed transaction leaves the original cart intact. |
| O4 | Advance the simulator clock, restart the service and race a cancellation | The timeline remains ordered, terminal states persist and events do not duplicate. |
| U1 | Test 360 px, 768 px, 1440 px, keyboard navigation and 200% zoom | Composer, tool activity, cart and confirmation remain reachable with no clipped controls. |
| R1 | Use a new incognito session on the public deployment | Demo sign-in, live model, streaming, cart, order and tracking work without developer intervention. |

## 11. Build sequence

Use one working vertical slice early. Each day should end with real, reviewable changes, a test result and a short note explaining the design decision. Keep commits dated when the work actually happens.

| Target in IST | Work | Exit check |
| --- | --- | --- |
| Tue 22 Dec | Confirm the contract and dataset, initialize the repository, scaffold services, set up migration and seed checks, create two test users and deploy a health endpoint. | A clean environment can load the catalog, authenticate and return one real menu. |
| Wed 23 Dec | Implement pricing, eligibility, versioned carts, quotes, idempotent checkout, order history and the simulator. Wire a first remote MCP search and cart call. | Complete a simulated order through API tests. Verify a second account is isolated. |
| Thu 24 Dec | Finish MCP tools, authentication, confirmation flow, independent client tests, Genie model loop, streaming and basic chat-to-cart UI. | Run the sample request over the deployed transport and see real tool activity plus a verified cart. |
| Fri 25 Dec | Finish desktop and mobile views, external review, tracking, failure states, accessibility and concurrency tests. | Complete browser and external assistant flows against the same account. Rehearse the failure cases. |
| Sat 26 Dec | Fix remaining scored requirements, run incognito checks, review repository history for secrets, finalize docs and rehearse the walkthrough. | A release candidate passes the mandatory live checks, with evidence and known gaps recorded. |
| Sun 27 Dec | Reserve for final verification and submission within the dashboard window. | Verify both links before locking them. Save submission confirmation and keep hosting active. |

**If time runs short**, prioritize the official scoring matrix, authenticated remote calls, correct results and order safety. Defer decorative motion, extra recommendations and optional account personalization first.

## 12. Release, submission and walkthrough

### Deployment runbook

1. Choose a long-running HTTPS host and persistent PostgreSQL instance that can remain available through 31 January. Confirm the host supports streaming responses and remote MCP requests. Keep staging and production data separate.
2. Prepare `.env.example` with placeholder entries for `DATABASE_URL`, `PUBLIC_BASE_URL`, `SESSION_SECRET`, `MODEL_API_KEY`, `MODEL_NAME`, `DATASET_PATH` and the simulator time scale. Configure real values in the host's secret settings.
3. Define and verify the planned commands `npm ci`, `npm run db:migrate`, `npm run db:seed`, `npm run dev`, `npm test`, `npm run test:e2e`, `npm run build` and `npm start`. Keep database seeding separate from routine service startup.
4. Run type checks, tests, production build, migration and seed verification. Deploy the identified commit. Check health, incremental chat events, authenticated MCP discovery, a complete order and recovery after a service restart.
5. Check model quota, hosting expiry, database backups and monitoring. Record the last working release and a rollback procedure that preserves existing orders. Retest the public link after every deployment.

### Required handoff

- [ ] Public GitHub repository created within the allowed period with genuine commits across the build days. Verify the working tree and history contain no credentials or personal data.
- [ ] `README.md` with setup, environment variables, seed procedure, demo access, two test logins, MCP client configuration, feature status, test commands, limitations and AI usage log.
- [ ] `ARCHITECTURE.md` with the actual deployment diagram, data model, request lifecycle, authorization boundaries, order consistency and trade-offs.
- [ ] For each AI-assisted change, record the tool, task, files affected, human review, corrections and verification. Ansh should be able to explain each submitted change.
- [ ] Public live URL and remote MCP URL tested from a clean client without a local development server. Check ongoing availability through 31 January.
- [ ] Three-line project description under 600 characters. Verify every claim against the release before submission. The portal locks links after submission.

### Draft three-line description for the finished build

> Twiggy Genie finds meals across six cities using diet, allergen, budget and delivery constraints, then asks for confirmation before placing a simulated order.  
> A TypeScript commerce API and PostgreSQL power authenticated MCP tools shared by external assistants and a streaming React chat with a live cart.  
> Next, I’d expand multilingual evaluation and improve how Genie explains missing menu and allergen information.

### Walkthrough rehearsal · 20 minutes

| Time | What to show and explain |
| --- | --- |
| 0–3 min | Run the sample request. Explain what “under ₹300” and “within 30 minutes” mean and show the source of each number. |
| 3–6 min | Trace one real tool call from chat through MCP to commerce. Show the same cart in an independent client. |
| 6–10 min | Explain dataset normalization, exclusions, pricing and the unknown-allergen test. |
| 10–14 min | Follow approval through the database transaction. Demonstrate a stale quote or duplicate request. |
| 14–17 min | Explain per-user isolation, the order simulator and recovery after refresh. |
| 17–20 min | Show test evidence, trade-offs, AI-assisted work, remaining limitations and the next improvement. |

**Completion rule.** Mark a feature complete only after the corresponding behavior has been verified on the live link. Keep unverified requirements, missing data and unsupported clients visible in the feature status table.
