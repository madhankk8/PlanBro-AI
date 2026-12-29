import os
import re
import sqlite3
import json
from datetime import date, timedelta
from uuid import uuid4

import streamlit as st
from dotenv import load_dotenv
from langgraph.types import Command

from settings import today
from agent import build, model, turn
from locations import resolve, ATLANTA
from planner import CARDS, inventory, quote, audit, archive, delete_saved

load_dotenv()
st.set_page_config(page_title="PlanBro AI", page_icon="🧭")
ss = st.session_state
title, reset = st.columns([4, 1])
title.title("PlanBro AI")


def restart(profile=None):
    ss.pop("removal", None)
    ss.pop("graph", None)
    ss.restored = profile
    st.rerun()


if reset.button("New chat"):
    restart()
st.caption("USA   /   USD   •   Sample trips, prices and reward rules. No bookings.")
ready = all(os.getenv(key) for key in ("OPENROUTER_MODEL", "OPENROUTER_API_KEY"))
if ready and "graph" not in ss:
    ss.graph = build(model())
    ss.cfg = {"configurable": {"thread_id": str(uuid4())}}
snap = ss.graph.get_state(ss.cfg) if ready else None
state = snap.values if ready else {}
pending = bool(ready and snap.interrupts)
saved = archive("plans.sqlite") if os.path.exists("plans.sqlite") else []

defaults = dict(
    origin=ATLANTA,
    date=str(today() + timedelta(days=2)),
    budget=25000,
    people=2,
    drive=150,
    duration="Either",
    indoor=False,
    committed=0,
    cards=list(CARDS),
    cap=20000,
    use_points=True,
    points=0,
    change=0,
)
profile = state.get("profile", defaults | (ss.get("restored") or {}))
known = state.get("known", list(profile) if ss.get("restored") else [])


def preferences(p):
    fields = [f"From {p['origin']}"] if "origin" in known else []
    if "date" in known:
        fields.append(p["date"])
    if "people" in known:
        fields.append(f"{p['people']} traveler" + ("s" if p["people"] != 1 else ""))
    if "budget" in known:
        fields.append(f"${p['budget']//100:,} each")
    if "duration" in known:
        fields.append(p["duration"])
    if p.get("area") == "Away":
        fields.append("Outside starting city")
    if p.get("area") == "Local":
        fields.append("Local only")
    if p.get("destination"):
        fields.append(p["destination"])
    if p.get("diet"):
        fields.append(p["diet"])
    st.caption(" · ".join(fields))
    with st.expander("Trip preferences & demo wallet"):
        st.text(
            f"{p['drive']} min max each way · "
            + ("Indoor only" if p["indoor"] else "Indoor or outdoor")
        )
        st.text(
            f"Already paid ${p['committed']//100:,} · Hotel price shift {p['change']:+} USD"
        )
        st.text(
            f"{p['points']:,} hotel points · "
            + ("Redemption allowed" if p["use_points"] else "Cash only")
        )
        st.text("Cards · " + (", ".join(p["cards"]) or "None"))
        st.text(f"Bonus cap per card · ${p['cap']//100:,}")
        st.caption("Everyday 1% · Road 4% gas · Table 3% food · Stay 5% room")
        st.write(
            "Tell me what to change in chat. Try “Indoor only, under two hours away”, “I already paid 20 dollars”, “Use only Road and Table cards” or “I have 15,000 hotel points”."
        )
        st.caption(
            "You can also change the bonus cap, request cash only or simulate a hotel price shift of −30, 0 or +60 dollars."
        )


