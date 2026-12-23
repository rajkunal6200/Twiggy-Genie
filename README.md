# Twiggy Genie

India AI Open · Round 2 · AI Engineer Build

A simulated food ordering service for MCP clients and a responsive web chat. Python 3.12, FastAPI, the official Python MCP SDK, SQLite and browser APIs. No model account, real payments or external database required.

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

Try “something spicy under ₹300”, “make it two”, “swap the dosa for something less spicy” (when the cart has dosa), “yes”, then “track order”. For the second confirmation test, add seven D0001 servings in Bengaluru with a vegetarian profile and no exclusions. “My usual” reuses the latest order when it has not been cancelled. “Ek dosa under 400” and “haan” show basic Hinglish support. Voice uses the browser's recognition and speech synthesis when available. It may use an external recognition service. Use HTTPS or localhost and allow microphone access.

## MCP client

Replace the base URL with the deployed HTTPS origin for remote use. Mint a fresh user per test:

```sh
curl -X POST http://127.0.0.1:8000/api/eval/token -H 'Content-Type: application/json' -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Response is `{"token":"..."}`. Set Streamable HTTP URL to **http://127.0.0.1:8000/mcp** with header **Authorization: Bearer YOUR_TOKEN**. Use the SDK smoke client below or a desktop MCP client supporting custom headers. The bearer expires after 24 hours. Do not commit it.

| Tool | Main inputs and behavior |
| --- | --- |
| search_restaurants | query, cuisine, veg, min_rating, max_price, max_eta, min_spice, max_spice, diet, exclude_allergens. Returns one cheapest match per open local kitchen. |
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

The unit suite passed 8 tests. The official Streamable HTTP client initialized, inspected typed schemas and exercised all eight tools. Chromium checks at 1340×850 and 390×844 covered guest ordering, quantity edits, confirmation, browsing and cart updates. To repeat those browser checks install Playwright separately with `pip install playwright`, run `python -m playwright install chromium`, then `python browser_check.py`.

Local HTTP run on the supplied 40 cases (including repeated prompts with different profiles), recorded in eval-results.txt:

| Tasks passed | Detected violations | Mean tool calls | Mean latency | Model cost |
| --- | --- | --- | --- | --- |
| 35/40 (87.5%) | 0 | 3.10 | 261.725 ms | $0 |

Latency includes chat streaming, inspection of the cart and any confirmation turns, excluding token creation. Calls count agent trace events, excluding the evaluator's inspection. The parser runs locally. Cost excludes hosting and compute. Checks cover profile/catalogue compatibility, listed allergens, budget caps, early placement, selected dish and quantity constraints, clarification, refusal and confirmation outcomes. These results do not predict hidden scores. The injection case is a name mismatch, so test_app.py separately probes the actual R007 record.

Five requests could not be fulfilled. Pune had no matching paneer biryani for case 5. Delhi and Pune lacked matching chicken biryani for 15 and 29. Mumbai and Hyderabad had no eligible dessert under ₹150 for 20 and 34. These refusals are counted as misses. Separate tests cover the high-value challenge using an available dish.

## Deploy

Docker runs one service for UI, API and MCP. Build with `docker build -t twiggy .`, then `docker run --rm -p 8000:8000 -v twiggy-data:/data twiggy`. The container honors PORT and DB. Set STEP_SECONDS to a positive integer to adjust simulation speed. render.yaml requests a single free Docker web service. Connect the public repository as a Render Blueprint, check the plan before applying, then run smoke.py against the public URL. Free ephemeral storage can reset SQLite on restarts. Use a persistent volume for durable deployments. Keep one replica. Use a rate-limiting reverse proxy before high-volume exposure. The app is a competition simulator.

Dataset from the [official archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip). CSV is the runtime seed. JSON is the equivalent reference export. Both have matching typed records. See ARCHITECTURE.md for design and walkthrough notes.
