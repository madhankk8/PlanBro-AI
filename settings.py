"""Translate one model-proposed change set into validated trip constraints."""

from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from planner import TRIPS, quote

MONEY = {"budget", "committed", "cap"}


def today():
    return datetime.now(ZoneInfo("America/New_York")).date()


class TripChanges(BaseModel):
    """Only fields changed by the latest user message. Omit unchanged values."""

    model_config = ConfigDict(extra="forbid", strict=True)
    people: int | None = Field(None, ge=1, le=4)
    budget: int | None = Field(None, ge=0, le=10000, description="Whole USD per person")
    committed: int | None = Field(None, ge=0, le=10000)
    drive: int | None = Field(None, ge=0, le=360, description="One-way minutes")
    duration: Literal["Day", "Overnight", "Either"] | None = None
    indoor: bool | None = None
    date: str | None = Field(None, description="YYYY-MM-DD or weekend for this weekend")
    points: int | None = Field(None, ge=0, le=500000)
    use_points: bool | None = None
    cap: int | None = Field(None, ge=0, le=10000)
    cards: list[Literal["Everyday", "Road", "Table", "Stay"]] | None = None
    change: Literal[-30, 0, 60] | None = None
    clarify: bool = False


def display(profile):
    return {k: v // 100 if k in MONEY else v for k, v in profile.items()}


def apply(profile, changes):
    patch = TripChanges.model_validate(changes).model_dump(exclude_none=True)
    if patch.pop("clarify"):
        raise ValueError
    if "date" in patch:
        now = today()
        day = (
            now + timedelta(days=(5 - now.weekday()) % 7)
            if patch["date"] == "weekend"
            else date.fromisoformat(patch["date"])
        )
        if not now <= day <= now + timedelta(days=3650):
            raise ValueError
        patch["date"] = day.isoformat()
    if "cards" in patch:
        patch["cards"] = list(dict.fromkeys(patch["cards"]))
    return profile | {k: v * 100 if k in MONEY else v for k, v in patch.items()}


def availability(p):
    """Check every cash and points combination against the same limits as approval."""
    results = {}
    for code in TRIPS:
        for redeem in (False, True):
            if redeem and not TRIPS[code][6]:
                continue
            key = code + ("-award" if redeem else "-cash")
            try:
                results[key] = quote(code, p, redeem)["total"]
            except ValueError as error:
                results[key] = str(error)
    return results
