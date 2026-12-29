# How a request becomes a saved plan

Follow “My friend cancelled” through the code.

1. In app.py change the party size to one. The next chat message calls agent.turn with the new settings and earlier conversation. It clears prior quote keys to prevent approval of stale prices.
2. START enters decide. LangChain binds six typed tools to ChatOpenAI through OpenRouter. The model sees the current limits and recent history. A normal reply ends the turn. A tool call routes to execute.
3. wallet reads the fictional profile. search lists choices. weather requests a departure-day forecast with one retry. calculate calls planner.quote for a particular ID and payment choice. compare checks missed rewards on one purchase. The model chooses the order.
4. For CHA01 two people split $58 gas and $186 lodging. With $110 individual costs each pays $232. Solo the same plan costs $354. A $250 limit now causes a validation error. execute returns this evidence via ToolMessage with the matching call ID. The model can try a closer day trip, check a room award or ask which constraint can change.
5. present accepts only a quote key created this turn. LangGraph interrupt pauses before writing. The UI displays exact Python values and a separate model rationale. Command resumes the node. Approval inserts the plan and profile into SQLite. Declining ends the turn with feedback in history. Neither action reserves anything.
6. The app displays the latest ten approved snapshots. Restore settings to reconsider a plan in another session. Earlier chats are lost when the Streamlit session ends.

## Boundaries

One agent, one tool per step, nine model decisions per turn, up to 700 generated tokens per call, 25-second SDK timeout and one provider retry. Recent context is limited to 36 messages starting at a user boundary. Large requests pause. Reported usage can omit failed requests. Tool results constrain saved plans but free text can still be wrong. Weather suitability and user preferences need human review. The app has no authentication or duplicate-write protection after a crash. Keep it private.
