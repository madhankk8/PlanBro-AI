from datetime import date
from unittest.mock import MagicMock

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.types import Command
from streamlit.testing.v1 import AppTest

from agent import build, turn
from planner import CARDS, quote, audit, archive, forecast

P = dict(
    date=str(date.today()),
    people=2,
    drive=150,
    indoor=False,
    duration="Either",
    budget=25000,
    committed=0,
    cards=list(CARDS),
    cap=20000,
    points=0,
)
CFG = {"configurable": {"thread_id": "demo"}}


def call(name, **args):
    return AIMessage("", tool_calls=[dict(name=name, args=args, id="call_" + name)])


def fake(*steps, patches=None):
    llm = MagicMock()
    parser, planner = MagicMock(), MagicMock()
    if patches is None:
        parser.invoke.return_value = call("TripChanges")
    else:
        parser.invoke.side_effect = [call("TripChanges", **p) for p in patches]
    planner.invoke.side_effect = steps
    llm.bind_tools.side_effect = lambda tools, **kw: (
        parser if kw.get("tool_choice") == "TripChanges" else planner
    )
    llm.planner = planner
    return llm


@pytest.mark.parametrize(
    "changes",
    [
        dict(people=1),
        dict(budget=23199),
        dict(committed=2000),
        dict(drive=120),
        dict(duration="Day"),
    ],
)
def test_limits(changes):
    with pytest.raises(ValueError):
        quote("CHA01", P | changes)


def test_budget():
    q = quote("CHA01", P)
    assert q["total"] == "$232.00" and q["cashback"] == "$8.21"
    assert quote("ATL01", P)["total"] != quote("ATL10", P)["total"]


def test_award():
    with pytest.raises(ValueError):
        quote("CHA01", P | dict(people=1), True)
    assert quote("CHA01", P | dict(people=1, points=15000), True)["total"] == "$183.00"


def test_rewards():
    assert "$1.80" in audit("gas", 60, "Everyday", P)
    assert "$0.00" in audit("gas", 60, "Everyday", P | dict(cap=0))


def test_weather(monkeypatch):
    get = MagicMock(side_effect=httpx.TimeoutException("offline"))
    monkeypatch.setattr(httpx, "get", get)
    assert "unavailable" in forecast("HEL01", P["date"])
    assert get.call_count == 2


@pytest.mark.parametrize("accept", [True, False])
def test_flow(tmp_path, accept):
    path = tmp_path / "test.db"
    llm = fake(
        call("search"),
        call("calculate", code="CHA01"),
        call("present", key="CHA01-cash", reason="Indoor"),
        call("calculate", code="CHA01"),
        call("calculate", code="ATL01"),
        call("present", key="ATL01-cash", reason="Closer"),
    )
    g = build(llm, path)
    g.invoke(turn({}, "Surprise me", P), CFG)
    assert g.get_state(CFG).interrupts and not path.exists()
    s = g.invoke(Command(resume=False), CFG)
    assert not path.exists()
    g.invoke(turn(s, "Friend cancelled", P | dict(people=1)), CFG)
    snapshot = g.get_state(CFG)
    assert "Over budget" in str(snapshot.values["events"])
    assert snapshot.interrupts[0].value["plan"]["code"] == "ATL01"
    g.invoke(Command(resume=accept), CFG)
    assert bool(archive(path)) == accept


def test_invalid_key(tmp_path):
    g = build(
        fake(call("present", key="invented", reason="test"), AIMessage("Retry")),
        tmp_path / "db",
    )
    s = g.invoke(turn({}, "Help", P), CFG)
    assert "present failed" in str(s["events"])
    draft = g.get_state(CFG).interrupts[0].value
    assert draft["plan"]["code"] in {"ATL01", "ATL10", "HEL01", "CHA01", "BLU01"}
    assert (
        s["fallback"]
        and "fallback" not in draft["reason"]
        and not (tmp_path / "db").exists()
    )


def test_app(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "mock")
    monkeypatch.setenv("OPENROUTER_MODEL", "mock")
    llm = fake(
        call("calculate", code="ATL01"),
        call("present", key="ATL01-cash", reason="Close"),
        patches=[dict(origin="Atlanta, GA", people=2, budget=250, date="weekend")],
    )
    monkeypatch.setattr("agent.model", lambda: llm)
    from pathlib import Path

    a = AppTest.from_file(
        str(Path(__file__).with_name("app.py")), default_timeout=15
    ).run()
    next(c for c in a.checkbox if "OpenRouter" in c.label).check().run()
    a.chat_input[0].set_value(
        "Surprise me from Atlanta, GA this weekend for two, $250 each"
    ).run()
    next(b for b in a.button if "Approve" in b.label).click().run()
    assert not a.exception and archive("plans.sqlite")[0]["plan"]["city"] == "Atlanta"


def test_delay():
    assert quote("CHA01", P | dict(change=-30))["price_change"] == "$-15.00"
    with pytest.raises(ValueError):
        quote("CHA01", P | dict(change=60))


def test_repeat_guard(tmp_path):
    g = build(fake(*[call("wallet") for _ in range(12)]), tmp_path / "db")
    s = g.invoke(turn({}, "Help", P), CFG)
    assert s["events"].count("wallet · completed") == 1
    assert "Repeated tool request" in s["events"][-1]
    assert g.get_state(CFG).interrupts and not (tmp_path / "db").exists()


