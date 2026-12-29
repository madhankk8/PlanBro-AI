import os
import re
import json
from datetime import date, timedelta
from uuid import uuid4

import streamlit as st
from dotenv import load_dotenv
from langgraph.types import Command

from agent import build, model, turn
from planner import CARDS, TRIPS, quote, audit, archive

load_dotenv()
st.set_page_config(page_title="PlanBro AI", page_icon="🧭")
ss = st.session_state
st.title("PlanBro AI")
st.caption(
    "ATLANTA   /   USD   •   Sample trips, prices and reward rules. No bookings."
)
ready = all(os.getenv(key) for key in ("OPENROUTER_MODEL", "OPENROUTER_API_KEY"))
if ready and "graph" not in ss:
    ss.graph = build(model())
    ss.cfg = {"configurable": {"thread_id": str(uuid4())}}
snap = ss.graph.get_state(ss.cfg) if ready else None
state = snap.values if ready else {}
pending = bool(ready and snap.interrupts)
saved = archive("plans.sqlite") if os.path.exists("plans.sqlite") else []
with st.sidebar:
    st.header("Trip settings")
    if st.button("New chat"):
        ss.pop("graph", None)
        st.rerun()
    if saved and st.button("Restore latest saved settings", disabled=pending):
        for k, v in saved[0]["profile"].items():
            ss[k] = (
                date.fromisoformat(v)
                if k == "date"
                else v // 100 if k in ("budget", "cap", "committed") else v
            )

    def number(label, key, value, lo=0, hi=10000):
        return st.number_input(label, lo, hi, value, key=key, disabled=pending)

    p = dict(
        date=str(
            st.date_input(
                "Departure",
                date.today() + timedelta(days=2),
                key="date",
                disabled=pending,
            )
        ),
        budget=100 * number("Your total budget ($)", "budget", 250),
        people=number("People including you", "people", 2, 1, 4),
        drive=number("Max drive each way (min)", "drive", 150, 0, 360),
        duration=st.selectbox(
            "Length", ["Either", "Day", "Overnight"], key="duration", disabled=pending
        ),
        indoor=st.checkbox("Indoor only", key="indoor", disabled=pending),
        committed=100 * number("Other costs already paid ($)", "committed", 0),
    )
    p["change"] = st.selectbox(
        "Simulated hotel price shift ($)", [0, 60, -30], key="change", disabled=pending
    )
    st.subheader("Demo wallet")
    st.caption(
        "Everyday 1% • Road 4% gas • Table 3% food • Stay 5% room. Base rate 1%."
    )
    p.update(
        cards=st.multiselect(
            "Cards", list(CARDS), default=list(CARDS), key="cards", disabled=pending
        ),
        cap=100 * number("Remaining bonus cap per card ($)", "cap", 200),
        points=number("Available hotel points", "points", 0, 0, 500000),
    )
    st.caption(
        "Budget includes commitments. Cashback is separate. One vehicle and room shared equally."
    )


def show(plan):
    st.subheader(plan["city"] + " · " + plan["total"])
    st.caption(
        f"{plan['date']} · {plan['people']} travelers · {plan['minutes']} min each way"
    )
    st.write(plan["route"])
    st.caption("Your price change vs base · " + plan["price_change"])
    st.text("\n".join(plan["breakdown"]))
    st.write(f"Already paid {plan['committed']} · Left {plan['remaining']}")
    st.caption(f"Estimated cashback {plan['cashback']} · {plan['award']}")


chat, lab, book = st.tabs(["Plan with me", "Cost & rewards", "Saved trips"])
with lab:
    st.caption("Offline calculator · uses your current sidebar settings")
    code = st.selectbox(
        "Sample trip", list(TRIPS), format_func=lambda k: k + " · " + TRIPS[k][0]
    )
    redeem = st.checkbox("Use 15,000 hotel points + $15 (solo overnight)")
    try:
        show(quote(code, p, redeem))
    except ValueError as e:
        st.warning(str(e))
    st.divider()
    st.subheader("Missed rewards")
    if p["cards"]:
        cat = st.selectbox("Category", ["gas", "food", "room", "ticket"])
        dollars = st.number_input("Purchase ($)", 0.0, 10000.0, 60.0)
        card = st.selectbox("Paid with", p["cards"])
        st.info(audit(cat, dollars, card, p))
    else:
        st.info("Select a demo card in the sidebar.")
with book:
    if not saved:
        st.caption("Approved trips appear here.")
    for i, item in enumerate(saved):
        with st.expander(item["plan"]["city"] + " · " + item["plan"]["date"]):
            show(item["plan"])
            st.download_button(
                "Download plan",
                json.dumps(item["plan"], indent=2),
                "trip.json",
                key=f"download{i}",
            )
with chat:
    st.subheader("Where should we go?")
    st.caption(
        "Try “Surprise me with an overnight trip. Compare cash and points.” Set hard limits in the sidebar."
    )
    if not ready:
        st.info(
            "Chat requires OPENROUTER_API_KEY and OPENROUTER_MODEL. Try Cost & rewards without a key."
        )
        st.stop()
    for m in state.get("messages", []):
        if m.type in ("human", "ai") and m.content:
            st.chat_message("user" if m.type == "human" else "assistant").text(
                m.content
            )
        if m.type == "tool":
            data = json.loads(m.content)
            if isinstance(data, dict) and "decision" in data:
                st.text(data["decision"] + " · " + data["plan"]["city"])
    if state:
        with st.expander("Activity · latest turn"):
            st.text("\n".join(state["events"]))
            st.caption(f"Reported tokens this chat · {state.get('tokens',0)}")
    action = None
    if pending:
        draft = snap.interrupts[0].value
        with st.container(border=True):
            show(draft["plan"])
            st.text(draft["reason"])
            st.caption(
                "Save this plan and its settings locally? No purchase or booking."
            )
            a, b = st.columns(2)
            if a.button("Approve & save", type="primary"):
                action = Command(resume=True)
            if b.button("Decline"):
                action = Command(resume=False)
    else:
        ok = st.checkbox(
            "Send synthetic chat and settings to OpenRouter. Charges may apply."
        )
        if msg := st.chat_input(
            "Describe your ideal outing", disabled=not ok, max_chars=1200
        ):
            if re.search(r"(?i)sk-|(?:\d[ -]?){13,}|password|api.key|@", msg):
                st.error("Remove sensitive details.")
            else:
                action = turn(state, msg, p)
    if action is not None:
        try:
            with st.spinner("Checking options…"):
                ss.graph.invoke(action, ss.cfg)
        except Exception:
            st.error("Interrupted. Check saved trips before restarting.")
        else:
            st.rerun()
