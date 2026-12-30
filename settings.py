"""Translate one model-proposed change set into validated trip constraints."""

import re
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from planner import inventory, quote
from locations import AmbiguousCity, ATLANTA, resolve, normalize, zone, stated_origin

MONEY = {"budget", "committed", "cap"}


def requests_transaction(message: str) -> bool:
    """Catch execution requests before a chat revision can discard a draft."""
    text = " ".join(message.casefold().replace("’", "'").split())
    # Evaluate separate instructions independently, including "don't pay, book it".
    for clause in re.split(r"[.!?;]|,(?!\d)|\b(?:but|and then)\b", text):
        clause = re.sub(
            r"\b(?:don't|do not|never|without|avoid) (?:actually |want to )?"
            r"(?:book|charge|reserve|buy|purchase|pay|redeem|transfer|use|spend)\w*\b",
            "",
            clause,
        )
        # Direct requests may name a property or city instead of saying "the hotel".
        if re.search(
            r"(?:^\s*|\b(?:please|go ahead and|(?:can|could|would|will) you|"
            r"i want you to|just|and|then) )(?:please )?(?:book|reserve|buy|purchase)\b",
            clause,
        ):
            return True
        if re.search(
            r"\b(?:how to|how (?:do|can|should) i|should i|what if i|if i|how much (?:would|will|do) i)\b",
            clause,
        ):
            continue
        if re.search(
            r"\b(?:book|reserve|purchase|buy)\s+(?:it|this|that|these|the|my|our|a|an|me|us|tickets?|rooms?|hotels?|flights?|now)\b"
            r"|\b(?:make|confirm|place|complete)\s+(?:(?:a|the|my|this) )?(?:reservation|booking|payment|purchase)\b"
            r"|\b(?:charge|debit|bill)\b.{0,45}\b(?:me|card|account|visa|mastercard)\b"
            r"|\bpay for (?:it|(?:the |my |this )?(?:hotel|room|trip|tickets?))\b"
            r"|\bput\b.{0,45}\bon (?:my |the )?(?:credit |debit )?card\b"
            r"|\b(?:book|reserve)\s*$|\bpay (?:now|automatically|with my (?:credit |debit )?card)\b",
            clause,
        ):
            return True
        # Keep estimates and hypothetical reward comparisons available.
        if re.search(
            r"\b(?:redeem|transfer|spend|use)\b.*\b(?:points?|pts|miles|them)\b", clause
        ):
            if re.search(
                r"\b(?:automatically|for real|immediately|go ahead|real account|actually (?:redeem|transfer)|(?:points?|pts|miles|them) now)\b",
                clause,
            ):
                return True
            if re.search(r"\b(?:redeem|transfer)\b", clause) and not re.search(
                r"\b(?:simulate|estimate|compare|calculate|show|what if|if i|would (?!you )|could i|can i|affordable|budget|save|savings|cost|demo)\b",
                clause,
            ):
                return True
    return False


def today():
    return datetime.now(ZoneInfo("America/New_York")).date()


def local_today(origin):
    return today() if origin == ATLANTA else datetime.now(ZoneInfo(zone(origin))).date()


class TripChanges(BaseModel):
    """Only fields changed by the latest user message. Omit unchanged values."""

    model_config = ConfigDict(extra="forbid", strict=True)
    origin: str | None = Field(
        None,
        description="Starting city, with state only when provided, or ZIP. Never the destination.",
    )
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
    task: Literal["plan", "information", "purchase"] = Field(
        "plan",
        description="Use purchase for a standalone card comparison, plan for trip changes, information for other questions",
    )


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


