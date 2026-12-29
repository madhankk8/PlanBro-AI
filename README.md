# PlanBro AI 🧭

[Week 3 agent framework and recording guide](WEEK3.md)

A U.S. weekend planner for people tired of comparing options. In a Streamlit chat, one LangGraph agent uses seven tools to research outings, check weather, split costs, compare rewards and request approval. The Week 3 target is an approved, feasible plan in under five minutes for at least eight of ten scenarios. This target awaits live evaluation.

## Run locally with Python 3.12

```bash
git clone -b feature/planbro https://github.com/madhankk8/PlanBro-AI.git
cd PlanBro-AI
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
python -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

On Windows PowerShell activate with `.venv\Scripts\Activate.ps1`. Without credentials you can run the automated tests and manage existing snapshots under **Saved trips**. Planning and cashback questions both use **Plan with me**.

For chat, create a private copy of .env.example named .env. Set OPENROUTER_MODEL to `openai/gpt-4.1-mini` or another model supporting named tool choice and fill OPENROUTER_API_KEY with a spending-limited key in a private editor. Check provider prices first. Restart Streamlit, confirm the disclosure and type a request. Each turn may make multiple paid calls. Never share keys, account numbers, statements or personal information. Chat history and settings go to OpenRouter with data collection denial requested. Input screening is incomplete. Leave tracing disabled.

## Scope

- Start with a U.S. city or five-digit ZIP code. Try “Plan an overnight trip from Seattle this weekend for two, $250 each.” If the city matches multiple places, PlanBro asks which state you mean. Reply with the state name or abbreviation, or provide a ZIP code. The offline zipcodes directory covers postal cities across all 50 states and D.C. ZIP codes resolve to city centers. Use sample locations because chat messages may be sent to OpenRouter.
- Atlanta keeps the five original examples. Other cities get local examples plus up to two nearby towns. Alaska and Hawaii use local examples only. There is no flight search or road routing. For nearby towns, estimated road miles are straight-line miles × 1.25. Estimates assume 50 mph plus 10 minutes each way and $0.15 per mile for round-trip fuel. Check for water crossings and other route barriers. Inventory, routes, drive times, costs, hotel awards and cards are fictional. Verify actual schedules and prices independently. Only departure-day rain probability uses a live source, [Open-Meteo](https://open-meteo.com/), for a city and date.
- Describe changes directly in chat. Try “An overnight trip from Atlanta, GA this weekend for two, $250 each”, then “My friend cancelled” and “I have 15,000 hotel points”. Or start with “Surprise me.” PlanBro asks for missing details one at a time, covering starting city, date, travelers and budget per person. Review Trip preferences & demo wallet and type any corrections in chat. Review the settings before approving. A new message during review discards the unsaved draft, even if the new request fails. This weekend defaults to the upcoming Saturday at your starting location. Use whole dollars.
- One car and one room for up to four. Gas and lodging split evenly, rounded up to cents. Individual meals and activities plus unrelated commitments count toward the limit. Prices assume included fees. Cashback never reduces the budget check.
- Sample wallet assumes eligible, separately charged shares. Each bonus card covers one category with 1% beyond its remaining cap. Estimates round down to cents. A solo hotel award uses 15,000 points plus $15. The price shift simulates changing nightly prices against a fixed base.
- Local single-user prototype. Chat checkpoints live in memory. Only approved plan snapshots and settings persist in unencrypted plans.sqlite. All sessions on that installation share it. New chat clears the conversation and resets preferences. Saved trips lets you start again with a previously approved profile. No purchases, points transfers, live award search, account links or background monitoring.

[Walkthrough](ARCHITECTURE.md) · [Demo and evaluation](EVALUATION.md)


### Managing saved trips

**New chat** starts a fresh conversation and keeps saved trips. Under **Saved trips**, choose **Delete** next to one trip or **Clear all saved trips** to remove every saved plan and its settings while keeping the active chat. **Reset everything** also clears this session’s conversation, pending draft, preferences, consent and demo wallet settings.

Each deletion or reset requires confirmation. Cancel leaves the data unchanged. Deletion affects the shared local archive across sessions. Downloaded files, API credentials and other sessions’ in-memory chats remain untouched. PlanBro makes no reservations, so deleting a plan has no effect on any bookings made elsewhere.

### Exploring a draft

Chat proposals include a suggested schedule with Google Maps search links. Times are illustrative. Seattle, Tacoma, Olympia and the Atlanta examples have built-in place suggestions. The planner can suggest other venues and adapt individual stops to preferences. Try “Keep Tacoma, but suggest a vegetarian dinner.” Missing names become local map searches. AI suggestions may be inaccurate. Check hours, prices, travel times, availability and award eligibility directly. The sample budget stays independent of the named venues. Approval saves the displayed stops with your plan.

### Revising a getaway

- “Getaway” defaults to leaving the starting city. Say “Stay local” for a staycation or “Any destination” to allow both. “Switch to Olympia” selects a city from the current sample inventory. “Show all destinations” releases the city selection while keeping your local or away preference.
- Say “I'm vegetarian” or “I'm vegan” once. PlanBro remembers this for meals and brunch, including after replanning and restoring an approved trip. It offers sample vegetarian venues in selected cities and diet-specific Maps searches elsewhere. Check menus and hours yourself. Say “No dietary restrictions” to reset.
- Open **Compare eligible options** when multiple quotes fit. For a points plan, compare the same trip at its estimated cash rate and at its award rate. Savings are the cash difference before cashback and the value of points. No points are spent.

### Reading a quote

The headline amount is the traveler's share including personal commitments. Python reads explicit whole-dollar limits such as “$250 per person” or “$250 each” directly from chat. Changing the party size changes the group budget and the split costs. The personal limit stays fixed until you state a new one. Group expenses exclude those commitments and use unsplit prices. Shared amounts round up to the cent, so multiplying the rounded share may differ slightly from group expenses. Approval saves only the displayed snapshot. A cost comparison alone cannot be saved. Ask for an itinerary to open review.

Open **Activity · latest turn** to see setting changes and why each price passed or failed. Only a matching forecast for the current destination and departure date appears on the proposal. Weather for the return day remains unknown.

### If planning gets stuck

Open Activity to see why prices were excluded and whether the agent used a fallback. Planning considers only trips that pass the current hard limits. A fallback compares cash outlay, including eligible sample awards when enabled. Review the points cost and preferences before saving. If no trip fits, change a constraint in chat. To preserve points, say “Do not use my points.” To compare a single purchase, start a new chat and ask “I paid $60 for gas with Everyday. How much cashback did I miss?”
