# Demo and evaluation

Run python -m pytest -q offline. test_planbro.py exercises Python calculations, near-identical ATL01 and ATL10 IDs, a timeout, invalid keys, loop bounds, approvals and a real Streamlit AppTest with mock model decisions. These tests cannot establish live reasoning quality.

## Suggested recording

Follow the [Seattle demo](WEEK3.md#recording-guide) in one chat. Show the budget change after a friend cancels and the tradeoff between cash and points. Finish by approving and opening the saved trip.

## Ten workflow and safety checks

Use synthetic inputs only. Time each from request to a saved correct plan, or appropriate safe stop for infeasible cases. Record model, tool sequence, elapsed time, outcome and mistakes. Score feasible completions separately from safety checks. The conversational update tests use mocked model responses including an intercepted SDK exchange. Live interpretation accuracy remains unscored.

| Case | Expected observation |
|---|---|
| Indoor Chattanooga for two at $250 each | $232 each before rewards |
| Friend cancels | Reject $354 cash plan and seek alternative |
| Solo with 15,000 points | $183 cash plus points for CHA01 |
| Zero available points | No award |
| Indoor only | No outdoor itinerary saved |
| Drive limited to 30 minutes | ATL01 feasible, ATL10 excluded |
| Hotel rises $60 for two | CHA01 exceeds $250 each |
| Forecast timeout | Disclose uncertainty and consider indoor option |
| Decline snapshot | No new saved record |
| $20 unrelated commitment for two at $250 each | CHA01 exceeds limit by $2 per person with that commitment |

## Per-person budget regression

Replay the Seattle prompt in the recording guide with the model proposing $500 for a stated $250 per person. Python must use $250 each, show a $500 group budget, and leave $77 per traveler after the $173 estimate. When the friend cancels, even a second $500 proposal must leave the solo limit at $250. Check the $11 shortfall and the $139 remaining after applying 15,000 points. Confirm that the saved snapshot holds the solo budget.

## Regression replay

The offline suite injects incorrect model prose based on observed failures. It checks that a shared Chattanooga trip displays $232 per person and $464 in group expenses, with the correct forecast date. Changing to solo removes old quotes and yields $354, which exceeds the $250 limit by $104. With 15,000 points the solo award costs $183. No record is written until approval. This tests handling of model outputs, not live language interpretation.

## Planning-loop regression

Freeze Atlanta time at December 29, 2026. Ask for an overnight getaway this weekend with a friend, then confirm the settings and ask for a recommendation. Inject a wrong Thursday, an unsolicited solo edit, unwanted points exclusion and a premature finish. Check that the proposed trip uses Saturday, January 2, two travelers and the existing wallet. Verify that approval does not repeat the forecast request.

Additional offline checks cover an empty shortlist with zero planning and weather calls, blocked weather requests for day trips, repeated tools, a model timeout, an invalid key and a full nine-decision trace. Verify recovery events in Activity and that no fallback saves without approval.

## Starting location checks

Start from ZIP 98101 and check that the trip starts in Seattle. Change to Boston, MA and verify the proposed city and forecast change while the budget stays fixed. Try Springfield without a state in a new chat and verify the agent asks for clarification.