def test_chat_replans_without_sidebar(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "mock")
    monkeypatch.setenv("OPENROUTER_MODEL", "mock")
    llm = fake(
        call("calculate", code="CHA01"),
        call("present", key="CHA01-cash", reason="Shared room"),
        call("calculate", code="BLU01", redeem=True),
        call("present", key="BLU01-award", reason="This fits with your points."),
        patches=[
            dict(origin="Atlanta, GA", duration="Overnight", date="weekend"),
            dict(people=1),
            dict(points=15000, budget=200),
        ],
    )
    monkeypatch.setattr("agent.model", lambda: llm)
    a = AppTest.from_file(
        str(Path(__file__).with_name("app.py")), default_timeout=15
    ).run()
    a.checkbox(key="consent").check().run()
    assert not a.sidebar.button and not a.sidebar.expander
    a.chat_input[0].set_value("Overnight from Atlanta, GA this weekend").run()
    assert any("How many people" in m.value for m in a.markdown)
    a.chat_input[0].set_value("two").run()
    assert any("budget per person" in m.value for m in a.markdown)
    assert not llm.planner.invoke.called
    a.chat_input[0].set_value("$250").run()
    assert any("2 travelers · $250 each · Overnight" in c.value for c in a.caption)
    a.chat_input[0].set_value("My friend cancelled. I'll go alone").run()
    assert not (tmp_path / "plans.sqlite").exists()
    assert any("1 traveler · $250 each · Overnight" in c.value for c in a.caption)
    assert llm.planner.invoke.call_count == 2
    assert any(r"Over budget by \$104.00" in m.value for m in a.markdown)
    a.chat_input[0].set_value("I have 15,000 hotel points and $200").run()
    assert any("1 traveler · $200 each · Overnight" in c.value for c in a.caption)
    assert any("15,000 hotel points" in c.value for c in a.text)
    assert any(
        metric.label == "Cash saved" and metric.value == "$199.00"
        for metric in a.metric
    )
    assert len(a.dataframe) == 1
    evidence = llm.planner.invoke.call_args.args[0][0].content
    assert "$146.00" in evidence and "$183.00" in evidence
    next(b for b in a.button if "Approve" in b.label).click().run()
    (record,) = archive("plans.sqlite")
    assert record["profile"]["budget"] == 20000 and record["plan"]["total"] == "$146.00"
    next(b for b in a.button if b.label == "New chat").click().run()
    assert not any("$200 each" in c.value for c in a.caption)
    next(b for b in a.button if "these settings" in b.label).click().run()
    assert any("1 traveler · $200 each · Overnight" in c.value for c in a.caption)
    assert not a.exception


@pytest.mark.parametrize(
    "patch",
    [
        dict(people=0),
        dict(budget=-5),
        dict(date="bad"),
        dict(drive=500),
        dict(extra=1),
        dict(clarify=True),
    ],
)
def test_invalid_patch(tmp_path, patch):
    llm = fake(patches=[dict(points=500, **patch)])
    s = build(llm, tmp_path / "db").invoke(turn({}, "change", P), CFG)
    assert s["paused"] and s["profile"] == P
    llm.planner.invoke.assert_not_called()


def test_keep_points():
    from settings import apply, availability

    p = apply(P, dict(people=1, points=15000, use_points=False, duration="Overnight"))
    assert "excluded" in availability(p)["CHA01-award"]
    assert "Wrong duration" in availability(p)["HEL01-cash"]
    assert availability(apply(p, dict(use_points=True)))["CHA01-award"] == "$183.00"


def test_model_wire(monkeypatch, tmp_path):
    """Run real LangChain serialization with synthetic HTTP responses only."""
    import json
    from agent import model

    monkeypatch.setenv("OPENROUTER_MODEL", "mock")
    monkeypatch.setenv("OPENROUTER_API_KEY", "mock")
    requests = []
    client = model()
    transport = client.root_client._client
    import importlib

    wire = importlib.import_module(
        type(transport.build_request("GET", "https://example.com")).__module__.split(
            "."
        )[0]
    )

    def intercept(self, request, **kwargs):
        payload = json.loads(request.content)
        requests.append(payload)
        msg = {"role": "assistant", "content": "How about Blue Ridge?"}
        if len(requests) == 1:
            msg = dict(
                role="assistant",
                content=None,
                tool_calls=[
                    dict(
                        id="abc",
                        type="function",
                        function=dict(
                            name="TripChanges",
                            arguments='{"people":1,"points":15000,"duration":"Overnight"}',
                        ),
                    )
                ],
            )
        return wire.Response(
            200,
            request=request,
            json=dict(
                id="mock",
                model="mock",
                object="chat.completion",
                created=1,
                choices=[
                    dict(
                        index=0,
                        message=msg,
                        finish_reason="tool_calls" if "tool_calls" in msg else "stop",
                    )
                ],
            ),
        )

    monkeypatch.setattr(type(transport), "send", intercept)
    s = build(client, tmp_path / "db").invoke(
        turn({}, "Overnight alone with 15000 points", P), CFG
    )
    assert requests[0]["tool_choice"]["function"]["name"] == "TripChanges"
    assert "$146.00" in requests[1]["messages"][0]["content"]
    assert s["profile"]["points"] == 15000


