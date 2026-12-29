"""US postal city lookup and illustrative outings. No live routing or pricing."""

import re
from functools import lru_cache
from math import radians, sin, cos, asin, sqrt, ceil
from statistics import median

import zipcodes

ATLANTA = "Atlanta, GA"
STATES = "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split()


FULL_NAMES = dict(
    zip(
        "Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming|District of Columbia".lower().split(
            "|"
        ),
        STATES,
        strict=True,
    )
)


def normalize(value):
    return " ".join(re.sub(r"[.,]", " ", value).lower().split())


@lru_cache(maxsize=1)
def directory():
    by_zip, names, places = {}, {}, {}
    for row in zipcodes.list_all():
        if (
            row["state"] not in STATES
            or not row["active"]
            or not row["lat"]
            or not row["long"]
        ):
            continue
        city = row["city"] + ", " + row["state"]
        by_zip[row["zip_code"]] = city
        for name in [row["city"], *row["acceptable_cities"]]:
            names.setdefault(normalize(name + " " + row["state"]), set()).add(city)
        places.setdefault(city, []).append(row)
    centers = {}
    for city, rows in places.items():
        standard = [r for r in rows if r["zip_code_type"] == "STANDARD"] or rows
        lat, lon = (median(float(r[key]) for r in standard) for key in ("lat", "long"))
        zone = next(
            (r["timezone"] for r in rows if "/" in r["timezone"]), "America/New_York"
        )
        centers[city] = (lat, lon, zone, len(standard))
        names[normalize(city)] = {city}
    return by_zip, names, centers


class AmbiguousCity(ValueError):
    def __init__(self, city):
        self.city = city.title()
        super().__init__(
            f"Which state is {self.city} in? You can also give a ZIP code."
        )


@lru_cache(maxsize=1)
def city_index():
    # Group postal cities, not ZIPs. Include accepted aliases and deduplicate them.
    index = {}
    for qualified, cities in directory()[1].items():
        name, _, state = qualified.rpartition(" ")
        if name and state.upper() in STATES:
            index.setdefault(name, set()).update(cities)
    return index


def resolve(value):
    key = normalize(value)
    if key in ("atl", "atlanta ga"):
        return ATLANTA
    by_zip, names, _ = directory()
    if key in by_zip:
        return by_zip[key]
    for name, abbr in FULL_NAMES.items():
        if key.endswith(" " + name) and key[: -len(name)] + abbr.lower() in names:
            key = key[: -len(name)] + abbr.lower()
            break
    matches = names.get(key, set())
    if not matches:
        matches = city_index().get(key, set())
        if len(matches) > 1:
            raise AmbiguousCity(key)
    if len(matches) != 1:
        raise ValueError(
            "I couldn't match that location. Check the city name or try a five-digit U.S. ZIP code."
        )
    return next(iter(matches))


def zone(city):
    return "America/New_York" if city == ATLANTA else directory()[2][city][2]


def distance(a, b):
    lat, lon, x, y = map(radians, (*a[:2], *b[:2]))
    return 7918 * asin(
        sqrt(sin((lat - x) / 2) ** 2 + cos(lat) * cos(x) * sin((lon - y) / 2) ** 2)
    )


@lru_cache(maxsize=128)
def samples(origin):
    places = directory()[2]
    home = places[origin]
    # Prefer larger postal centers. Never infer a drive between islands or remote Alaskan communities.
    nearby = []
    if origin[-2:] not in ("AK", "HI"):
        for city, place in places.items():
            if abs(home[0] - place[0]) > 2 or abs(home[1] - place[1]) > 4:
                continue
            miles = distance(home, place)
            if 15 <= miles <= 100:
                nearby.append((-place[3], miles, city))
    nearby.sort()
    trips = {}

    def add(code, city, miles, inside, room, ticket, food, route):
        road = miles * 1.25
        minutes = ceil(road * 60 / 50) + 10 if miles else 20
        gas = ceil(road * 2 * 0.15) if miles else 8
        trips[code] = (
            city,
            minutes,
            *places[city][:2],
            inside,
            gas,
            room,
            ticket,
            food,
            route,
        )

    add(
        "DAY01",
        origin,
        0,
        True,
        0,
        18,
        25,
        "Morning café → indoor activity → lunch → home",
    )
    add("DAY02", origin, 0, False, 0, 0, 16, "Neighborhood walk → picnic → home")
    add(
        "INN01",
        origin,
        0,
        True,
        165,
        20,
        60,
        "Local staycation → indoor activity → dinner → hotel → breakfast",
    )
    for index, (_, miles, city) in enumerate(nearby[:2], 1):
        add(
            f"OUT0{index}",
            city,
            miles,
            False,
            0,
            12,
            30,
            "Explore town on foot → lunch → afternoon walk → home",
        )
        add(
            f"GET0{index}",
            city,
            miles,
            True,
            150 + index * 15,
            25,
            60,
            "Indoor activity → dinner → hotel → brunch next morning",
        )
    return trips


def stated_origin(text, *, allow_bare=False):
    """Recognize literal starting places even if the model misses the field."""
    source = normalize(text.strip().rstrip("!?"))
    match = re.search(
        r"\b(?:from|based in|live in|located in|home in|starting in|leaving|i am in|i.m in|origin) +",
        source,
    )
    words = source[match.end() if match else 0 :].split()
    if not words or re.search(r"\b(?:if|not|maybe|suppose)\b", source):
        return None
    for n in range(min(8, len(words)), 0, -1):
        if not match and n != len(words):
            continue
        value = " ".join(words[:n])
        if not match and not allow_bare and words[-1].upper() not in STATES:
            continue
        # "Springfield in July" does not designate Indiana.
        if (
            n < len(words)
            and words[n - 1] in {"in", "or"}
            and not re.search(r"(?:,\s*(?:in|or)\b|\b(?:IN|OR)\b)", text)
        ):
            continue
        if (
            n < len(words)
            and words[n].upper() in STATES
            and words[n] not in {"in", "or", "me", "hi", "ok"}
        ):
            # Never silently drop an explicit but mismatched state.
            if value in city_index():
                raise ValueError("Please check that city and state or give a ZIP code.")
        try:
            return resolve(value)
        except AmbiguousCity:
            raise
        except ValueError:
            continue
