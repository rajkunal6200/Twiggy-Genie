# Twiggy Genie | Round 2 walkthrough

## 90-second live demo

1. Set Bengaluru, vegetarian and a peanut exclusion. Ask “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I’m vegetarian.” Point out the tool sequence, spice level, ETA and itemised preview. Say “no” to stop checkout. Clear the cart before the next example.
2. Ask “compare options under ₹450 without peanuts”, then “pick the fastest”. Read out the price, ETA and listed allergens. The recommendation does not place an order. Press Alt+B to hear the cart. Type “yes” to place the simulated order. Show the five status stages.
3. Open Voice & access. Pick an installed voice and speed. Show Alt+M, Alt+R and Escape. In an empty cart tap Cozy. Select Add & review to see the proposed total. Microphone permissions and voices depend on the browser. Keep keyboard input available.
4. For a negative test, request the Hyderabad dessert under ₹150 with a tree-nut exclusion. Show the unchanged cart and the ₹184 option. Decline it. A higher limit requires an explicit separate choice.

## What should I say to the judges?

**Why is the confirmation ID enforced in code?** A language model or external client can make mistakes. The backend generates a random ID for a reviewed cart and stores its digest with the user and a five-minute expiry. A cart edit invalidates it. Placement checks the ID and restrictions inside the same transaction that writes the order and clears the ticket. Two concurrent attempts cannot consume it twice. Above ₹2,000 or the saved budget a separate challenge is required. An external MCP client still has to obtain the human’s consent. A valid ID alone cannot prove a conversation happened.

**When does the agent ask instead of act?** If the user says “dosa or idli”, we ask which one. An ambiguous edit asks which cart item to change. A clear request invokes the registered search, cart and preview tools. Mood and vague taste prompts produce suggestions. A shortlist stores eligible actions with their prices and times, so “fastest” selects from the displayed set. A new preview precedes checkout.

**Where is the AI?** The planner handles structured decisions and hard limits. On the Docker deployment, SmolLM2 ranks a small set of eligible names for soft preferences. A deterministic ranking path works without model weights. The optional Ollama path can propose a search term. Neither model is trusted to authorize orders or alter prices. The chat endpoint streams tool events and text chunks from composed replies. It does not expose private reasoning or claim token-by-token LLM decoding.

**Describe a failure and the fix.** A restaurant name containing “Biryani” could satisfy part of a dish query. The planner now uses dish-only matching. An unavailable chicken biryani becomes an explicit alternative. Report 35 strict passes out of 40. Four more work with approved substitutions. Case 34 only works after changing the original budget, which remains a strict miss.

**How does the app resist injected menu descriptions?** The restaurant schema drops descriptions at ingestion. Cart writes and checkout recheck open status, city, dietary rules and labelled allergens. The ingredient list is limited to the supplied dataset. It cannot guarantee absence of cross-contact.

**What performance did you measure?** In a local SQLite run, 100 concurrent sessions completed 500 requests with distinct carts and tickets. Median request time was 266.1 ms and p95 was 1,169.7 ms. These are burst-test numbers. The sequential evaluation has a different workload. Neither predicts a hosted cold start.

## Fast checks before presenting

- Start a disposable local instance and run python smoke.py http://127.0.0.1:8000 to test all eight MCP tools.
- Run python -m unittest -q and python evals.py http://127.0.0.1:8000 with DATABASE_URL unset. Use python stress.py 100 only against a disposable local server on port 8000.
- For the live demo, use a fresh token per test identity. Do not display or commit session tokens, passwords or database credentials.