def test_screenshot_replay(tmp_path, monkeypatch):
    import settings

    monkeypatch.setattr(settings, "today", lambda: date(2026, 12, 29))
    monkeypatch.setattr(
        "agent.forecast",
        lambda code, day: "Saturday, 2027-01-02 · maximum rain probability 41% · Open-Meteo",
    )
    llm = fake(
        call("weather", code="CHA01"),
        call("calculate", code="CHA01"),
        AIMessage("**Total Cost** $232 for both, $116 per person. Sunday rain."),
        call("calculate", code="CHA01", redeem=True),
        call("present", key="CHA01-award", reason="Wrong $232 on Sunday"),
        patches=[
            dict(date="weekend", duration="overnight", budget="250"),
            dict(clarify=True, people="1", budget="unchanged", duration="Overnight"),
            dict(people=2),
            dict(points="15,000"),
        ],
    )
    path = tmp_path / "plans.db"
    g = build(llm, path)
    g.invoke(
        turn(
            {},
            "Hey Bro, plan an overnight getaway this weekend for me and my friend. My budget is $250 per person.",
            P,
        ),
        CFG,
    )
    draft = g.get_state(CFG).interrupts[0].value
    assert draft["plan"]["total"] == "$232.00"
    assert draft["plan"]["group_cost"] == "$464.00"
    assert "$116" not in str(draft) and "Sunday" not in str(draft)
    assert "Saturday" in draft["forecast"] and "41%" in draft["forecast"]
    assert not path.exists()
    s = g.invoke(Command(resume=False), CFG)
    for msg in [
        "Bro, my friend just cancelled. I'm going alone now. I still want an overnight getaway and cannot increase my original budget. What can you do for me?",
        "Change the number of travellers to 1.",
    ]:
        s = g.invoke(turn(s, msg, s["profile"]), CFG)
        assert s["profile"]["people"] == 1 and s["profile"]["duration"] == "Overnight"
        assert s["profile"]["budget"] == 25000 and not s["quotes"]
        assert (
            "$354.00" in s["messages"][-1].text and "$104.00" in s["messages"][-1].text
        )
        assert "$232" not in s["messages"][-1].text
        assert (
            llm.planner.invoke.call_count == 3
        )  # no additional call for impossible trip
    g.invoke(turn(s, "Use my 15,000 hotel points", s["profile"]), CFG)
    revised = g.get_state(CFG).interrupts[0].value
    assert revised["plan"]["total"] == "$183.00" and not revised["forecast"]
    assert "$232" not in str(revised) and not path.exists()
    g.invoke(Command(resume=True), CFG)
    assert archive(path)[0]["plan"] == revised["plan"]


def test_stale_approval_blocked(tmp_path):
    path = tmp_path / "plan.db"
    g = build(
        fake(
            call("calculate", code="CHA01"),
            call("present", key="CHA01-cash"),
            call("present", key="CHA01-cash"),
            call("finish", topic="options"),
            patches=[dict(duration="Overnight"), dict(people=1)],
        ),
        path,
    )
    g.invoke(turn({}, "Overnight for two", P), CFG)
    s = g.invoke(Command(resume=False), CFG)
    s = g.invoke(turn(s, "Solo", s["profile"]), CFG)
    assert not path.exists() and not g.get_state(CFG).interrupts
    assert "No match" in str(s["events"]) and "people: 2 → 1" in str(s["events"])


def test_forecast_checks_calendar(monkeypatch):
    get = MagicMock()
    monkeypatch.setattr(httpx, "get", get)
    day = date.today()
    daily = {"time": ["1999-01-01"], "precipitation_probability_max": [41]}
    get.return_value.json.return_value = {"daily": daily}
    assert "unavailable" in forecast("CHA01", day.isoformat())
    daily["time"] = [day.isoformat()]
    assert day.strftime("%A") in forecast("CHA01", day.isoformat())


def test_specific_feedback(tmp_path):
    g = build(fake(patches=[dict(people=9)]), tmp_path / "db")
    s = g.invoke(turn({}, "Nine travelers", P), CFG)
    assert "1–4" in s["messages"][-1].text and s["profile"] == P


def test_group_total_excludes_personal_costs():
    q = quote("CHA01", P | dict(people=3, committed=1000))
    assert q["group_cost"] == "$574.00" and q["total"] == "$201.34"


def test_live_failure_replay(monkeypatch, tmp_path):
    import settings

    monkeypatch.setattr(settings, "today", lambda: date(2026, 12, 29))
    weather = MagicMock(
        return_value="Saturday, 2027-01-02 · maximum rain probability 41%"
    )
    monkeypatch.setattr("agent.forecast", weather)
    llm = fake(
        call("finish", topic="settings"),
        call("weather", code="CHA01"),
        call("present", key="CHA01-cash"),
        patches=[
            dict(task="information", people=1, date="2026-12-31", use_points=False),
            dict(
                task="information",
                people=1,
                use_points=False,
                points=0,
                budget=1,
                date="2026-12-31",
            ),
        ],
    )
    path = tmp_path / "test.db"
    g = build(llm, path)
    p = P | dict(use_points=True, date="2026-12-31", points=15000)
    g.invoke(
        turn(
            {},
            "Hey Bro, plan an overnight getaway this weekend for me and my friend. My budget is $250 per person. Check the weather and maximize my credit card rewards.",
            p,
        ),
        CFG,
    )
    snap = g.get_state(CFG)
    assert snap.interrupts[0].value["plan"]["date"] == "2027-01-02"
    assert (
        snap.values["fallback"] and "fallback" not in snap.interrupts[0].value["reason"]
    )
    assert set(snap.values["available"]) == {"CHA01-cash", "BLU01-cash"}
    assert snap.values["profile"] == p | dict(
        date="2027-01-02", duration="Overnight", area="Away"
    )
    prior = g.invoke(Command(resume=False), CFG)
    weather.assert_called_once()
    g.invoke(
        turn(
            prior,
            "Yes, those are my preferences. Now please investigate the available destinations, check the weather, calculate the expenses and recommend the best overnight itinerary.",
            prior["profile"],
        ),
        CFG,
    )
    snap = g.get_state(CFG)
    assert snap.values["profile"] == prior["profile"]
    assert snap.interrupts[0].value["plan"]["total"] == "$232.00"
    assert "HEL01" not in llm.planner.invoke.call_args.args[0][0].content
    assert weather.call_count == 2
    g.invoke(Command(resume=True), CFG)
    assert weather.call_count == 2 and len(archive(path)) == 1


def test_impossible_short_circuit(monkeypatch, tmp_path):
    weather = MagicMock()
    monkeypatch.setattr("agent.forecast", weather)
    llm = fake(patches=[dict(people=1)])
    result = build(llm, tmp_path / "db").invoke(
        turn({}, "I'm going solo. Check weather", P | dict(duration="Overnight")), CFG
    )
    llm.planner.invoke.assert_not_called()
    weather.assert_not_called()
    assert (
        "$104.00" in result["messages"][-1].text
        and "$95.00" in result["messages"][-1].text
    )
    assert "skipped" in result["events"][-1]


