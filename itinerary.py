"""Suggested places only. All costs and reward calculations stay in planner.py."""

import re
from datetime import date, timedelta
from urllib.parse import urlencode

# Offline examples for common demo destinations. Hours and availability can change.
GUIDES = {
    "Tacoma, WA": dict(
        indoor=(
            "Museum of Glass",
            "Start in the Hot Shop to see how glass is shaped, then explore the galleries. Allow two hours.",
        ),
        outdoor=(
            "Point Defiance Park",
            "Walk the waterfront near Owen Beach and look across the sound toward Vashon Island.",
        ),
        meal="The Fish Peddler",
        hotel="Hotel Murano",
        cafe="Art House Cafe",
    ),
    "Olympia, WA": dict(
        indoor=(
            "Washington State Capitol Building",
            "Look up a guided tour of the Legislative Building and its marble rotunda.",
        ),
        outdoor=(
            "Percival Landing Park",
            "Follow the waterfront boardwalk past the marina and public sculptures.",
        ),
        meal="Gardner's Restaurant",
        hotel="DoubleTree by Hilton Olympia",
        cafe="New Moon Cooperative Cafe",
    ),
    "Seattle, WA": dict(
        indoor=(
            "Chihuly Garden and Glass",
            "Allow 90 minutes for the indoor glass galleries and the Glasshouse.",
        ),
        outdoor=(
            "Olympic Sculpture Park",
            "Follow the sculpture paths downhill for views of Elliott Bay.",
        ),
        meal="Toulouse Petit Kitchen & Lounge",
        hotel="The Maxwell Hotel",
        cafe="The 5 Point Cafe",
    ),
    "Atlanta": dict(
        indoor=(
            "High Museum of Art",
            "Pick two galleries to explore before dinner. Check late opening days first.",
        ),
        outdoor=(
            "Atlanta BeltLine Eastside Trail",
            "Start near Ponce City Market and walk toward Historic Fourth Ward Park.",
        ),
        meal="Eight Sushi Lounge",
        cafe="Ponce City Market",
    ),
    "Chattanooga": dict(
        indoor=(
            "Tennessee Aquarium",
            "Start at River Journey, then visit Ocean Journey. Allow three hours for both buildings.",
        ),
        meal="Public House Chattanooga",
        hotel="The Read House",
        cafe="Bluegrass Grill",
    ),
    "Helen": dict(
        outdoor=(
            "Anna Ruby Falls",
            "Follow the paved trail to the twin waterfalls. Check trail access before driving up.",
        ),
        meal="Bodensee Restaurant",
    ),
    "Blue Ridge": dict(
        outdoor=(
            "Lake Blue Ridge Recreation Area",
            "Walk the lakeside trail before heading to your lodging.",
        ),
        meal="Harvest on Main",
        cafe="Mercier Orchards",
    ),
}
STATES = {"Atlanta": "GA", "Helen": "GA", "Blue Ridge": "GA", "Chattanooga": "TN"}


def clean_name(value):
    # Only plain names may become labels. Links and times always come from Python.
    if (
        isinstance(value, str)
        and re.fullmatch(r"[\w &'’.,()+–-]{2,75}", value.strip())
        and value.strip()[0].isalnum()
    ):
        return value.strip()
    return ""


def schedule(plan, trip, ideas):
    city = plan["city"]
    location = f"{city}, {STATES[city]}" if city in STATES else city
    guide = GUIDES.get(city, {})
    indoor, overnight = trip[4], bool(trip[6])
    day = date.fromisoformat(plan["date"])
    stops = []

    def add(time, role, label, search, tip="", tomorrow=False):
        preference = "activity" if role in ("indoor", "outdoor") else role
        example = None if preference in ideas.get("tailored", []) else guide.get(role)
        if isinstance(example, tuple):
            example, tip = example
        name = example or clean_name(ideas.get(role))
        diet = plan.get("diet")
        if diet and role in ("meal", "cafe"):
            # Never silently substitute the generic guide or an unchecked model suggestion.
            options = {
                "Tacoma, WA": "Quickie Too",
                "Seattle, WA": "Cafe Flora",
                "Atlanta": "Slutty Vegan",
                "Chattanooga": "Cashew",
            }
            example = (
                options.get(city) if role == "meal" and diet == "Vegetarian" else None
            )
            name = example or ""
            search = f"{diet.lower()} {search}"
            label = f"{diet} {label.lower()}"
            tip = f"Check the {diet.lower()} menu and hours for this meal before heading over."
        query = f"{name or search}, {location}"
        link = "https://www.google.com/maps/search/?" + urlencode(
            {"api": 1, "query": query}
        )
        stops.append(
            dict(
                date=str(day + timedelta(days=int(tomorrow))),
                time=time,
                label=label,
                place=name or f"Find {search} in {location}",
                tip=tip,
                map_url=link,
                source="guide" if example else "model" if name else "search",
            )
        )

    if plan["code"] == "DAY01":
        add("9:00 AM", "cafe", "Coffee", "cafés")
    evening = plan["code"] in ("ATL01", "ATL10")
    add(
        "4:00 PM" if evening else "12:00 PM" if overnight else "10:00 AM",
        "indoor" if indoor else "outdoor",
        "Explore" if indoor else "Walk",
        "museums" if indoor else "walking trails",
        (
            "Set aside 90 minutes for an indoor visit."
            if indoor
            else "Allow an hour for the walk and check trail conditions first."
        ),
    )
    if overnight:
        add(
            "4:00 PM",
            "hotel",
            "Check in",
            "lodging",
            "Confirm check-in time and parking with the property.",
        )
        add("6:30 PM", "meal", "Dinner", "restaurants")
        add(
            "9:30 AM",
            "cafe",
            "Brunch",
            "breakfast restaurants",
            "Leave time for checkout before driving home.",
            True,
        )
    elif plan["code"] in ("DAY02", "ATL10"):
        add("6:00 PM" if evening else "12:00 PM", "cafe", "Pick up a picnic", "delis")
    else:
        add(
            "6:30 PM" if evening else "12:30 PM",
            "meal",
            "Dinner" if evening else "Lunch",
            "restaurants",
        )
    return stops