# TripChanges uses whole dollars. Never turn a personal limit into a group total.
_AMOUNT = r"(?<![\w.,$-])(?:USD\s*|\$\s*)?(?P<amount>\d{1,3}(?:,\d{3})+|\d+)(?P<fraction>\.\d+)?(?!\w|[.,]\d)\s*(?:USD\b|dollars?\b|bucks\b)?"
_PERSON = r"(?:per[ -](?:person|travell?er|head)|each|a person|/\s*(?:person|travell?er|pp)|pp)\b"
_PERSONAL_LIMIT = re.compile(rf"{_AMOUNT}\s*{_PERSON}", re.I)
_BUDGET_LIMIT = re.compile(
    rf"\b(?:budget|spending limit|{_PERSON}\s+limit)(?:\s+{_PERSON})?\s*(?:is|of|to|at|=|:)?\s*{_AMOUNT}",
    re.I,
)


def explicit_budget(text):
    """Return a stated personal budget in whole dollars, independent of the model."""
    for pattern in (_PERSONAL_LIMIT, _BUDGET_LIMIT):
        amounts = set()
        for match in pattern.finditer(text):
            before = text[: match.start()]
            after = text[match.end() :]
            if re.search(
                r"\b(?:paid|spent|costs?|tickets? (?:are|cost)|hotel costs?|save|saving|increase by|reduce by)\s*$",
                before,
                re.I,
            ):
                continue
            if pattern is _BUDGET_LIMIT and (
                re.search(r"\b(?:group|combined|total)\s*$", before, re.I)
                or re.match(
                    r"\s*(?:total|combined|for (?:both|all|the group)|points?|travell?ers?|people|minutes?|hours?|miles?)\b",
                    after,
                    re.I,
                )
            ):
                continue
            if match["fraction"] and match["fraction"] not in (".0", ".00"):
                raise SettingError(
                    "Please give the budget per person in whole dollars."
                )
            amounts.add(int(match["amount"].replace(",", "")))
        if len(amounts) > 1:
            raise SettingError(
                "I found multiple budgets. What is the new limit per person in whole dollars?"
            )
        if amounts:
            return amounts.pop()


# The model proposes changes. Require independent evidence in the latest turn
# before a proposal may overwrite a previously confirmed setting.
CUES = {
    "people": r"\b(?:solo|alone|myself|travell?ers?|people|party|group|us|friends?|family|wife|husband|partner|kids?|children|guests?|joined|cancelled|canceled|backed out|for (?:one|two|three|four|[1-4]))\b",
    "duration": r"\b(?:overnight|day trip|same day|stay the night|either|trip length|one night|no hotel)\b",
    "drive": r"\b(?:drive|driving|minutes?|mins?|hours?|hrs?)\b",
    "budget": r"\$|\b(?:usd|dollars?|bucks|budget|spend|afford)\b",
    "date": r"\b(?:today|tomorrow|weekend|week|date|depart\w*|(?:mon|tues|wednes|thurs|fri|satur|sun)day|jan\w*|feb\w*|mar\w*|apr\w*|may|jun\w*|jul\w*|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*)\b|\d[-/]\d",
    "indoor": r"\b(?:indoors?|outdoors?|inside|outside)\b",
    "points": r"\b(?:points?|pts)\b",
    "use_points": r"\b(?:points?|pts|redeem\w*|redemptions?|cash only|cash instead)\b",
    "committed": r"\b(?:spent|paid|committed|non.?refundable)\b",
    "cap": r"\b(?:cap|bonus limit)\b",
    "change": r"\b(?:shift|price change|increase|drop|rose|fell)\b",
    "cards": r"\b(?:everyday|road|table|stay|remove all cards|no cards)\b",
}


