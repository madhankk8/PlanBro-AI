import os
import re
import sqlite3
import json
from pathlib import Path
from ui import brand, hero, timeline, spending
from datetime import date, timedelta
from uuid import uuid4

import streamlit as st
from dotenv import load_dotenv
from langgraph.types import Command

from settings import requests_transaction, today
from agent import build, model, turn
from locations import ATLANTA
from planner import CARDS, archive, delete_saved

load_dotenv()
st.set_page_config(page_title="PlanBro AI", page_icon="🧭", layout="wide")
st.html(Path(__file__).with_name("planbro.css"))
ss = st.session_state
title, reset = st.columns([5, 1], vertical_alignment="center")
with title:
    brand()


def restart(profile=None):
    ss.pop("removal", None)
    ss.pop("prompt", None)
    ss.pop("graph", None)
    ss.restored = profile
    st.rerun()


if reset.button("New chat", icon=":material/add:"):
    restart()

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
    if fields:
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


def show(plan, forecast=None):
    st.subheader(plan["city"] + " · " + plan["total"] + " per person")
    travelers = "1 traveler" if plan["people"] == 1 else f"{plan['people']} travelers"
    departure = date.fromisoformat(plan["date"]).strftime("%b %d, %Y")
    st.caption(
        f"From {plan.get('origin',ATLANTA)} · {departure} · {travelers} · Est. {plan['minutes']} min each way"
    )
    if forecast:
        st.caption(":material/cloud: " + forecast)
    if "group_budget" in plan:
        st.text(
            f"Budget per person {plan['budget']} · Group budget {plan['group_budget']}"
        )
    elif "group_cost" in plan:
        st.text(f"Budget per person {plan['budget']}")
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
    itinerary, costs = st.columns([1.45, 1], gap="medium")
    with itinerary:
        st.markdown("#### Itinerary")
        if plan.get("stops"):
            st.html(timeline(plan["stops"]))
            st.caption(
                "Map links open searches. Check hours, menus and availability. Suggestions may be AI-generated."
            )
        else:
            st.write(plan["route"])
    with costs:
        st.markdown("#### Cost per person")
        st.html(spending(plan))
        if plan.get("group_cost") and plan["people"] > 1:
            st.caption(
                f"Group expenses {plan['group_cost']} before personal commitments"
            )
        st.text(f"Already paid {plan['committed']} · Left {plan['remaining']}")
        st.caption(f"Estimated cashback {plan['cashback']} · {plan['award']}")
        if plan["price_change"] != "$0.00":
            st.caption("Your price change vs base · " + plan["price_change"])


def fill_prompt(prompt):
    ss.prompt = prompt


chat, book = st.tabs(["Plan with me", "Saved trips"])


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
        ss.notice = "PlanBro reset. Your chat and saved trips are clear."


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
            message += " This also clears this session’s chat, unsaved draft, preferences and demo wallet settings."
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
        st.subheader("No trips found")
        st.caption("Choose Approve & save in Plan with me to keep a trip here.")
    else:
        st.subheader("1 saved trip" if len(saved) == 1 else f"{len(saved)} saved trips")
        if len(saved) > 1:
            st.caption("Newest first")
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
    st.markdown("#### Manage your data")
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
        "Reset also clears this chat and restores demo wallet defaults. Your API key and downloaded files stay untouched."
    )
with chat:
    if not state and not ss.get("restored"):
        hero()
        if ready:
            ideas = [
                (
                    "Weekend getaway",
                    "landscape",
                    "Plan an overnight getaway from Seattle this weekend for two. Pick Tacoma. Our budget is $250 per person. We love museums and vegetarian food. Check the weather and maximize cashback.",
                ),
                (
                    "Day trip",
                    "wb_sunny",
                    "Plan a day trip from Atlanta, GA this weekend for two. We have $100 each and want to drive less than two hours.",
                ),
                (
                    "Check cashback",
                    "credit_card",
                    "I paid $60 for gas with Everyday. How much cashback did I miss?",
                ),
            ]
            for col, (label, icon, prompt) in zip(st.columns(3), ideas):
                col.button(
                    label,
                    icon=f":material/{icon}:",
                    key=f"idea{icon}",
                    width="stretch",
                    on_click=fill_prompt,
                    args=(prompt,),
                )
    elif not state:
        st.info("Saved preferences loaded. What would you like to change?")
    if state or ss.get("restored"):
        preferences(profile)
    if not ready:
        st.info(
            "To start chatting, set OPENROUTER_API_KEY and OPENROUTER_MODEL in your local .env file and restart Streamlit. You can still open Saved trips."
        )
        st.stop()
    for m in state.get("messages", []):
        if m.type in ("human", "ai") and m.content:
            if m.type == "human":
                st.chat_message("user", avatar=":material/person:").text(m.content)
            else:
                st.chat_message("assistant", avatar=":material/explore:").markdown(
                    m.content.replace("$", r"\$")
                )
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
    if pending:
        draft = snap.interrupts[0].value
        with st.container(border=True, key="review"):
            st.badge("Ready for review", color="green", icon=":material/check_circle:")
            show(draft["plan"], draft.get("forecast"))
            st.markdown(draft["reason"].replace("$", r"\$"))
            st.caption(
                "Save this plan and its settings locally? No purchase or booking."
            )
            a, b = st.columns(2)
            if a.button(
                "Approve & save",
                type="primary",
                icon=":material/bookmark_add:",
                width="stretch",
            ):
                action = Command(resume=True)
            if b.button("Decline", width="stretch"):
                action = Command(resume=False)
        st.caption("Or type a change below to replace this draft without saving it.")
    ok = st.checkbox(
        "Share demo chat and settings with OpenRouter. Charges may apply.",
        key="consent",
    )
    if not ok:
        st.caption("Check the box to enable sending. Use sample details only.")
    feedback = st.empty()
    msg = st.chat_input(
        (
            "Revise this plan"
            if pending
            else (
                "Your answer" if state.get("asking") else "Describe your ideal outing"
            )
        ),
        key="prompt",
        disabled=not ok,
        max_chars=1200,
    )
    if ok and msg:
        if re.search(r"(?i)sk-|(?:\d[ -]?){13,}|password|api.key|@", msg):
            feedback.error("Remove sensitive details.")
        elif requests_transaction(msg):
            guidance = (
                "Your draft is unchanged. Choose **Approve & save** to keep a local copy."
                if pending
                else "I can help you plan a trip and compare estimated costs."
            )
            feedback.warning(
                "I can’t make bookings, charge cards, or redeem or transfer real points. "
                "No transaction took place. " + guidance
            )
        else:
            if pending:
                state = ss.graph.invoke(Command(resume=False), ss.cfg)
            action = turn(state, msg, profile, known=known)
    st.caption("U.S. trips · Sample prices and rewards · No bookings or payments")
    if action is not None:
        try:
            with st.spinner("Checking options…"):
                ss.graph.invoke(action, ss.cfg)
        except Exception:
            st.error("Interrupted. Check saved trips before restarting.")
        else:
            st.rerun()
