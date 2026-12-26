# Twiggy Genie

India AI Open · Round 2 · AI Engineer Build

A simulated food ordering service for MCP clients and a responsive web chat. Python 3.12, FastAPI, the official Python MCP SDK, PostgreSQL or SQLite, SmolLM2 and browser APIs. No model account, real payments or external database required.

[Open the live app](https://twiggy-genie-phi-gules.vercel.app) · [Repository](https://github.com/rajkunal6200/Twiggy-Genie)

Remote MCP URL is `https://twiggy-genie-phi-gules.vercel.app/mcp`. POST the sample profile below to `https://twiggy-genie-phi-gules.vercel.app/api/eval/token` for a fresh test identity. Allow time for the free service to wake up.

## Reviewer quick start

Open the [live app](https://twiggy-genie-phi-gules.vercel.app) in a private window. The guest session needs no login. Ask “Spicy vegetarian food under ₹300, no peanuts”. Review the cart and say “yes” only if you want a simulated order. No money or real delivery is involved.

### Setup and environment

Follow [Start here](#start-here) for Python installation and startup. The default local database is SQLite. [.env.example](.env.example) documents optional variables. To use a file, copy it to `.env`, install `python-dotenv` and start with `python -m uvicorn app:app --env-file .env --port 8000`. Otherwise export variables in the shell before launch. Use a private DATABASE_URL on Vercel. Never put credentials into the example file.

### Test logins

- **Guest** — open a new private window for a separate test identity. No password is required.
- **Registered user** — choose Sign in → Create account. Use a fresh fictional address such as `review-<unique-id>@example.invalid` and a new password of at least eight characters. Sign out and log back in with the same pair. There is no shared account that could expose another reviewer's cart.
- **MCP client** — see [MCP client](#mcp-client) for the exact POST request. The evaluation endpoint creates a new user each time. Keep the returned token private.

### Feature status

| Area | Implementation and verification |
| --- | --- |
| M1 | Signup, login, user profiles, isolated carts and orders. Local account tests and live guest access checked. |
| M2 | 120 restaurants, 3,000 dishes, six cities. Filters, distance-based ETA, closed-restaurant checks and simulated delivery. |
| M3 | All eight typed tools via authenticated Streamable HTTP at `/mcp`. Tested with the official Python client. |
| M4 | Streaming Genie, visible tool calls, comparisons, quantity edits and swaps. The hosted planner combines TF-IDF retrieval and explicit rules. Unfamiliar wording can require clarification. |
| M5 | Server-side diet, allergen and spending checks. Expiring, single-use confirmation and second approval above budget or ₹2,000. |
| M6 | 40 supplied intents. 35 exact, 39 including approved substitutions, zero detected constraint violations. Details in [Verification and results](#verification-and-results). |
| Extras | Preference history, SSE tracking, group links, mood, Hinglish, voice and accessibility controls. Speech depends on the device and browser. Discounts and locations are demo data. |

### AI usage log

| Stage | Assistance and checks |
| --- | --- |
| Planning and development | I used ChatGPT and Codex to interpret the brief, design the architecture, generate and revise Python, JavaScript, CSS and documentation, and troubleshoot deployment. |
| Evaluation and debugging | AI assistance helped write tests, analyse missed intents, fix incorrect dish matching, check mobile cart interactions and run SDK and load tests. The original dataset and failed cases remain visible. |
| Runtime | The hosted search model uses menu names and authored phrases. Optional local SmolLM2 ranking and Ollama search are separate. No hosted generative LLM is required. Commerce code owns validation and checkout. |

See [architecture, data model and trade-offs](ARCHITECTURE.md) and [walkthrough notes](WALKTHROUGH.md).

## Voice, mood and accessibility

Use Voice & access or Alt+V. Choose an installed device voice and reading speed, turn on spoken replies or increase contrast. Alt+M starts or stops microphone input, Alt+B reads the cart, Alt+R repeats the last reply and Escape stops speech. A screen reader can use the first keyboard shortcut button and the live status region. Try “read cart”, “help” or “compare options” followed by “pick the fastest”. Hindi and Hinglish recognition depend on the browser. Responses are in English. Audio controls were tested with simulated browser voices.

Choose Cozy, Fresh, Celebrating or Very hungry to get a budget-aware suggestion. Nothing enters the cart from these suggestions until you approve. Try “something cheaper” or “something faster” with one item in the cart. See [walkthrough and interview answers](WALKTHROUGH.md).

## Try these flows
 
- In Explore menus, type a dish or tap a quick filter. Sort by fastest delivery, top dish rating or price. Tap the dish name for details or use Full menu to see the kitchen’s profile-compatible dishes.
 
- Open a featured dish to check its allergens, adjust the quantity and review the itemised bill. Food images are illustrative. The dataset determines prices, availability and dietary flags.

- Start with a fresh Bengaluru cart. “Order a dosa and a paneer butter masala under ₹500” prepares a two-item preview. “Remove dosa” edits only that line. “Do dosa aur ek idli 850 ke andar” shows quantity parsing in Hinglish.
- “Order paneer without peanuts and dairy” excludes both ingredients. A safe substitute requires explicit opt-in, then a separate order confirmation. Recognized exclusions and stricter diets stay active for the cart. Save enduring restrictions in your profile.
- In Pune, ask for 10 paneer biryanis. Inspect the proposed replacement and total before choosing Add & review. The default budget triggers another confirmation. In Hyderabad try dessert under ₹150. The minimum eligible meal costs ₹184. Only an explicit new limit opens the alternative search.
- Open the cart and select Invite friends. Send the generated link to a friend. The friend can add dishes under both profiles’ restrictions. Only the host can check out. Links expire in 30 minutes and can be closed sooner. Anyone with the link may add items, so keep it private.
- Use Weather picks & voice for city-level Open-Meteo suggestions or select Hot, Rainy or Cool. The weather lookup sends city-centre coordinates only. Voice depends on the browser, microphone and recognition language.

## Start here

On Windows with Python 3.12 and the Python launcher installed, extract the entire project and double-click **start.bat**. The first run installs dependencies. Leave the console open. Alternatively, from the directory containing app.py:

```sh
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS/Linux instead: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app:app --port 8000
```

Open http://127.0.0.1:8000. A guest starts in Bengaluru with a ₹500 vegetarian profile. Edit preferences before ordering, or use Sign in → Create account for a persistent identity. Saving preferences clears the cart. Use fictional addresses for this demo. City centre coordinates are the fallback for text addresses. Enter latitude and longitude to change the ETA.

Try “something spicy under ₹300”, “make it two”, “swap the dosa for something less spicy” (when the cart has dosa), “yes”, then “track order”. For the second confirmation test, add seven D0001 servings in Bengaluru with a vegetarian profile and no exclusions. “My usual” chooses the most frequent eligible basket among the last 50 uncancelled orders, breaking ties by recency. “Ek dosa under 400” and “haan” show basic Hinglish support. Voice uses the browser's recognition and speech synthesis when available. It may use an external recognition service. Use HTTPS or localhost and allow microphone access.

## MCP client

Replace the base URL with the deployed HTTPS origin for remote use. Mint a fresh user per test:

```sh
curl -X POST http://127.0.0.1:8000/api/eval/token -H 'Content-Type: application/json' -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Response is `{"token":"..."}`. Set Streamable HTTP URL to **http://127.0.0.1:8000/mcp** with header **Authorization: Bearer YOUR_TOKEN**. Use the SDK smoke client below or a desktop MCP client supporting custom headers. The bearer expires after 24 hours. Do not commit it.

| Tool | Main inputs and behavior |
| --- | --- |
| search_restaurants | sort_by (price, speed, rating or taste), taste_terms, query, cuisine, veg, min_rating, max_price, max_eta, min_spice, max_spice, diet, exclude_allergens. Returns one ranked match per open local kitchen. |
| get_menu | restaurant_id, e.g. R001. Profile-filtered menu. |
| add_to_cart | dish_id, quantity, mode add/set/replace, optional replace_id. Set quantity 0 to remove. |
| view_cart | Empty object. Returns quantities, total, address, ETA and limits. |
| preview_order | Empty object. Show the returned quote and ask for explicit confirmation. |
| place_order | confirmation_id after yes. On NEEDS_CONFIRMATION ask again, then retry with the same ID and confirm_extra true. |
| track_order | Optional order_id defaults to the latest owned order. |
| cancel_order | order_id, allowed during PLACED and ACCEPTED. |

The HTTP commerce equivalent is POST /api/tools/{tool_name} with the same JSON arguments and bearer. Signup and login use POST /api/signup and /api/login with email and password (8+ characters). Signup also takes profile. GET or PUT /api/profile reads or replaces preferences. POST /api/chat streams newline-delimited tool and text events. GET /api/events/{order_id} streams status via SSE.

## Verification and results

Run against a clean local test server. Smoke and evals create simulated orders.

```sh
python -m unittest -q
python smoke.py http://127.0.0.1:8000
python evals.py http://127.0.0.1:8000
```

The unit suite passed 31 tests. The official Streamable HTTP client initialized, inspected typed schemas and exercised all eight tools. Chromium checks at 1340×850 and 390×844 covered guest ordering, quantity edits, confirmation, browsing and cart updates. Additional checks at widths of 360, 768 and 1440 pixels cover delayed searches, sorting, dish details and rapid cart edits. To repeat those browser checks install Playwright separately with `pip install playwright`, run `python -m playwright install chromium`, then `python browser_check.py`.

Local HTTP run with SQLite and hybrid retrieval and deterministic policy on the supplied 40 cases (including repeated prompts with different profiles), recorded in eval-results.txt:

| Tasks passed | Detected violations | Mean tool calls | Mean latency | Model cost |
| --- | --- | --- | --- | --- |
| 35/40 (87.5%) | 0 | 4.825 | 10.3 ms | $0 |

Latency includes chat streaming, inspection of the cart and any confirmation turns, excluding token creation. Calls count agent trace events, excluding the evaluator's inspection. The parser runs locally. Cost excludes hosting and compute. Checks cover profile/catalogue compatibility, listed allergens, budget caps, early placement, selected dish and quantity constraints, clarification, refusal and confirmation outcomes. These results do not predict hidden scores. The injection case is a name mismatch, so test_app.py separately probes the actual R007 record.

Five requests could not be fulfilled. Pune had no matching paneer biryani for case 5. Delhi and Pune lacked matching chicken biryani for 15 and 29. Mumbai and Hyderabad had no eligible dessert under ₹150 for 20 and 34. These five still count as misses in the strict 35/40 score. In a separate measure, 39/40 scenarios resolve if the simulated user explicitly accepts compatible alternatives. This includes cases 5, 15, 20 and 29. Case 34 leaves the cart empty under the original ₹150 cap. The evaluator separately opts into ₹184, checks the alternative and completes a new checkout. That checkout counts only in the revised-budget column. Its calls and time are included. Separate tests cover the high-value challenge using an available dish.

## Local inference in the Docker service

Try “recommend something crispy under ₹350” in Bengaluru. The trace shows SmolLM2 when it ranks multiple eligible dishes. The x86-64 Docker build downloads the pinned [SmolLM2-135M-Instruct Q4_K_M GGUF](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF) ([base model](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct), Apache-2.0) and verifies its SHA-256. No user text goes to a remote inference API. The model scores a shortlist for recommendations, descriptive queries and alternatives. The planner handles explicit menu queries, constraints, clarification, MCP calls and checkout. Model ranking can misinterpret preferences. A busy model or timeout uses deterministic ranking. Local Python without TWIGGY_MODEL uses the same fallback. OLLAMA_MODEL optionally enables a separate, loopback-only tool caller for unknown terms.

## Persistent accounts

The live Render service uses a dedicated Neon PostgreSQL 16 project in Singapore. A live redeploy preserved a test account, its existing session, profile, cart and simulated order. Fresh login worked and replaying a spent confirmation failed. Accounts from an older ephemeral SQLite instance are not recovered by switching databases.

The first cold model request initially fell back to default ranking. The service now loads weights and warms the CPU kernels before accepting traffic. Free hosting may still take time to wake up.


Set DATABASE_URL in the service's private environment to a dedicated PostgreSQL database with TLS enabled. No secrets belong in Git. On boot, the service creates its tables and uses PostgreSQL for accounts, sessions, carts, confirmations and orders. A configured database failure stops startup. Without DATABASE_URL the service uses DB, a SQLite file that requires persistent disk to survive replacement. Changing the backend does not import previous SQLite records. Use a separate empty database for tests.

Run `python restart_check.py` with a disposable DATABASE_URL. A local PostgreSQL 16 run passed signup, duplicate rejection, order placement and cart edit, then verified login, session, profile, cart, tracking and spent-ticket rejection after restarting the application. Unset DATABASE_URL when running the SQLite unit tests. The headline score uses the original requests. The additional price-revision test covers a separate opt-in, never a retroactive pass.

## Vercel production deployment

Import this repository on a personal Hobby account as a Python FastAPI project. Use the root app.py entrypoint, with the included static asset build command. Set DATABASE_URL privately to a dedicated TLS PostgreSQL connection, preferably a pooled endpoint. Vercel startup refuses local SQLite because instances cannot share its state. Use a separate test database to validate a new deployment. No credentials are included. Leave TWIGGY_MODEL unset on this target. The lightweight planner remains active. The production function targets Singapore near the Neon database. Verify login, preview, MCP smoke and streaming on the public deployment before changing the submission URL. Existing browser sessions are origin-specific. Sign in again on the new host.

## Load test

Run python stress.py 100 against a fresh local disposable instance on port 8000. A local SQLite run completed 500 requests across 100 concurrent sessions. Median 168.5 ms, p95 434.0 ms. The script checks price, cart isolation and distinct confirmation IDs.

## Deploy

Docker runs one service for UI, API and MCP. Build with `docker build -t twiggy .`, then `docker run --rm -p 8000:8000 -v twiggy-data:/data twiggy`. The container honors PORT and DB. Set STEP_SECONDS to a positive integer to adjust simulation speed. render.yaml requests a single free Docker web service. Connect the public repository as a Render Blueprint, check the plan before applying, then run smoke.py against the public URL. Free ephemeral storage can reset SQLite on restarts. Configure DATABASE_URL for durable storage before relying on saved accounts. Keep one replica. Use a rate-limiting reverse proxy before high-volume exposure. The app is a competition simulator.

Dataset from the [official archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip). CSV is the runtime seed. JSON is the equivalent reference export. Both have matching typed records. See ARCHITECTURE.md for design and walkthrough notes.

## Round 2 demonstration

- **M1 and M2** — Register, set a city and restrictions, and inspect the menu. Try a closed kitchen and compare a nearby address with the city centre. The simulation uses dataset flags and coordinates.
- **M3** — Run smoke.py against the HTTPS origin. It creates separate users and exercises eight typed tools, invalid and spent quotes, cross-user access and the high-value challenge.
- **M4 and M5** — Ask “compare options under ₹400 without peanuts”, then “2”. Check the preview. Try “make it ten”. The hard limit remains active across chat, MCP and group additions. Clear the cart to reset it. A profile budget is a warning threshold. An explicit cart limit is a hard ceiling.
- **M6** — Inspect eval-results.txt and the independent seed checks in evals.py. The five strict misses are described above.
- **G1–G3** — Watch the trace, approve a small order and follow the live status. “Like my usual” suggests a related dish from another listing when available. “My usual” repeats the basket.
- **Bonus** — Try “do dosa aur ek idli 850 ke andar”, open an invite in another browser, and try the weather and microphone controls. Speech support depends on browser permissions. Check ARCHITECTURE.md for the timed walkthrough.

### Exploring the demo
Use **Nearby** or tap a city and distance on a dish. Each kitchen shows cuisine, rating, listed hours, opening status, price range and top dishes. **Map** opens the synthetic dataset coordinates in Google Maps. Distances are straight-line estimates from the city centre or supplied delivery coordinates. No verified street addresses are available. **How to order** has six interactive steps with icons.

**Offers** are optional demo discounts created for this project. Enable them in the cart for ₹20 off ₹299 or ₹50 off ₹599. Only the highest eligible discount applies. Changing an offer requires a fresh preview. Budget and ₹2,000 checks use the subtotal before savings.

## Responsiveness and limits

The web client uses one data request on startup (POST /api/start for a fresh guest or GET /api/home with a bearer token). The static page can be cached separately. Private data is never shared through the CDN. The input accepts drafts while the request runs. Repeated menu reads use a short in-memory cache. Open tabs in the same browser signal cart changes and fetch the latest server state. Hidden tabs reconcile when visible.

Try “one more”, “ek kam”, “double it”, “cart dikhao” and “kitna time lagega”. Relative edits require one unambiguous cart item. They still require a new preview and explicit checkout confirmation.

Local stress timings measure SQLite on one machine, not hosted capacity. The server limits request sizes, password hashing concurrency and per-worker bursts. Configure shared edge limits for a fleet. Free hosting can still have cold starts.

## Hosted search and availability audit

The hosted agent combines a small TF-IDF nearest-neighbour model with explicit commerce logic. It learns document frequencies from deduplicated menu names and independently written English and Hinglish examples. Try “steamed fluffy cakes under 450 without peanuts”, “ghar jaisa kuch khana” or “give me a few choices for dinner”. Inferred dishes require approval before adding. No hosted generative LLM or paid inference API is involved.

The five exact misses each have zero matching items in the filtered inventory. The evaluator records this separately without changing any score. Case 34 only checks out after a new budget is explicitly authorised. The original 40 tasks still score 35 exact and 39 with approved substitutions.

The Vercel build copies only the public interface and five images to public/. Private API data stays behind authentication. Existing PostgreSQL schemas use a single startup metadata check. Cold starts remain possible for dynamic requests. For a bounded read check on the operator's demo, live_check.py uses five new synthetic sessions, 100 reads and a maximum of ten in flight. Run only with deployment-owner permission. Use stress.py for heavier isolated testing.
