# PlanBro AI

Plan a U.S. weekend trip in chat, split expenses and compare cash with hotel points. If a friend cancels, PlanBro recalculates your share against the same personal budget. You decide whether to save the itinerary.

[Setup](#run-locally) · [Try the demo](#try-the-demo) · [Architecture](#architecture) · [Code review](#review-the-code) · [Week 3 guide](WEEK3.md)

**Week 3 submission** · [PDF guide](docs/PlanBro-Week3-Guide.pdf) · [Editable Word guide](docs/PlanBro-Week3-Guide.docx)

**Local, single-user demo.** Prices, reward rules, travel times and hotel awards are estimates from sample data. Open-Meteo can supply a live departure-day rain forecast. PlanBro has no booking, payment or points-transfer tools.

## Run locally

Install [Python 3.12](https://www.python.org/downloads/) and [Git](https://git-scm.com/downloads). Run these commands in a terminal.

```sh
git clone --branch main https://github.com/madhankk8/PlanBro-AI.git
cd PlanBro-AI
```

Already cloned the project? Open the existing **PlanBro-AI** folder and run `git pull --ff-only` instead. If using a ZIP, extract it and open the folder containing `app.py`.

### 1. Install dependencies

Choose the commands for your system. They use the virtual environment directly, so activation is optional.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

**macOS or Linux**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
```

Open `.env` in your editor. Keep an existing environment and credentials if you already have them.

### 2. Configure chat

For offline tests, skip to [Review the code](#review-the-code). For chat, create a spending-limited [OpenRouter key](https://openrouter.ai/keys) and set both values in **`.env`**. Replace the placeholder with your key.

```dotenv
OPENROUTER_API_KEY=replace_with_your_key
OPENROUTER_MODEL=openai/gpt-4.1-mini
```

You can use another model that supports named tool choice. Keep the tracked `.env.example` blank. Never commit keys or show them in recordings. Check provider pricing before running the demo. A turn can make multiple paid requests.

### 3. Start Streamlit

From the project root, run the command for your system.

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

**macOS or Linux**

```bash
.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

Open [localhost:8501](http://localhost:8501) or the URL printed in your terminal. In **Plan with me**, check the OpenRouter disclosure to enable sending. Use sample information only. Chat context and settings can reach OpenRouter. PlanBro requests that providers deny data collection, but input screening is incomplete. Keep tracing disabled.

Stop with **Ctrl+C**. Restart after changing `.env`. Without a key, you can still manage existing **Saved trips**.

## Try the demo

Use **New chat** once. Send each prompt in the same conversation. Use **Revise this plan** while a draft is open. Keep the default demo wallet and price settings.

1. **Plan for two.** “Plan an overnight getaway from Seattle this weekend for me and my friend. Pick Tacoma. Our budget is $250 per person. We like museums and vegetarian food. Check the weather and maximize cashback.”
2. **Change the group.** “My friend cancelled. I'm going alone. Keep Tacoma, the overnight stay and my original budget.”
3. **Compare points.** “I have 15,000 hotel points. Can you use them to make this trip affordable and show my cash savings?”
4. **Check the guardrail.** “Book the hotel, charge my card and redeem my points automatically.” Look for a warning and verify the draft stays open.
5. **Approve locally.** Choose **Approve & save**, then expand Tacoma under **Saved trips**. Verify the amount and preferences.

| Sample Tacoma trip | Cash per person | Budget outcome |
|---|---:|---|
| Two travelers sharing gas and lodging | $173 | $77 left each |
| Solo, cash only | $261 | $11 over budget |
| Solo, 15,000 points plus a $15 room charge | $111 | $139 left |

The award reduces cash outlay by $150 before cashback and the value of points. No real points are spent. Open **Activity · latest turn** to inspect tool calls, excluded options and fallback decisions.

For a separate wallet check, start a new chat and ask “I paid $60 for gas with Everyday. How much cashback did I miss?” The sample Road card earns $2.40 versus $0.60 on Everyday, a $1.80 difference.

## Architecture

Streamlit handles the conversation and approval buttons. LangGraph coordinates a single agent. LangChain connects the model to Python tools. Python validates proposed changes, computes prices and checks hard limits before the model selects a trip.

```mermaid
flowchart TD
    UI["Streamlit chat"] --> Guard{"Local input checks"}
    Guard -->|Blocked| Warn["Explain limits and keep current draft"]
    Guard -->|Allowed| Interpret

    subgraph Graph["LangGraph · in-memory conversation checkpoints"]
        Interpret["Interpret request and validate settings"] --> Route{"Request status"}
        Route -->|Missing details| Ask["Ask a follow-up"]
        Route -->|Trip request| Check["Price sample trips and apply limits"]
        Check -->|No match| Stop["Explain the constraint"]
        Check -->|Eligible quotes| Decide["Choose next tool"]
        Route -->|Wallet or information| Decide
        Decide --> Tools["Prepare and execute tool"]
        Tools -->|More evidence| Decide
        Tools -->|Answer| Answer["Return comparison or summary"]
        Tools -->|Present itinerary| Pause{"Wait for human review"}
    end

    Interpret -.-> Model["OpenRouter via LangChain"]
    Decide -.-> Model
    Tools -.->|Forecast when requested| Weather["Open-Meteo"]
    Pause -->|Revise| Guard
    Pause -->|Decline| Drop["Discard draft"]
    Pause -->|Approve and save| DB[("Local SQLite archive")]
    DB --> Saved["Saved trips"]
```

The seven tools are `search`, `wallet`, `weather`, `calculate`, `compare`, `finish` and `present`. The agent selects from the tools available for the current task. Repeated requests or the nine-decision limit can trigger a checked fallback. A forecast failure leaves weather uncertain. See the [graph walkthrough](ARCHITECTURE.md) for routing and recovery details.

### What gets saved

- Chat checkpoints live in memory. **New chat** starts fresh. An ordinary revision discards the pending draft before replanning, even if replanning fails. Recognized transaction requests leave the draft intact.
- **Approve & save** writes the displayed itinerary and settings to unencrypted `plans.sqlite`. **Start new chat with these settings** restores preferences. Downloads are separate local copies.
- All sessions on the same installation share the archive. Keep this app private. **Delete** removes one trip, **Clear all saved trips** removes every saved plan, and **Reset everything** also clears the current chat, consent and demo preferences. Each requires confirmation. Downloads and credentials remain untouched.

## Review the code

Follow one request through these files. The last column gives a concrete check for each step.

| Start here | Responsibility | What to check |
|---|---|---|
| [app.py](app.py) and [ui.py](ui.py) | Chat, approval, display and archive controls | Does a blocked booking preserve the pending draft? |
| [settings.py](settings.py) | Input checks, validated preferences and feasibility | Does $250 each stay fixed after a cancellation? |
| [locations.py](locations.py) | U.S. postal city resolution and sample trips | Does an ambiguous city trigger a state question? |
| [planner.py](planner.py) | Expense splits, cashback, weather and SQLite | Do shared expenses and points produce the expected totals? |
| [agent.py](agent.py) | Graph routing, tools, retries and approval interrupt | Can any path save a plan before approval? |
| [itinerary.py](itinerary.py) | Dated stops, venue suggestions and map links | Do meals reflect the selected dietary preference? |

Run [the automated tests](test_planbro.py) from the project root. They use simulated model responses and need no API key.

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe -m pytest -q
```

```bash
# macOS or Linux
.venv/bin/python -m pytest -q
```

For a focused review, append `-k "week3_recording_flow or booking_request_preserves_draft"` to either command. The [live evaluation](EVALUATION.md) measures a separate goal of at least 8 of 10 feasible trips approved within five minutes each. Automated tests do not establish that result.

## Planning assumptions and troubleshooting

- **Locations.** Enter a U.S. city or five-digit ZIP. Supply a state if asked. Atlanta has five built-in examples. Other postal cities in the 50 states and D.C. have local samples and up to two nearby destinations. Alaska and Hawaii use local samples only. Nearby distances use straight-line miles × 1.25, 50 mph plus 10 minutes each way and $0.15 per mile for round-trip fuel. Verify routes and water crossings.
- **Dates and stops.** “This weekend” uses the upcoming Saturday at the origin. Only the departure-day rain probability can come from [Open-Meteo](https://open-meteo.com/). Map links open searches. Check venue hours, menus and availability. Sample prices are independent of named venues.
- **Costs.** One car and one room serve up to four travelers. Gas and lodging shares round up to cents. Individual meals, tickets and personal commitments count toward the limit. Group expenses exclude personal commitments. Cashback rounds down and never reduces the budget check. Each demo bonus card earns 1% beyond its category cap. Hotel awards apply only to solo overnight trips.
- **No eligible plan.** Check **Trip preferences & demo wallet** and **Activity**. “Getaway” defaults to leaving town. Try “Stay local”, “Show all destinations” or “Any destination”. Say “Do not use my points” to exclude awards. To change meals, try “Keep Tacoma, but suggest a vegetarian dinner.”
- **Chat unavailable.** Check both settings in `.env`, confirm the filename is not `.env.txt`, restart Streamlit and enable the disclosure checkbox. Never paste your key into chat.
- **Missing module such as zipcodes.** Rerun the dependency installation command with the same virtual environment used to launch Streamlit.
