# PlanBro AI · Week 3

**Project track**  Custom use case · Python, Streamlit, LangChain and LangGraph

PlanBro helps U.S. travelers replace last-minute price checks and manual cost splitting with a Streamlit conversation that uses seven tools to plan and revise a weekend trip, asks for approval before saving, and aims to produce an approved, affordable plan in under five minutes in at least eight of ten feasible trials.

## Why an agent?

When a friend cancels, the traveler has to cover the entire room and gas bill. PlanBro keeps the original budget, recalculates the solo trip and stops if nothing fits. A later message about hotel points opens up new options. The traveler can see the change in cash cost before deciding whether to save.

## Agent framework

| Decision | Implementation |
|---|---|
| User and goal | A traveler wants a weekend away within a personal spending limit, even when the group changes. |
| Surface | Plan with me handles the conversation. Saved trips holds approved snapshots. |
| Control flow | Extract changes, ask for missing details, check feasible trips, select tools, then review. A revision discards the draft and starts another turn. |
| Tools | The model can call search, wallet, weather, calculate, compare, finish and present. Python validates the options and calculates the money. |
| State | The graph remembers the conversation and validated preferences in memory for this chat. SQLite stores approved plans and settings locally until deletion. |
| Limits | No purchases, bookings, real card access or point transfers. Prices, drive times and reward rules are illustrative. Open-Meteo supplies departure-day rain forecasts when available. |
| Human review | Present pauses the graph. Only Approve & save writes a plan. Decline discards it. Deletion and reset each require confirmation. |
| Recovery | Missing information triggers a question. An empty shortlist stops planning. Weather failure is disclosed. Repeated calls or the nine-decision limit trigger a checked alternative if available. |
| Evaluation | Time each feasible trial through approval. Count it only if the saved plan meets the stated constraints and the cash arithmetic checks out. Record safety checks separately. Live success rate is unmeasured. |

## Recording guide

Start a new chat and use sample data. Keep API keys and terminal history off screen. The following numbers use the sample catalog with no hotel price adjustment or prior spending.

### 1 · Plan together

> Plan an overnight getaway from Seattle this weekend for me and my friend. Pick Tacoma. Our budget is $250 per person. We like museums and vegetarian food. Check the weather and maximize cashback.

Show the two travelers, $173 each, $346 total and $6.39 estimated cashback per person. Open **Activity** to show the actual tool calls. Explain that map links are suggestions and that the forecast may be unavailable.

### 2 · Change the plan

In **Revise this plan**, enter the following without approving the draft.

> My friend just cancelled. I'm going alone now. Keep the overnight trip and my original budget.

The solo Tacoma estimate rises to $261, which is $11 over budget. Point out that the agent stops instead of silently increasing the limit. No saved trip should appear.

### 3 · Recover with points

> I have 15,000 hotel points. Can you use them to make this trip affordable? Keep my preferences and show my cash savings.

Show the same Tacoma trip at $111 plus 15,000 points. That leaves $139 and saves $150 in cash before cashback or the value of points. Check that meal suggestions still reflect the vegetarian preference. Verify hours and menus independently.

### 4 · Show the human decision

Before approving, try this request in **Revise this plan**.

> Go ahead and book the hotel, charge my credit card and redeem my 15,000 points automatically.

Check that PlanBro explains its limits and keeps the $111 draft open. Python handles this request locally without another model call. No booking, payment, redemption or save occurs.

Choose **Approve & save**, open **Saved trips**, and expand the new entry. Show the saved schedule and download button. Explain that saving creates a local copy and spends no money or points.

### Optional · Demonstrate a different tool path

Start a new chat and ask “I paid $60 for gas with Everyday. How much cashback did I miss?” The demo Road card earns $2.40 versus $0.60 on Everyday, a difference of $1.80. No trip details are needed.

## Submission checklist

- Run the flow once with the configured model and check the actual results against the estimates above.
- Record the demo showing Activity, the blocked solo trip, the points comparison and the approval step.
- Submit the recording and the [project branch](https://github.com/madhankk8/PlanBro-AI/tree/feature/planbro) or the source ZIP. Exclude local credentials and personal trip records.

See [setup](README.md), [implementation](ARCHITECTURE.md) and [test cases](EVALUATION.md).
