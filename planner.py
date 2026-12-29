"""Synthetic US inventory. Money is in USD cents unless labeled otherwise."""

import json
import sqlite3
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

import httpx
from locations import ATLANTA, samples


def inventory(profile):
    origin = profile.get("origin", ATLANTA)
    return TRIPS if origin == ATLANTA else samples(origin)


# City, one-way minutes, coordinates, indoor, shared gas/room, individual ticket/meal
TRIPS = {
    "ATL01": (
        "Atlanta",
        25,
        33.75,
        -84.39,
        True,
        12,
        0,
        25,
        22,
        "6 pm gallery tour → 8 pm noodle bar → home",
    ),
    "ATL10": (
        "Atlanta",
        35,
        33.75,
        -84.39,
        False,
        14,
        0,
        0,
        16,
        "5 pm BeltLine walk → 7 pm picnic → home",
    ),
    "HEL01": (
        "Helen",
        105,
        34.70,
        -83.73,
        False,
        44,
        0,
        12,
        32,
        "10 am waterfall walk → 1 pm village lunch → home",
    ),
    "CHA01": (
        "Chattanooga",
        125,
        35.05,
        -85.31,
        True,
        58,
        186,
        45,
        65,
        "Noon aquarium → 6 pm dinner → hotel → brunch next morning",
    ),
    "BLU01": (
        "Blue Ridge",
        100,
        34.86,
        -84.32,
        False,
        46,
        214,
        30,
        55,
        "11 am trail → 4 pm cabin → next morning lakeside breakfast",
    ),
}
# Fictional categories. Percent earned on eligible spend up to remaining cap.
CARDS = {
    "Everyday": ("all", 1),
    "Road": ("gas", 4),
    "Table": ("food", 3),
    "Stay": ("room", 5),
}


def usd(cents):
    return f"${cents / 100:,.2f}"


def reward(category, cents, cards, cap):
    def earned(card):
        kind, rate = CARDS[card]
        if kind == "all" or kind != category:
            return cents // 100
        eligible = min(cents, cap)
        return (eligible * rate + cents - eligible) // 100

    best = max(cards, key=earned, default=None)
    return (best, earned(best)) if best else ("Cash", 0)


def audit(category, dollars, paid_with, profile):
    cents = int(
        Decimal(str(dollars)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP) * 100
    )
    if (
        category not in ("food", "gas", "room", "ticket")
        or paid_with not in profile["cards"]
        or cents < 0
    ):
        raise ValueError("Unknown category, amount or card")
    card, best = reward(category, cents, profile["cards"], profile["cap"])
    actual = reward(category, cents, [paid_with], profile["cap"])[1]
    return (
        f"{card} earns {usd(best)}. Difference from {paid_with} is {usd(best-actual)}."
    )


class OverBudget(ValueError):
    def __init__(self, total, budget):
        super().__init__(
            f"Over budget by {usd(total-budget)} ({usd(total)} per person vs {usd(budget)} limit)"
        )


