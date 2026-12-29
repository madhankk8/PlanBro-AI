"""Translate one model-proposed change set into validated trip constraints."""

import re
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError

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


class SettingError(ValueError):
    """Safe feedback for a rejected patch, without echoing private input."""


PARTY_COMMAND = re.compile(
    r"\s*(?:please )?(?:change|set) (?:the )?(?:number of )?(?:travell?ers|people|party size|group size) to (\d+)[.! ]*",
    re.I,
)


def explicit_party(text):
    # Cross-check unambiguous statements even if extraction misses a field.
    if re.search(r"\b(?:if|suppose|imagine|might|maybe|not|what if)\b", text, re.I):
        return None
    match = PARTY_COMMAND.fullmatch(text)
    if match:
        return int(match[1])
    if re.search(
        r"\bi(?:['’]m| am|['’]ll| will) (?:going|go|travel+ing) (?:alone|solo)\b",
        text,
        re.I,
    ):
        return 1
    return None


def apply(profile, changes, text=""):
    raw = {k: v for k, v in changes.items() if v is not None}
    party = explicit_party(text)
    if party is not None:
        raw["people"] = party
        if PARTY_COMMAND.fullmatch(text):
            raw = {"people": party}
        elif re.search(
            r"\b(?:cannot|can't|can’t|do not|don't) increase my (?:original )?budget\b",
            text,
            re.I,
        ):
            raw.pop("budget", None)
        if (
            set(raw) <= {"people", "clarify", "duration"}
            and str(raw.get("duration", profile["duration"])).lower()
            == profile["duration"].lower()
        ):
            raw.pop("clarify", None)
    for k in MONEY | {"drive", "people", "points", "change"}:
        value = raw.get(k)
        if isinstance(value, str) and re.fullmatch(
            r"-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", value
        ):
            raw[k] = int(value.replace(",", ""))
    if isinstance(raw.get("duration"), str):
        raw["duration"] = raw["duration"].strip().capitalize()
    try:
        patch = TripChanges.model_validate(raw).model_dump(exclude_none=True)
    except ValidationError as exc:
        field = exc.errors()[0]["loc"][0]
        hints = {
            "people": "How many travelers, including you (1–4)?",
            "drive": "How many minutes each way (0–360)?",
            "points": "What is the hotel point balance (0–500,000)?",
            "duration": "Would you like a day trip, overnight stay or either?",
            "indoor": "Should I limit the search to indoor activities?",
            "cards": "Which demo cards should I use?",
            "change": "Choose a hotel price change of −30, 0 or 60 dollars.",
            **{k: f"Please give {k} in whole dollars from 0 to 10,000." for k in MONEY},
        }
        raise SettingError(
            hints.get(field, "Could you rephrase the last change?")
        ) from None
    if patch.pop("clarify"):
        raise SettingError(
            "Which trip detail should I change? I've kept the previous settings."
        )
    if "date" in patch:
        now = today()
        try:
            day = (
                now + timedelta(days=(5 - now.weekday()) % 7)
                if patch["date"].lower() in ("weekend", "this weekend")
                else date.fromisoformat(patch["date"])
            )
            if not now <= day <= now + timedelta(days=3650):
                raise ValueError
        except ValueError:
            raise SettingError(
                "What departure date should I use? Enter YYYY-MM-DD from today through the next ten years."
            ) from None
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