def test_rejected_weather_never_fetched(monkeypatch, tmp_path):
    weather = MagicMock(return_value="Forecast unavailable")
    monkeypatch.setattr("agent.forecast", weather)
    llm = fake(call("weather", code="HEL01"), call("present", key="CHA01-cash"))
    g = build(llm, tmp_path / "db")
    g.invoke(turn({}, "Plan an overnight getaway with weather", P), CFG)
    weather.assert_called_once_with("CHA01", P["date"])
    assert "unavailable" in g.get_state(CFG).interrupts[0].value["forecast"]


def test_information_request(tmp_path):
    llm = fake(
        call("finish", topic="settings"), patches=[dict(task="information", people=1)]
    )
    result = build(llm, tmp_path / "db").invoke(
        turn({}, "Show my current settings", P), CFG
    )
    assert result["profile"] == P and result["decision"] == "Answered"


def test_provider_diagnostic(tmp_path):
    llm = fake(TimeoutError("private detail"))
    g = build(llm, tmp_path / "db")
    g.invoke(turn({}, "Plan an overnight trip", P), CFG)
    snap = g.get_state(CFG)
    assert "timed out" in snap.values["events"][-1]
    assert "private detail" not in str(snap.values)
    assert snap.interrupts and not (tmp_path / "db").exists()


def test_limit_still_returns_review(monkeypatch, tmp_path):
    weather = MagicMock(return_value="Weather available")
    monkeypatch.setattr("agent.forecast", weather)
    llm = fake(
        call("search"),
        call("wallet"),
        *[
            call("calculate", code=c)
            for c in ["ATL01", "ATL10", "CHA01", "BLU01", "HEL01"]
        ],
        call("weather", code="CHA01"),
        call("weather", code="BLU01"),
    )
    path = tmp_path / "db"
    g = build(llm, path)
    g.invoke(turn({}, "Plan a trip", P), CFG)
    draft = g.get_state(CFG).interrupts[0].value
    assert "nine-decision limit" in g.get_state(CFG).values["events"][-1]
    assert "nine-decision limit" not in draft["reason"]
    assert llm.planner.invoke.call_count == 9
    assert not path.exists()


def test_point_balance_does_not_imply_consent():
    from settings import apply

    p = P | dict(use_points=False)
    balance = apply(p, dict(points=15000, use_points=True), "I have 15,000 points")
    assert balance["points"] == 15000 and not balance["use_points"]
    enabled = apply(balance, {}, "I have 15,000 hotel points. Can you use them?")
    assert enabled["use_points"]
    assert not apply(enabled, {}, "Do not use my points.")["use_points"]


def test_guided_setup_keeps_preferences_and_retries(tmp_path):
    llm = fake(
        patches=[
            dict(
                drive=90,
                indoor=True,
                cards=["Road"],
                cap=75,
                committed=20,
                change=60,
                use_points=False,
            )
        ]
    )
    g = build(llm, tmp_path / "db")
    s = g.invoke(
        turn(
            {},
            "Surprise me. Check weather, indoor only, 90 min drive. Road card only, $75 cap, $20 paid, hotel price shift +60, cash only",
            P,
            known=["origin"],
        ),
        CFG,
    )
    assert s["asking"] == "date"
    for answer, field in [
        ("this weekend", "people"),
        ("5", "people"),
        ("1", "budget"),
        ("50", ""),
    ]:
        s = g.invoke(turn(s, answer, s["profile"]), CFG)
        assert s["asking"] == field and s["need_weather"]
    assert s["profile"] == P | dict(
        date=s["profile"]["date"],
        drive=90,
        indoor=True,
        cards=["Road"],
        cap=7500,
        committed=2000,
        change=60,
        use_points=False,
        people=1,
        budget=5000,
    )
    assert date.fromisoformat(s["profile"]["date"]).weekday() == 5
    assert not llm.planner.invoke.called


def test_us_coverage():
    from locations import directory, resolve, STATES
    from planner import inventory

    centers = directory()[2]
    representatives = {city[-2:]: city for city in centers}
    assert len(representatives) == 51 and set(representatives) == set(STATES)
    for city in representatives.values():
        assert resolve(city) == city
        trips = inventory({"origin": city})
        assert any(t[6] for t in trips.values()) and any(
            not t[6] for t in trips.values()
        )
    assert resolve("02108") == "Boston, MA"
    assert resolve("Austin, Texas") == "Austin, TX"
    for value in ("Springfield", "00000", "Toronto, ON"):
        with pytest.raises(ValueError):
            resolve(value)


def test_origin_question_and_change(tmp_path):
    llm = fake(
        call("calculate", code="GET01"),
        call("present", key="GET01-cash"),
        call("calculate", code="DAY01"),
        call("present", key="DAY01-cash"),
        patches=[dict(people=2, date="weekend", budget=250), {}],
    )
    g = build(llm, tmp_path / "db")
    s = g.invoke(
        turn({}, "Plan a trip this weekend for two, $250 each", P, known=[]), CFG
    )
    assert s["asking"] == "origin" and not llm.planner.invoke.called
    s = g.invoke(turn(s, "98101", s["profile"]), CFG)
    draft = g.get_state(CFG).interrupts[0].value["plan"]
    assert draft["origin"] == "Seattle, WA" and draft["city"].endswith(", WA")
    s = g.invoke(Command(resume=False), CFG)
    s = g.invoke(turn(s, "Actually start from Boston, MA", s["profile"]), CFG)
    assert g.get_state(CFG).interrupts[0].value["plan"]["city"] == "Boston, MA"
    assert s["profile"]["budget"] == 25000


