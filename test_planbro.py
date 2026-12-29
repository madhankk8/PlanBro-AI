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
    assert not g.get_state(CFG).interrupts and "failed" in s["events"][-1]


def test_app(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "mock")
    monkeypatch.setenv("OPENROUTER_MODEL", "mock")
    llm = fake(
        call("calculate", code="ATL01"),
        call("present", key="ATL01-cash", reason="Close"),
    )
    monkeypatch.setattr("agent.model", lambda: llm)
    from pathlib import Path

    a = AppTest.from_file(
        str(Path(__file__).with_name("app.py")), default_timeout=15
    ).run()
    next(c for c in a.checkbox if "OpenRouter" in c.label).check().run()
    a.chat_input[0].set_value("Surprise me").run()
    next(b for b in a.button if "Approve" in b.label).click().run()
    assert not a.exception and archive("plans.sqlite")[0]["plan"]["city"] == "Atlanta"


def test_delay():
    assert quote("CHA01", P | dict(change=-30))["price_change"] == "$-15.00"
    with pytest.raises(ValueError):
        quote("CHA01", P | dict(change=60))


def test_loop_limit(tmp_path):
    g = build(fake(*[call("wallet") for _ in range(12)]), tmp_path / "db")
    s = g.invoke(turn({}, "Help", P), CFG)
    assert (
        "paused" in s["messages"][-1].text
        and s["events"].count("wallet · completed") == 9
    )


def test_chat_replans_without_sidebar(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "mock")
    monkeypatch.setenv("OPENROUTER_MODEL", "mock")
    llm = fake(
        call("calculate", code="CHA01"),
        call("present", key="CHA01-cash", reason="Shared room"),
        AIMessage("Over budget on your own. Can you use hotel points?"),
        call("calculate", code="BLU01", redeem=True),
        call("present", key="BLU01-award", reason="This fits with your points."),
        patches=[
            dict(duration="Overnight", date="weekend"),
            dict(people=1),
            dict(points=15000, budget=200),
        ],
    )
    monkeypatch.setattr("agent.model", lambda: llm)
    a = AppTest.from_file(
        str(Path(__file__).with_name("app.py")), default_timeout=15
    ).run()
    a.checkbox(key="consent").check().run()
    a.chat_input[0].set_value("Overnight with my friend this weekend").run()
    assert a.selectbox(key="duration").value == "Overnight"
    assert a.date_input(key="date").value.weekday() == 5
    a.chat_input[0].set_value("My friend cancelled. I'll go alone").run()
    assert not (tmp_path / "plans.sqlite").exists()
    assert a.number_input(key="people").value == 1
    assert a.selectbox(key="duration").value == "Overnight"
    assert "Over budget by $104.00" in llm.planner.invoke.call_args.args[0][0].content
    a.chat_input[0].set_value("I have 15,000 hotel points and $200").run()
    assert a.number_input(key="points").value == 15000
    assert a.number_input(key="budget").value == 200
    evidence = llm.planner.invoke.call_args.args[0][0].content
    assert "$146.00" in evidence and "$183.00" in evidence
    next(b for b in a.button if "Approve" in b.label).click().run()
    (record,) = archive("plans.sqlite")
    assert record["profile"]["budget"] == 20000 and record["plan"]["total"] == "$146.00"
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