def quote(code, profile, redeem=False):
    city, minutes, _, _, indoor, gas, room, ticket, food, route = inventory(profile)[
        code
    ]
    people = profile["people"]
    local = city == profile.get("origin", ATLANTA) or (
        city == "Atlanta" and profile.get("origin", ATLANTA) == ATLANTA
    )
    if profile.get("area") == "Away" and local:
        raise ValueError("Local trip excluded")
    if profile.get("area") == "Local" and not local:
        raise ValueError("Outside starting city")
    if profile.get("destination") and city != profile["destination"]:
        raise ValueError("Different destination")
    if minutes > profile["drive"] or (profile["indoor"] and not indoor):
        raise ValueError("Outside driving or indoor limits")
    if profile["duration"] != "Either" and (profile["duration"] == "Overnight") != bool(
        room
    ):
        raise ValueError("Wrong duration")
    if redeem and not profile.get("use_points", True):
        raise ValueError("Points excluded by preference")
    if redeem and (not room or profile["points"] < 15000 or people != 1):
        raise ValueError(
            "Sample room award needs a solo overnight and 15,000 available points"
        )

    def share(dollars):
        return (100 * dollars + people - 1) // people

    original = room
    if room:
        room += profile.get("change", 0)
    costs = dict(
        gas=share(gas),
        room=1500 if redeem else share(room),
        ticket=ticket * 100,
        food=food * 100,
    )
    total = sum(costs.values()) + profile["committed"]
    if total > profile["budget"]:
        raise OverBudget(total, profile["budget"])
    lines, cashback = [], 0
    for item, amount in costs.items():
        if amount:
            card, benefit = reward(item, amount, profile["cards"], profile["cap"])
            lines.append(f"{item.title()} {usd(amount)} · {card} (+{usd(benefit)})")
            cashback += benefit
    delta = share(room) - share(original) if not redeem else 0
    return dict(
        price_change=usd(delta),
        cash_price=usd(total + share(room) - 1500 if redeem else total),
        cash_saved=usd(share(room) - 1500 if redeem else 0),
        points_used=15000 if redeem else 0,
        diet=profile.get("diet", ""),
        code=code,
        city=city,
        origin=profile.get("origin", ATLANTA),
        date=profile["date"],
        minutes=minutes,
        route=route,
        people=people,
        breakdown=lines,
        committed=usd(profile["committed"]),
        total=usd(total),
        budget=usd(profile["budget"]),
        group_budget=usd(profile["budget"] * people),
        # Exact group cost excludes personal commitments and share rounding.
        group_cost=usd(
            100 * gas
            + (1500 if redeem else 100 * room)
            + 100 * people * (ticket + food)
        ),
        remaining=usd(profile["budget"] - total),
        cashback=usd(cashback),
        award=(
            f"15,000 pts at {(room-15)/150:.2f}¢/pt before cashback"
            if redeem
            else "No points"
        ),
    )


def forecast(code, day, profile=None):
    city, _, lat, lon, *_ = inventory(profile or {})[code]
    if not 0 <= (date.fromisoformat(day) - date.today()).days < 16:
        return "Outside forecast window. Prefer indoor or check later."
    for _ in range(2):
        try:
            r = httpx.get(
                "https://api.open-meteo.com/v1/forecast",
                timeout=4,
                params=dict(
                    latitude=lat,
                    longitude=lon,
                    daily="precipitation_probability_max",
                    timezone="auto",
                    start_date=day,
                    end_date=day,
                ),
            )
            r.raise_for_status()
            daily = r.json()["daily"]
            if daily["time"] != [day]:
                continue
            chance = daily["precipitation_probability_max"][0]
            if isinstance(chance, (float, int)) and 0 <= chance <= 100:
                return f"{date.fromisoformat(day):%A}, {day} · maximum rain probability {chance}% · Open-Meteo"
        except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError):
            continue
    return "Forecast unavailable after two attempts. Offer indoor backup."


def saved_rows(db):
    return [
        dict(json.loads(data), id=row_id)
        for row_id, data in db.execute("SELECT id, data FROM plans ORDER BY id DESC")
    ]


def archive(path, record=None):
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS plans (id INTEGER PRIMARY KEY, data TEXT)"
        )
        if record:
            db.execute("INSERT INTO plans(data) VALUES (?)", (json.dumps(record),))
        return saved_rows(db)


def delete_saved(path, expected, *, all_trips=False):
    """Reject stale confirmations, including a reused SQLite row ID."""
    if not all_trips and len(expected) != 1:
        raise ValueError("Select one saved trip.")
    with sqlite3.connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        current = saved_rows(db)
        unchanged = current == expected if all_trips else expected[0] in current
        if not unchanged:
            raise ValueError(
                "Saved trips changed. Please review the list and try again."
            )
        if all_trips:
            db.execute("DELETE FROM plans")
        else:
            db.execute("DELETE FROM plans WHERE id=?", (expected[0]["id"],))