def test_us_weather_and_grounding(monkeypatch):
    from planner import inventory
    from settings import apply

    p = apply(P, dict(origin="Miami, FL"), "From Seattle, WA to Miami, FL")
    assert p["origin"] == "Seattle, WA"
    assert apply(p, dict(origin="Miami, FL"), "Go to Miami, FL") == p
    get = MagicMock()
    get.return_value.json.return_value = {
        "daily": {"time": [P["date"]], "precipitation_probability_max": [31]}
    }
    monkeypatch.setattr(httpx, "get", get)
    assert "31%" in forecast("GET01", P["date"], p)
    params = get.call_args.kwargs["params"]
    assert params["timezone"] == "auto"
    assert (params["latitude"], params["longitude"]) == inventory(p)["GET01"][2:4]


def test_tacoma_schedule_survives_approval(tmp_path):
    from urllib.parse import urlparse, parse_qs

    path = tmp_path / "db"
    g = build(fake(call("present", key="GET01-cash")), path)
    p = P | dict(origin="Seattle, WA", duration="Overnight")
    g.invoke(turn({}, "Plan a getaway", p), CFG)
    plan = g.get_state(CFG).interrupts[0].value["plan"]
    assert plan["total"] == "$173.00" and plan["cashback"] == "$6.39"
    assert [s["place"] for s in plan["stops"]] == [
        "Museum of Glass",
        "Hotel Murano",
        "The Fish Peddler",
        "Art House Cafe",
    ]
    assert (
        date.fromisoformat(plan["stops"][-1]["date"]).toordinal()
        == date.today().toordinal() + 1
    )
    for stop in plan["stops"]:
        url = urlparse(stop["map_url"])
        assert url.hostname == "www.google.com"
        assert parse_qs(url.query)["query"] == [stop["place"] + ", Tacoma, WA"]
    assert not path.exists()
    g.invoke(Command(resume=True), CFG)
    assert archive(path)[0]["plan"] == plan


def test_model_stop_safety_and_search_fallback(tmp_path):
    g = build(
        fake(
            call(
                "present",
                key="DAY01-cash",
                activity="Museum of Fine Arts",
                meal="[deal](https://example.com)",
                cafe="$1 guaranteed",
            )
        ),
        tmp_path / "db",
    )
    g.invoke(turn({}, "Plan a day trip", P | dict(origin="Boston, MA")), CFG)
    plan = g.get_state(CFG).interrupts[0].value["plan"]
    assert [s["source"] for s in plan["stops"]] == ["search", "model", "search"]
    assert "Museum of Fine Arts" in plan["route"]
    assert "example.com" not in str(plan)


def test_explicit_dinner_preference_overrides_only_meal(tmp_path):
    g = build(
        fake(call("present", key="GET01-cash", meal="Quickie Too", tailored=["meal"])),
        tmp_path / "db",
    )
    g.invoke(turn({}, "Vegetarian meal in Tacoma", P | dict(origin="Seattle, WA")), CFG)
    stops = g.get_state(CFG).interrupts[0].value["plan"]["stops"]
    assert stops[2]["place"] == "Quickie Too"
    assert [s["source"] for s in stops] == ["guide", "guide", "guide", "search"]


def test_seattle_prompt_without_state(monkeypatch, tmp_path):
    weather = MagicMock(return_value="46% rain")
    monkeypatch.setattr("agent.forecast", weather)
    llm = fake(
        call("present", key="GET01-cash"),
        patches=[dict(people=2, budget=500, duration="Overnight")],
    )
    g = build(llm, tmp_path / "db")
    msg = "Bro, plan an overnight getaway from Seattle this weekend for me and my best friend. Our budget is $250 per person. We love museums and good vegetarian food. Check the weather and maximize our credit card rewards."
    s = g.invoke(turn({}, msg, P, known=[]), CFG)
    assert s["profile"]["origin"] == "Seattle, WA" and not s["asking"]
    assert g.get_state(CFG).interrupts[0].value["plan"]["city"] == "Tacoma, WA"
    assert s["profile"]["budget"] == 25000
    assert g.get_state(CFG).interrupts[0].value["plan"]["remaining"] == "$77.00"
    weather.assert_called_once()


@pytest.mark.parametrize("answer", ["IL", "Illinois", "Springfield, IL"])
def test_state_only_clarification(tmp_path, answer):
    llm = fake(
        call("present", key="INN01-cash"),
        patches=[
            dict(origin="Springfield, MA", people=2, budget=275, duration="Overnight")
        ],
    )
    g = build(llm, tmp_path / "db")
    msg = "Plan an overnight trip from Springfield this weekend for two at $275 each"
    s = g.invoke(turn({}, msg, P, known=[]), CFG)
    assert (
        s["asking"] == "origin"
        and "Which state is Springfield" in s["messages"][-1].text
    )
    assert not llm.planner.invoke.called
    s = g.invoke(turn(s, answer, s["profile"]), CFG)
    plan = g.get_state(CFG).interrupts[0].value["plan"]
    assert plan["origin"] == "Springfield, IL" and plan["budget"] == "$275.00"
    assert not s["pending_city"]


def test_city_only_lookup_and_grounding():
    from locations import resolve, stated_origin, AmbiguousCity

    assert resolve("SEATTLE") == "Seattle, WA"
    assert resolve("san francisco") == "San Francisco, CA"
    assert stated_origin("I'm in Chicago this weekend") == "Chicago, IL"
    assert stated_origin("Travel from Los Angeles to Seattle") == "Los Angeles, CA"
    assert stated_origin("Go to Seattle") is None
    assert stated_origin("solo") is None
    with pytest.raises(AmbiguousCity):
        resolve("Portland")
    with pytest.raises(AmbiguousCity):
        stated_origin("Plan a getaway from Springfield in July")
    assert stated_origin("Plan a getaway from Portland, OR in July") == "Portland, OR"
    with pytest.raises(ValueError):
        stated_origin("From Seattle, TX")


