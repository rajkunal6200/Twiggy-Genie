# Architecture and walkthrough

## Component diagram

```mermaid
flowchart TD
    Web["Browser and live cart"] -->|HTTPS| API["FastAPI and bearer authentication"]
    External["External MCP client"] -->|Streamable HTTP at /mcp| API
    API -->|Chat| Genie["Genie planner and TF-IDF retrieval"]
    API -->|Tool request| Tools["MCP tool registry"]
    Genie -->|In-process tool call| Tools
    Tools --> Commerce["Commerce rules and transactions"]
    Commerce --> Catalog["CSV catalogue in memory"]
    Commerce --> DB[("PostgreSQL or SQLite")]
    API -->|Profile and session access| DB
    API -->|Chat stream and order events| Web
```

## Data model

| Entity | Key and relationships | Data and lifetime |
| --- | --- | --- |
| Restaurant | `id` | City, coordinates, hours, open status, cuisine and rating. Loaded from the seed catalogue. |
| Dish | `id`, `restaurant_id` → Restaurant | Price, preparation, dietary labels, allergens, spice and rating. |
| User | `users.id`, unique email when registered | Password hash, profile JSON and one active cart keyed by dish ID. Rules, pending proposal, ticket digest, expiry, second approval and group invite belong to this row. |
| Session | `sessions.hash`, `uid` → User | Digest of a bearer token and expiry. Logout deletes the session. |
| Order | `orders.id`, `uid` → User | Creation time, immutable price and item snapshot, cancellation flag. The simulator derives progress from elapsed time. |

The arrows describe application relationships. Ownership checks use the authenticated user ID. The catalogue lives outside the SQL tables. Guests have no email or password.

## Trade-offs

- **One service and shared tools** keep browser and external checkout rules consistent. Python imports and a sleeping database can still delay cold starts.
- **One JSON cart per user** keeps edits and ticket invalidation in one transaction. Simultaneous edits to the same cart must be serialized. A stale quantity update is rejected.
- **Local retrieval** keeps inference costs low and avoids sending profiles to a hosted LLM. It handles a narrower range of language than a generative model.
- **Derived order states and SSE** avoid a dedicated background queue for the simulator. Real deliveries would require durable courier events and reconnect handling.
- **Worker-local throttling** limits bursts per process. A multi-instance deployment needs coordinated edge limits. The bounded production check does not establish large-scale capacity.

## One policy boundary

The browser uses same-origin FastAPI routes. Genie invokes the MCP SDK's registered tools in process. Remote clients use the SDK's stateless Streamable HTTP app at /mcp. Both paths call the same typed functions in commerce.py. The chat transport emits NDJSON. The tracking endpoint emits SSE. All dynamic catalogue and chat text is rendered as text nodes.

An ASGI middleware resolves the bearer digest to a user for each request. ContextVar propagates that identity into the SDK. No tool accepts a user ID. PostgreSQL (or SQLite for local development) stores users with profile and cart JSON, expiring sessions and immutable order snapshots with an owner ID. Passwords use scrypt with a random per-user salt. Logout revokes the session. Anonymous eval users are fresh identities. The simulator has no payment integration.

## Why confirmation lives in code

The model or chat client cannot determine whether an old quote is still current. Preview creates 24 random bytes and stores only the digest, owner and five-minute expiry. A cart mutation, profile save or new preview invalidates the old quote. At checkout a transaction (per-user PostgreSQL advisory lock or SQLite BEGIN IMMEDIATE) checks ownership, expiry, current menu rules and prices. It stores an order and clears the ticket and cart atomically. Two simultaneous retries can produce only one order. Totals above the profile budget or ₹2,000 trigger a second round trip even if the client tries to set confirm_extra on the first call. A third-party MCP client is responsible for collecting human consent. The server can enforce the protocol, but cannot verify a human spoke.

## Ask or act

