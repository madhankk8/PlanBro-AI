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


def fake(*steps):
    llm = MagicMock()
    llm.bind_tools.return_value.invoke.side_effect = steps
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
    assert not g.get_state(CFG).interrupts and "failed" in s["events"][0]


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
    assert "paused" in s["messages"][-1].text and len(s["events"]) == 9