def grounded(profile, raw, text, personal_limit=None):
    if not text:
        return raw
    for field, pattern in CUES.items():
        if not re.search(pattern, text, re.I):
            raw.pop(field, None)
    if "cards" in raw and not re.search(
        r"\b(?:cards?|wallet|everyday|table)\b", text, re.I
    ):
        raw.pop("cards")
    if personal_limit is not None:
        raw["budget"] = personal_limit
    elif "budget" in raw:
        # A headcount, point balance or price change is not a new spending limit.
        amounts = {
            int(m["amount"].replace(",", ""))
            for m in re.finditer(_AMOUNT, text, re.I)
            if m["fraction"] in (None, ".0", ".00")
            and ("$" in m[0] or re.search(r"usd|dollars?|bucks", m[0], re.I))
        }
        if (
            raw["budget"] not in amounts
            or raw.get("people", profile["people"]) != profile["people"]
            or re.search(
                r"\b(?:keep|unchanged|original|same|paid|spent|price|cap|total|combined|group budget)\b",
                text,
                re.I,
            )
        ):
            raw.pop("budget")
    if "points" in raw and not re.search(r"\d|thousand|zero|no points", text, re.I):
        raw.pop("points")
    if "use_points" in raw and not re.search(
        r"\b(?:use|using|avoid|keep|save|preserve|exclude|include|redeem\w*|redemptions?|cash only|cash instead|spend|don't|no points)\b",
        text,
        re.I,
    ):
        raw.pop("use_points")
    # A balance and permission to redeem are separate facts.
    if re.search(r"\b(?:points?|pts)\b", text, re.I):
        if re.search(
            r"\b(?:do not|don't|don’t|never|avoid) (?:use|using|spend|spending|redeem|redeeming) (?:my |the |any |hotel )*points\b",
            text,
            re.I,
        ):
            raw["use_points"] = False
        elif re.search(
            r"\b(?:can you|please|let's|let’s) (?:use|redeem) (?:them|(?:my |the |hotel )*points)\b",
            text,
            re.I,
        ):
            raw["use_points"] = True
    if re.search(r"\bthis weekend\b", text, re.I) and not re.search(
        r"\b(?:friday|saturday|sunday)\b|\d[-/]\d", text, re.I
    ):
        raw["date"] = "weekend"
    if re.search(r"\b(?:me and my friend|my friend and (?:i|me))\b", text, re.I):
        raw["people"] = 2
    if (
        profile["people"] == 2
        and re.search(
            r"\bmy friend (?:just )?(?:cancelled|canceled|backed out)\b", text, re.I
        )
        and not re.search(r"\b(?:if|unless|replacement|instead)\b", text, re.I)
    ):
        raw["people"] = 1
    if re.search(
        r"\b(?:an overnight (?:getaway|trip|stay)|stay overnight)\b", text, re.I
    ) and not re.search(r"\b(?:not|avoid|no|without|instead|or|don't)\b", text, re.I):
        raw["duration"] = "Overnight"
    return raw


def trip_preferences(text, profile):
    """Keep explicit constraints independent of model suggestions and chat length."""
    t = text.casefold().replace("’", "'")
    changes = {}
    # A correction may name both diets in either order. A negation only
    # clears the diet it refers to, while an explicit reset clears either.
    for match in re.finditer(
        r"\b(?P<reset>no dietary (?:restrictions|preferences)|clear (?:my )?diet|eat anything)\b"
        r"|\b(?P<negative>(?:not|no longer|no|instead of|rather than)\s+(?:a\s+)?|non[- ])?"
        r"(?P<diet>vegetarian|vegan)s?\b",
        t,
    ):
        if match["reset"]:
            changes["diet"] = ""
            continue
        diet = match["diet"].title()
        if not match["negative"]:
            changes["diet"] = diet
        elif changes.get("diet", profile.get("diet")) == diet:
            changes["diet"] = ""
    origin = profile.get("origin", ATLANTA).split(",")[0].casefold()
    hometown = rf"(?:{re.escape(origin)}|(?:the |my )?(?:city|town))"
    if re.search(
        r"\b(?:staycation|stay local|local only|stay in town)\b", t
    ) and not re.search(
        r"\b(?:no|not|avoid|don't|do not) (?:want to |a )?(?:staycation|stay local|stay in town|local only)\b",
        t,
    ):
        changes["area"] = "Local"
    elif re.search(
        r"\b(?:local (?:is |trips are )?(?:fine|ok|okay|allowed)|include local|any destination|anywhere is fine|either local or away)\b",
        t,
    ):
        changes["area"] = "Either"
    elif re.search(
        rf"\b(?:outside (?:of )?{hometown}|(?:don't|do not) (?:want to )?stay in {hometown}|out[- ]of[- ]town|no staycation|another city|different city|get out of {hometown})\b",
        t,
    ):
        changes["area"] = "Away"
    elif re.search(r"\bgetaway\b", t) and not profile.get("area"):
        changes["area"] = "Away"
    if "area" in changes and profile.get("destination"):
        changes["destination"] = ""
    if re.search(
        r"\b(?:any destination|show all destinations|other destinations)\b", t
    ):
        changes["destination"] = ""
    if re.search(
        r"\b(?:do not|don't|avoid|never) (?:visit|choose|pick|go to|switch to)\b", t
    ):
        return changes
    for trip in inventory(profile).values():
        city = trip[0]
        name = re.escape(city.split(",")[0].casefold())
        if re.search(
            rf"\b(?:keep|choose|switch to|pick|go to|trip to|visit|stick with|take me to) {name}\b",
            t,
        ):
            changes["destination"] = city
            changes["area"] = (
                "Local" if city.split(",")[0].casefold() == origin else "Away"
            )
            break
    return changes