The planner handles a bounded set of English and Hinglish expressions with standard library regex, menu vocabulary and current cart context. An ambiguous edit asks for one dish. A clear food request runs constrained search, changes the cart and previews. A yes can accept a proposed substitute for preview. Placing the order requires a new yes bound to the active ticket. A suggestion leaves the basket alone. A refusal preserves the cart. A new chat turn can use cart state, but arbitrary conversation history is not interpreted. Set enduring exclusions in the profile. Recognized allergen and diet restrictions are stored with the active cart. Explicit price and ETA limits persist until the cart is cleared, emptied or ordered, or the profile changes. A subsequent add can tighten these limits. Group edits lock both user IDs in stable order in PostgreSQL and recheck the invite after acquiring the locks. A batch goes through one add_to_cart transaction with an expected basket and one final validation pass. Failed lines roll back every change.

A group link is a random, revocable, 30-minute capability in a URL fragment. Only its digest is stored. The group endpoint validates both users’ restrictions and returns a short receipt. It never returns the host’s address, bearer, cart ticket or order controls. An addition invalidates the active quote. The host polls for changes while the sharing panel is active. The invite expires on checkout, clearing or profile change.

The Docker service runs a quantized SmolLM2 model in a bounded worker thread. The planner first calls search_restaurants with the user's constraints. For soft preferences it shortlists up to four eligible dish names. The model measures the average log probability of the request tokens after each dish prefix. Culinary keyword hints contribute an additional score. The chosen name must map back to an actual candidate. The server emits a ranking event separately from the MCP tool trace. The model never receives descriptions, credentials or checkout authority. A lock limits inference to one active call. Timeouts and contention use local fallback ranking. An optional Ollama adapter handles unresolved search terms on loopback.

Profile diet and allergens always take precedence. Jain means vegetarian and Jain-friendly, eggetarian permits egg and vegetarian, nonveg permits all types. Unsupported profile allergens block selection. The simulator relies on supplied allergen labels and cannot establish real food safety. The catalogue loader discards descriptions, including hostile text. For an ETA, compute great-circle distance in km, multiply by 2.5 minutes/km, round up and add preparation minutes. Parallel items use the longest ETA. The dataset is_open flag controls availability. There are no extra fees.

## Failure and change

The first evaluation exposed a false chicken biryani match in Delhi. The search combined restaurant and dish names, so “Biryani” in a restaurant name could satisfy one word and chicken in the dish another. Search now requires a match within one field and Genie verifies dish words on the selected item. The new behavior offers a chicken alternative without modifying the cart and still counts it as a miss because no correct local dish exists.

## 20-minute demo plan

1. Minutes 0–4. Show a guest profile and a signup, change city, explain the seed and ETA.
2. Minutes 4–8. Ask for spicy food under ₹300. Show tool traces, edit quantity, inspect preview, decline and try a milder swap.
3. Minutes 8–12. Run smoke.py and explain bearer scope, invalidated tickets and replay. Demonstrate the two-step high-value challenge.
4. Minutes 12–16. Place a small order and show live stages. Status is computed from elapsed time, one stage per 20 seconds. Cancel a new order before preparation.
5. Minutes 16–20. Open eval-results.txt, explain case 15, the regex limitations and a future improvement. A learned parser could propose structured search arguments, leaving validation and checkout in the current tools.

## Shortlists and personal recommendations

The agent calls search_restaurants once per objective. The server ranks all eligible dishes within each open kitchen, then orders the winning dishes across kitchens. A repeated winner is skipped and the next distinct dish is labelled as another option. Each card shows the whole proposed cart price. For descriptive comparisons SmolLM2 can flag a pick from this set. A five-minute server-side proposal binds the displayed numbers to dish IDs and an expected cart. A number selects an item for review. A bare yes cannot select from multiple cards.

“My usual” replays the most common compatible basket. “Like my usual” uses the same history via track_order, retrieves dishes sharing menu words, removes old IDs and ranks up to four remaining candidates. If there is no history or overlap Genie asks a question. The model only ranks names. No chat text, restaurant descriptions or model output becomes a checkout credential.

## V7 interaction and delivery

Mood buttons generate ordinary constrained chat turns. Search runs through the same typed MCP tools. Shortlists hold candidate identifiers and comparison metrics for five minutes. An expected-cart check prevents a stale selection from overwriting a group update. Voice transcripts share the text handler. Local read and repeat commands preserve the active ticket. The live region announces complete replies once, while the visual chat receives NDJSON deltas. A separate status stream reconnects on interruptions. See WALKTHROUGH.md for the demo and threat model.