def show(plan):
    st.subheader(plan["city"] + " · " + plan["total"] + " per person")
    if "group_cost" in plan:
        st.text(
            f"Group trip expenses {plan['group_cost']} before personal commitments · Your limit {plan['budget']}"
        )
    travelers = "1 traveler" if plan["people"] == 1 else f"{plan['people']} travelers"
    st.caption(f"{plan['date']} · {travelers} · {plan['minutes']} min each way")
    st.caption(
        "From "
        + plan.get("origin", ATLANTA)
        + " · Estimated drive only. Verify the route before traveling."
    )
    if plan.get("points_used"):
        a, b, c = st.columns(3)
        a.metric("Cash only", plan["cash_price"])
        b.metric("With 15,000 pts", plan["total"])
        c.metric("Cash saved", plan["cash_saved"])
        st.caption(
            "Same trip before cashback. This comparison excludes the value of the points."
        )
    if len(plan.get("comparison", [])) > 1:
        with st.expander("Compare eligible options"):
            st.dataframe(
                [
                    {
                        "Destination": row["city"],
                        "Drive (min)": row["minutes"],
                        "Cash only": row["cash"],
                        "Points": row["points"],
                        "You pay": row["total"],
                        "Left": row["remaining"],
                    }
                    for row in plan["comparison"]
                ],
                hide_index=True,
            )
            st.caption(
                "Per person, sorted by cash due. Try “Switch to Olympia” or “Show all destinations”."
            )
    if plan.get("stops"):
        st.markdown("#### Suggested itinerary")
        st.caption(
            "Map links open searches. Check venue hours, availability and prices. The sample budget uses separate estimates."
        )
        last = None
        for stop in plan["stops"]:
            if stop["date"] != last:
                last = stop["date"]
                st.markdown(date.fromisoformat(last).strftime("**%A, %B %d**"))
            st.markdown(
                f"**{stop['time']}** · {stop['label']} · [{stop['place']}]({stop['map_url']})"
            )
            if stop["tip"]:
                st.caption(stop["tip"])
        if any(stop["source"] == "model" for stop in plan["stops"]):
            st.caption(
                "Includes unverified AI venue suggestions. Confirm the location on the map."
            )
        st.markdown("#### Estimated costs per person")
    else:
        st.write(plan["route"])
    if plan["price_change"] != "$0.00":
        st.caption("Your price change vs base · " + plan["price_change"])
    st.text("\n".join(plan["breakdown"]))
    st.text(f"Already paid {plan['committed']} · Left {plan['remaining']}")
    st.caption(f"Estimated cashback {plan['cashback']} · {plan['award']}")


chat, lab, book = st.tabs(["Plan with me", "Cost & rewards", "Saved trips"])
with lab:
    st.caption("Offline calculator · separate from your chat")
    with st.expander("Calculator inputs"):

        def number(label, key, value, lo=0, hi=10000):
            return st.number_input(label, lo, hi, value, key=key)

        p = dict(
            date=str(
                st.date_input(
                    "Departure",
                    date.today() + timedelta(days=2),
                    key="date",
                )
            ),
            budget=100 * number("Budget per person ($)", "budget", 250),
            people=number("Travelers including you", "people", 2, 1, 4),
            drive=number("Max drive each way (min)", "drive", 150, 0, 360),
            duration=st.selectbox(
                "Length",
                ["Either", "Day", "Overnight"],
                key="duration",
            ),
            indoor=st.checkbox("Indoor only", key="indoor"),
            committed=100 * number("Other costs already paid ($)", "committed", 0),
        )
        st.caption(
            "Budget includes commitments. Cashback is separate. One vehicle and room shared equally."
        )

    with st.expander("Demo wallet", icon=":material/wallet:"):
        st.caption(
            "Everyday 1% • Road 4% gas • Table 3% food • Stay 5% room. Base rate 1%."
        )
        p.update(
            cards=st.multiselect(
                "Cards", list(CARDS), default=list(CARDS), key="cards"
            ),
            cap=100 * number("Remaining bonus cap per card ($)", "cap", 200),
            use_points=st.checkbox(
                "Consider point redemptions",
                value=True,
                key="use_points",
            ),
            points=number("Available hotel points", "points", 0, 0, 500000),
        )
    with st.expander("Price simulation", icon=":material/trending_up:"):
        p["change"] = st.selectbox(
            "Simulated hotel price shift ($)",
            [0, 60, -30],
            key="change",
        )

    start = st.text_input("Calculator starting city or ZIP", profile["origin"])
    try:
        p["origin"] = resolve(start)
        trips = inventory(p)
        code = st.selectbox(
            "Sample trip", list(trips), format_func=lambda k: k + " · " + trips[k][0]
        )
        redeem = st.checkbox("Use 15,000 hotel points + $15 (solo overnight)")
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
        st.info("Select a demo card in Demo wallet.")


def request_removal(action, records):
    ss.removal = (action, records)


def cancel_removal():
    ss.pop("removal", None)


def confirm_removal():
    action, records = ss.pop("removal")
    try:
        if records or os.path.exists("plans.sqlite"):
            delete_saved("plans.sqlite", records, all_trips=action != "delete")
    except ValueError as error:
        ss.removal_error = str(error)
        return
    except sqlite3.Error:
        ss.removal_error = (
            "Couldn't update saved trips. Check the database and try again."
        )
        return
    if action == "reset":
        ss.clear()
    ss.notice = {
        "reset": "PlanBro reset. Your chat and saved trips are clear.",
        "clear": "All saved trips deleted.",
        "delete": "Saved trip deleted.",
    }[action]


def confirmation():
    action, records = ss.removal
    if action == "delete":
        plan = records[0]["plan"]
        message = f"Delete {plan['city']} on {plan['date']} ({plan['total']} per person) and its saved settings?"
        label = "Delete trip"
    else:
        message = f"Delete all {len(records)} saved trips and their settings from this installation?"
        label = "Delete all trips"
        if action == "reset":
            message += " This also clears this session’s chat, unsaved draft, preferences, calculator and demo wallet settings."
            label = "Confirm reset"
        else:
            message += " Your current chat and preferences will stay."
    with st.container(border=True):
        st.warning(message + " This cannot be undone.")
        cancel, confirm = st.columns(2)
        cancel.button("Cancel", on_click=cancel_removal)
        confirm.button(label, type="primary", on_click=confirm_removal)