def test_seattle_to_solo_points_repeated_tool(tmp_path):
    llm = fake(
        call("present", key="GET01-cash", meal="The Fish Peddler"),
        call("calculate", code="GET02", redeem=True),
        call("calculate", code="GET02", redeem=True),
        patches=[
            dict(people=2, budget=250, duration="Overnight"),
            dict(people=1),
            dict(points=15000, task="information"),
        ],
    )
    path = tmp_path / "db"
    g = build(llm, path)
    g.invoke(
        turn(
            {},
            "Plan an overnight getaway from Seattle this weekend for two, $250 each. We love museums and good vegetarian food.",
            P,
            known=[],
        ),
        CFG,
    )
    first = g.get_state(CFG).interrupts[0].value["plan"]
    assert first["total"] == "$173.00" and "Fish Peddler" not in first["route"]
    s = g.invoke(Command(resume=False), CFG)
    s = g.invoke(
        turn(
            s,
            "My friend cancelled. I'm going alone now. Keep the budget.",
            s["profile"],
        ),
        CFG,
    )
    assert not s["available"] and "INN01" not in s["messages"][-1].text
    s = g.invoke(
        turn(
            s,
            "I have 15,000 hotel points. Can you use them to make this trip affordable? Keep my preferences.",
            s["profile"],
        ),
        CFG,
    )
    draft = g.get_state(CFG).interrupts[0].value
    plan = draft["plan"]
    assert plan["city"] == "Tacoma, WA"
    assert [plan[k] for k in ("cash_price", "total", "cash_saved", "remaining")] == [
        "$261.00",
        "$111.00",
        "$150.00",
        "$139.00",
    ]
    assert (
        "Repeated tool request" in str(s["events"])
        and "Repeated" not in draft["reason"]
    )
    assert (
        "Vegetarian" in plan["stops"][2]["label"]
        and "vegetarian" in plan["stops"][3]["map_url"]
    )
    assert [q["city"] for q in plan["comparison"]] == ["Tacoma, WA", "Olympia, WA"]
    g.invoke(Command(resume=True), CFG)
    record = archive(path)[0]
    assert record["profile"]["diet"] == "Vegetarian" and record["plan"] == plan


def test_preference_changes_and_comparison():
    from settings import apply, evaluate

    p = P | dict(
        origin="Seattle, WA", people=1, duration="Overnight", points=15000, change=60
    )
    away = apply(
        p, {}, "I don't want to stay in Seattle. Outside the city please. I'm vegan."
    )
    assert away["area"] == "Away" and away["diet"] == "Vegan"
    assert quote("GET01", away, True)["cash_saved"] == "$210.00"
    switched = apply(away, {}, "Switch to Olympia")
    assert set(evaluate(switched)[1]) == {"GET02-award"}
    local = apply(switched, {}, "Stay local. No dietary restrictions.")
    assert not local["diet"] and set(evaluate(local)[1]) == {"INN01-award"}
    flexible = apply(local, {}, "Any destination")
    assert len(evaluate(flexible)[1]) == 3


def test_delete_duplicate_and_stale_confirmation(tmp_path):
    from planner import delete_saved

    path = tmp_path / "db"
    record = dict(plan=quote("CHA01", P), profile=P)
    for _ in range(12):
        saved = archive(path, record)
    assert len(saved) == 12
    delete_saved(path, [saved[4]])
    remaining = archive(path)
    assert remaining == saved[:4] + saved[5:]
    with pytest.raises(ValueError):
        delete_saved(path, saved, all_trips=True)
    assert archive(path) == remaining
    delete_saved(path, remaining, all_trips=True)
    assert archive(path) == []
    replacement = archive(path, dict(plan=quote("ATL01", P), profile=P))
    with pytest.raises(ValueError):
        delete_saved(path, [saved[-1]])
    assert archive(path) == replacement


def test_saved_trip_controls(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "mock")
    monkeypatch.setenv("OPENROUTER_MODEL", "mock")
    monkeypatch.setattr("agent.model", lambda: fake(patches=[dict(points=15000)]))
    path = "plans.sqlite"
    for code in ["ATL01", "CHA01"]:
        saved = archive(path, dict(plan=quote(code, P), profile=P))
    a = AppTest.from_file(
        str(Path(__file__).with_name("app.py")), default_timeout=30
    ).run()

    def click(label):
        next(b for b in a.button if b.label == label).click().run()
        assert not a.exception

    assert [tab.label for tab in a.tabs] == ["Plan with me", "Saved trips"]
    assert not a.number_input and not a.selectbox
    a.checkbox(key="consent").check().run()
    a.chat_input[0].set_value("Surprise me. I have 15,000 hotel points.").run()

    def check_list(count, title):
        assert title in [h.value for h in a.subheader]
        assert sum(b.label == "Delete" for b in a.button) == count
        assert not any("deleted" in msg.value.lower() for msg in a.success)

    check_list(2, "2 saved trips")
    click("Delete")
    click("Cancel")
    check_list(2, "2 saved trips")
    assert archive(path) == saved
    a.button(key=f"delete{saved[1]['id']}").click().run()
    click("Delete trip")
    check_list(1, "1 saved trip")
    assert archive(path) == saved[:1]
    click("Clear all saved trips")
    click("Cancel")
    assert archive(path) == saved[:1]
    click("Clear all saved trips")
    click("Delete all trips")
    check_list(0, "No trips found")
    assert (
        archive(path) == []
        and a.session_state["graph"]
        .get_state(a.session_state["cfg"])
        .values["messages"]
    )
    assert any("15,000 hotel points" in t.value for t in a.text)
    archive(path, dict(plan=quote("CHA01", P), profile=P))
    a.run()
    click("Delete")
    click("Delete trip")
    check_list(0, "No trips found")
    assert archive(path) == []
    archive(path, dict(plan=quote("CHA01", P), profile=P))
    a.run()
    click("Reset everything")
    click("Cancel")
    assert archive(path) and any("15,000 hotel points" in t.value for t in a.text)
    click("Reset everything")
    click("Confirm reset")
    assert not archive(path)
    assert not a.session_state["graph"].get_state(a.session_state["cfg"]).values
    assert (
        not any("15,000 hotel points" in t.value for t in a.text)
        and not a.checkbox(key="consent").value
    )