Authentication and tool handlers offload synchronous database work to workers. SQLite read-only transactions use deferred locking. Writes keep immediate locks. PostgreSQL serializes per-user writes. Vercel requires PostgreSQL and runs the lightweight ranking path unless a model is separately provisioned.

## V8 cart synchronization

Every shopping surface reads the same confirmed basket and pending quantity map, indexed by the original dish ID. Each tap updates the controls immediately. The client merges taps for 85 ms and serializes writes. A newer quantity takes precedence over a response still in flight. The server receives an absolute quantity and the expected cart snapshot in add_to_cart. A zero removes the dish. A conflict discards stale pending edits and fetches the authoritative basket without retrying an ambiguous write.

Prices, restaurant availability, dietary checks, original order limits and checkout tickets stay on the server. Changing the cart removes pending checkout buttons. Review waits for the write queue to finish. Group guests retain add-only access to protect other participants’ items.

When loading the catalogue, the server joins the dish to the restaurant by ID once. Dish rating, restaurant name and restaurant rating then travel in the same result through search, menu, preview and cart. No per-card restaurant network request is needed. The WebP photo sheets are illustrative and cached separately from personalized API responses.

### Restaurant discovery and pricing
The home screen builds cart, recommendations and discovery together from one profile and cart snapshot. One city-level response supplies the nearby list, dish location buttons and kitchen detail panels. The API projects typed catalogue fields, filters menu statistics through the same diet and allergen predicate as commerce, and measures distance with the ETA helper. The external map link contains only the restaurant coordinates. Restaurant descriptions never enter the view.

POST /api/offers compares the expected quantities inside the user transaction. A mismatch returns 409. A change updates the cart rules and invalidates outstanding confirmation IDs. The server computes the largest eligible demo discount on each cart read, edit, preview and checkout. Subtotal controls spending limits and confirmation challenges. Total is the simulated charge. The client may estimate savings while edits are pending. The next server snapshot replaces this estimate.

### Request path under load

One startup endpoint reads a snapshot and releases the database connection before catalogue filtering. The same catalogue function backs MCP search. Mutations retain a per-user transaction lock on Postgres. Read-only requests skip the advisory lock. The pool allows four connections and up to 32 waiting requests per worker. A quantity edit reads profile, rules and items together, updates changed restrictions only and revalidates the entire cart before commit. Genie runs blocking database sections in the thread pool. Its reply carries the cart when available, avoiding a redundant read.

The client cancels superseded searches, keeps up to 16 catalogue responses for 20 seconds in memory, invalidates them on cart changes and never retries a mutation automatically. BroadcastChannel carries an invalidation signal only. A returning tab fetches the authoritative cart and drops obsolete confirmation buttons on a changed snapshot. This is not continuous cross-device push. Group sharing uses polling and order tracking uses SSE.

The ASGI layer bounds request bodies to 64 KiB including chunked requests, forbids framing and sets private response cache controls. Login and signup have separate 20-per-minute token buckets per client address. Chat and guest provisioning each have 180 per minute per address. Buckets are bounded and local to one worker. Three scrypt jobs may run concurrently per process. For larger fleets use distributed admission controls, trusted proxy address handling and monitor database queue depth, errors and p95 latency before increasing concurrency.

### Hosted plan selection
After extracting hard constraints, intent.py compares word and character trigram vectors with a cosine nearest-neighbour model. Each worker fits IDF weights on first use. Separate label sets represent a search query and a suggestion or comparison route. Both need minimum similarity and a winning margin. The training corpus excludes restaurant descriptions, session data and evaluation prompts. The model cannot emit order IDs, tool arguments for mutations, confirmation tokens or dietary overrides. It can infer a search term or a read-only route. The planner still validates eligibility and requires explicit acceptance for inferred items.

The deployment copies an allowlist of static assets during build. Dynamic API and MCP requests use the Python function. On a new PostgreSQL schema a transaction-scoped lock serializes initialisation and a second metadata lookup avoids racing another worker.