with book:
    if "notice" in ss:
        st.success(ss.pop("notice"))
    if "removal_error" in ss:
        st.error(ss.pop("removal_error"))
    reviewing = "removal" in ss
    target_id = None
    if reviewing and ss.removal[0] == "delete":
        target_id = ss.removal[1][0]["id"]
    if not saved:
        st.caption("Approved trips appear here.")
    else:
        st.caption(f"{len(saved)} saved · Newest first")
    for item in saved:
        i = item["id"]
        plan = item["plan"]
        details, remove = st.columns([4, 1])
        remove.button(
            "Delete",
            icon=":material/delete:",
            key=f"delete{i}",
            disabled=reviewing,
            on_click=request_removal,
            args=("delete", [item]),
        )
        with details.expander(f"{plan['city']} · {plan['date']} · {plan['total']}"):
            show(plan)
            if st.button(
                "Start new chat with these settings",
                key=f"restore{i}",
                disabled=pending or reviewing,
            ):
                restart(item["profile"])
            st.download_button(
                "Download plan",
                json.dumps(plan, indent=2),
                "trip.json",
                key=f"download{i}",
            )
        if target_id == i:
            confirmation()
    st.divider()
    clear, full = st.columns(2)
    clear.button(
        "Clear all saved trips",
        disabled=reviewing or not saved,
        on_click=request_removal,
        args=("clear", saved),
    )
    full.button(
        "Reset everything",
        disabled=reviewing,
        on_click=request_removal,
        args=("reset", saved),
    )
    if reviewing and not any(item["id"] == target_id for item in saved):
        confirmation()
    st.caption(
        "Reset also clears this chat and restores calculator and demo wallet defaults. Your API key and downloaded files stay untouched."
    )
with chat:
    if not state:
        st.chat_message("assistant").write(
            "I've loaded your saved preferences. What would you like to change?"
            if ss.get("restored")
            else "Hey, where are you starting from? Share a U.S. city or ZIP. Tell me what sounds fun and I’ll ask about the rest."
        )
        st.caption(
            "Try “Surprise me this weekend” or “Plan an overnight trip from Seattle, WA for two this weekend under $250 each.”"
        )
    preferences(profile)
    if not ready:
        st.info(
            "Chat requires OPENROUTER_API_KEY and OPENROUTER_MODEL. Try Cost & rewards without a key."
        )
        st.stop()
    for m in state.get("messages", []):
        if m.type in ("human", "ai") and m.content:
            if m.type == "human":
                st.chat_message("user").text(m.content)
            else:
                st.chat_message("assistant").markdown(m.content.replace("$", r"\$"))
        if m.type == "tool":
            data = json.loads(m.content)
            if isinstance(data, dict) and "decision" in data:
                st.text(data["decision"] + " · " + data["plan"]["city"])
    if state:
        with st.expander("Activity · latest turn"):
            st.text("\n".join(state["events"]))
            if pending:
                st.text("Validated draft · waiting for your approval")
            st.caption(f"Reported tokens this chat · {state.get('tokens',0)}")
    action = None
    ok = st.checkbox(
        "Send synthetic chat and settings to OpenRouter. Charges may apply.",
        key="consent",
    )
    if pending:
        draft = snap.interrupts[0].value
        with st.container(border=True):
            st.chat_message("assistant").markdown(draft["reason"].replace("$", r"\$"))
            if draft.get("forecast"):
                st.caption(draft["forecast"])
            show(draft["plan"])
            st.caption(
                "Save this plan and its settings locally? No purchase or booking."
            )
            a, b = st.columns(2)
            if a.button("Approve & save", type="primary"):
                action = Command(resume=True)
            if b.button("Decline"):
                action = Command(resume=False)
        st.caption("Or type a change below to replace this draft without saving it.")
    if msg := st.chat_input(
        (
            "Revise this plan"
            if pending
            else (
                "Your answer" if state.get("asking") else "Describe your ideal outing"
            )
        ),
        disabled=not ok,
        max_chars=1200,
    ):
        if re.search(r"(?i)sk-|(?:\d[ -]?){13,}|password|api.key|@", msg):
            st.error("Remove sensitive details.")
        else:
            if pending:
                state = ss.graph.invoke(Command(resume=False), ss.cfg)
            action = turn(state, msg, profile, known=known)
    if action is not None:
        try:
            with st.spinner("Checking options…"):
                ss.graph.invoke(action, ss.cfg)
        except Exception:
            st.error("Interrupted. Check saved trips before restarting.")
        else:
            st.rerun()