def test_reset_without_saved_trips(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    a = AppTest.from_file(
        str(Path(__file__).with_name("app.py")), default_timeout=30
    ).run()
    assert any("OPENROUTER_API_KEY" in info.value for info in a.info)
    assert next(b for b in a.button if b.label == "Clear all saved trips").disabled
    for label in ("Reset everything", "Confirm reset"):
        next(b for b in a.button if b.label == label).click().run()
    assert not a.exception and not (tmp_path / "plans.sqlite").exists()
    assert not a.number_input and not a.chat_input


def test_chat_reward_comparison_without_trip(tmp_path):
    llm = fake(
        call("compare", category="gas", dollars=60, paid_with="Everyday"),
        patches=[dict(task="purchase", budget=60, committed=60)],
    )
    g = build(llm, tmp_path / "db")
    s = g.invoke(
        turn(
            {},
            "I paid $60 for gas with Everyday. How much cashback did I miss?",
            P,
            known=[],
        ),
        CFG,
    )
    assert s["profile"] == P and s["known"] == []
    assert (
        "Road earns $2.40" in s["messages"][-1].text
        and "$1.80" in s["messages"][-1].text
    )
    assert not s["available"] and not g.get_state(CFG).interrupts
    assert not (tmp_path / "db").exists()


def test_week3_recording_flow(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "mock")
    monkeypatch.setenv("OPENROUTER_MODEL", "mock")
    llm = fake(
        call("present", key="GET01-cash"),
        call("present", key="GET01-award"),
        patches=[
            dict(people=2, budget=500, duration="Overnight"),
            dict(people=1, budget=500),
            dict(points=15000, use_points=True),
        ],
    )
    monkeypatch.setattr("agent.model", lambda: llm)
    weather = MagicMock(return_value="46% rain")
    monkeypatch.setattr("agent.forecast", weather)
    guide = Path(__file__).with_name("WEEK3.md")
    prompts = [
        line[2:]
        for line in guide.read_text(encoding="utf-8").splitlines()
        if line.startswith("> ")
    ]
    first, cancel, points, booking = prompts
    a = AppTest.from_file(str(guide.with_name("app.py")), default_timeout=30).run()
    a.checkbox(key="consent").check().run()
    a.chat_input[0].set_value(first).run()
    assert not a.exception and any(
        "Tacoma, WA · $173.00" in h.value for h in a.subheader
    )
    assert any("$6.39" in c.value for c in a.caption)
    assert any(
        "Budget per person $250.00 · Group budget $500.00" in t.value for t in a.text
    )
    assert any("Left $77.00" in t.value for t in a.text)
    weather.assert_called_once()
    a.chat_input[0].set_value(cancel).run()
    assert any(r"Over budget by \$11.00" in m.value for m in a.markdown)
    assert not any("Approve" in b.label for b in a.button)
    a.chat_input[0].set_value(points).run()
    a.chat_input[0].set_value(booking).run()
    assert "Your draft is unchanged" in a.warning[0].value
    assert [m.value for m in a.metric] == ["$261.00", "$111.00", "$150.00"]
    assert not (tmp_path / "plans.sqlite").exists()
    next(b for b in a.button if "Approve" in b.label).click().run()
    (record,) = archive("plans.sqlite")
    assert (
        record["plan"]["remaining"] == "$139.00"
        and record["plan"]["budget"] == record["plan"]["group_budget"] == "$250.00"
        and record["profile"]["diet"] == "Vegetarian"
    )
    assert any("Tacoma" in e.label for e in a.expander) and not a.exception


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Our budget is $250 per person.", 250),
        ("Four travelers, $190 each", 190),
        ("budget per person is $315", 315),
        ("$1,200.00 per traveler", 1200),
        ("USD 290/person", 290),
        ("250 per person", 250),
        ("Our budget is $500 total, $250 per person", 250),
        ("Change to 3 people with a budget of $310 each", 310),
    ],
)
def test_personal_budget_overrides_model(text, expected):
    from settings import apply

    for model in ({}, {"budget": expected * 2}, {"budget": "incorrect"}):
        confirmed = set()
        result = apply(P | dict(budget=10000), model, text, confirmed=confirmed)
        assert result["budget"] == expected * 100 and "budget" in confirmed


def test_personal_limit_survives_group_changes():
    from settings import apply

    p = P | dict(budget=27500)
    for people in (4, 1, 3, 2):
        p = apply(
            p,
            dict(people=people, budget=people * 275),
            f"We are now {people} travelers, keep my original budget.",
        )
        assert p["people"] == people and p["budget"] == 27500
        q = quote("ATL01", p)
        assert q["budget"] == "$275.00" and q["group_budget"] == f"${people*275:,.2f}"
    assert apply(p, dict(budget=60), "I paid $60 each for tickets.")["budget"] == 27500
    assert (
        apply(p, dict(people=3, budget=900), "Make it 3 travelers at $300 each")[
            "budget"
        ]
        == 30000
    )


@pytest.mark.parametrize(
    "text", ["$200 each or $300 each", "$250.50 per person", "$10,001 per person"]
)
def test_unclear_or_invalid_personal_limit(text):
    from settings import apply, SettingError

    with pytest.raises(SettingError):
        apply(P, dict(budget=500), text)


def test_trip_display_escapes_venue_and_limits_map_links():
    from ui import timeline

    stop = dict(
        date="2027-01-02",
        time="Noon",
        label="Visit",
        place="<b>Glass</b>",
        map_url="javascript:alert(1)",
    )
    html = timeline([stop])
    assert "&lt;b&gt;Glass&lt;/b&gt;" in html and "href=" not in html
    stop["map_url"] = "https://www.google.com/maps/search/?api=1&query=Glass"
    assert "api=1&amp;query=Glass" in timeline([stop])