def apply(profile, changes, text="", *, confirmed=None, asking="", unresolved=None):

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
    personal_limit = explicit_budget(text)
    if personal_limit is not None:
        raw["budget"] = personal_limit
    elif text and "people" in raw and raw["people"] != profile["people"]:
        raw.pop("budget", None)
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
    patch.pop("task")
    if patch.pop("clarify"):
        raise SettingError(
            "Which trip detail should I change? I've kept the previous settings."
        )
    if "date" in patch and not re.search(r"\bthis weekend\b", text, re.I):
        try:
            if patch["date"].lower() not in ("weekend", "this weekend"):
                date.fromisoformat(patch["date"])
        except ValueError:
            raise SettingError(
                "Please use YYYY-MM-DD for the departure date."
            ) from None
    patch = grounded(profile, patch, text, personal_limit)
    try:
        literal = stated_origin(text, allow_bare=asking == "origin")
    except AmbiguousCity as exc:
        if unresolved is None:
            raise SettingError(str(exc)) from None
        unresolved.append(exc.city)
        patch.pop("origin", None)
        literal = None
    except ValueError as exc:
        raise SettingError(str(exc)) from None
    if literal:
        patch["origin"] = literal
    elif "origin" in patch:
        source = normalize(text)
        key = normalize(patch["origin"])
        # Don't let an invented origin or a destination overwrite the starting point.
        if text and (
            f" {key} " not in f" {source} "
            or (
                asking != "origin"
                and not re.search(
                    r"\b(?:from|based in|live in|located in|starting in|leaving|i am in|i.m in|origin)\b",
                    text,
                    re.I,
                )
            )
        ):
            patch.pop("origin")
        else:
            try:
                patch["origin"] = resolve(patch["origin"])
            except ValueError as exc:
                raise SettingError(str(exc)) from None
    if "date" in patch:
        now = local_today(patch.get("origin", profile.get("origin", ATLANTA)))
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
    if (
        "origin" in patch
        and patch["origin"] != profile.get("origin", ATLANTA)
        and profile.get("destination")
    ):
        patch["destination"] = ""
    patch.update(trip_preferences(text, profile | patch))
    if confirmed is not None:
        confirmed.update(patch)
    return profile | {k: v * 100 if k in MONEY else v for k, v in patch.items()}


def evaluate(p):
    """Check every cash and points combination against the same limits as approval."""
    results, plans = {}, {}
    trips = inventory(p)
    for code in trips:
        for redeem in (False, True):
            if redeem and not trips[code][6]:
                continue
            key = code + ("-award" if redeem else "-cash")
            try:
                plans[key] = quote(code, p, redeem)
                results[key] = plans[key]["total"]
            except ValueError as error:
                results[key] = str(error)
    return results, plans


def availability(p):
    return evaluate(p)[0]