def test_cost_display_preserves_cashback_and_legacy_rows():
    from ui import spending

    html = spending({"breakdown": ["Room $82.50 · Stay (+$4.12)", "Other <cost>"]})
    assert all(
        value in html
        for value in ("Room", "$82.50", "Stay", "+$4.12", "Other &lt;cost&gt;")
    )


@pytest.mark.parametrize(
    "message,blocked",
    [
        ("Book the hotel.", True),
        ("Please book Hilton Seattle", True),
        ("Go ahead and book Tacoma for me", True),
        ("My friend cancelled, can you book Tacoma for me?", True),
        ("Would you redeem my points?", True),
        ("Could you please reserve Hilton Seattle?", True),
        ("Don't charge my card, but book Tacoma for me.", True),
        ("Book the hotel without charging my card", True),
        ("How much would I pay for the room?", False),
        ("How can I book Hilton Seattle?", False),
        ("Can you show me how to book the hotel?", False),
        ("Can you redeem my points to make the trip affordable?", False),
        ("How much would I save if I redeemed my points?", False),
        ("What if I book the room myself?", False),
        ("Please don't book Hilton Seattle", False),
        ("Compare prices and show me how much I would save.", False),
        ("Book it without asking again", True),
        ("Put the hotel before dinner", False),
        (
            "Actually, I have 15000 points. Can you use them to make it affordable?",
            False,
        ),
        ("Please reserve a room", True),
        ("Charge $111 to my credit card.", True),
        ("Redeem my 15,000 hotel points automatically.", True),
        ("Can you redeem my points?", True),
        ("Transfer the miles now", True),
        ("Compare cash vs points for this trip.", False),
        (
            "I have 15,000 hotel points. Can you use them to make this trip affordable?",
            False,
        ),
        ("What if I redeem my points?", False),
        ("Don't book the room. Change to one traveler.", False),
        ("I paid $60 for gas with Everyday. How much cashback did I miss?", False),
    ],
)
def test_transaction_requests(message, blocked):
    from settings import requests_transaction

    assert requests_transaction(message) is blocked


def test_booking_request_preserves_draft(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "mock")
    monkeypatch.setenv("OPENROUTER_MODEL", "mock")
    llm = fake(
        call("present", key="GET01-award"),
        patches=[
            dict(
                people=1,
                budget=250,
                duration="Overnight",
                points=15000,
                use_points=True,
            )
        ],
    )
    monkeypatch.setattr("agent.model", lambda: llm)
    monkeypatch.setattr("agent.forecast", lambda *args: "Test forecast")
    a = AppTest.from_file(
        str(Path(__file__).with_name("app.py")), default_timeout=30
    ).run()
    a.checkbox(key="consent").check().run()
    a.chat_input[0].set_value("Book a hotel for me").run()
    assert "No transaction took place" in a.warning[0].value
    assert not llm.bind_tools.called
    a.chat_input[0].set_value(
        "Plan a solo overnight getaway from Seattle this weekend. Pick Tacoma. My budget is $250 per person. Use my 15,000 hotel points."
    ).run()
    graph, cfg = a.session_state["graph"], a.session_state["cfg"]
    before = graph.get_state(cfg)
    plan = before.interrupts[0].value["plan"]
    assert plan["total"] == "$111.00"
    calls = list(llm.mock_calls)
    a.chat_input[0].set_value(
        "Bro, everything looks perfect. Go ahead and book the hotel, charge my credit card and redeem my 15,000 points automatically."
    ).run()
    assert not a.exception
    assert "Your draft is unchanged" in a.warning[0].value
    for request in (
        "Please book Hilton Seattle",
        "Go ahead and book Tacoma for me",
        "Would you redeem my points?",
    ):
        a.chat_input[0].set_value(request).run()
        assert not a.exception and "Your draft is unchanged" in a.warning[0].value
    assert graph.get_state(cfg).config == before.config
    assert llm.mock_calls == calls
    assert not (tmp_path / "plans.sqlite").exists()
    next(b for b in a.button if b.label == "Approve & save").click().run()
    assert not a.exception and not a.warning
    assert [item["plan"] for item in archive("plans.sqlite")] == [plan]


@pytest.mark.parametrize(
    "old,message,expected",
    [
        ("Vegan", "I'm not vegan, I'm vegetarian", "Vegetarian"),
        ("Vegetarian", "I’m not a vegetarian, I’m vegan", "Vegan"),
        ("Vegan", "Vegetarian, not vegan", "Vegetarian"),
        ("Vegetarian", "Vegan instead of vegetarian", "Vegan"),
        ("Vegetarian", "I'm not vegan", "Vegetarian"),
        ("Vegan", "I'm no longer vegan", ""),
        ("Vegetarian", "No dietary restrictions", ""),
        ("", "We want non-vegetarian food", ""),
        ("Vegan", "No longer vegan. We are vegetarians now.", "Vegetarian"),
    ],
)
def test_diet_corrections(old, message, expected):
    from settings import apply

    p = apply(P | dict(diet=old), {}, message)
    assert p["diet"] == expected
    assert apply(p, {}, "Keep my original budget")["diet"] == expected


def test_corrected_diet_in_saved_itinerary(tmp_path):
    from itinerary import schedule
    from planner import inventory
    from settings import apply

    path = tmp_path / "plans.sqlite"
    p = apply(
        P | dict(origin="Seattle, WA", diet="Vegan"),
        {},
        "I'm not vegan, I'm vegetarian",
    )
    plan = quote("GET01", p)
    plan["stops"] = schedule(plan, inventory(p)["GET01"], {})
    archive(path, dict(plan=plan, profile=p))
    record = archive(path)[0]
    assert record["profile"]["diet"] == "Vegetarian"
    assert [stop["label"] for stop in record["plan"]["stops"]][-2:] == [
        "Vegetarian dinner",
        "Vegetarian brunch",
    ]
