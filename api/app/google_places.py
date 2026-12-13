"""Google Places API (New) text search for one MLS complex.

The key is read from GOOGLE_MAPS_API_KEY. It is not read from NEXT_PUBLIC_ or
EXPO_PUBLIC_ variables. The key is sent only as the X-Goog-Api-Key header.
It is not put in the URL, the body, a log line, or an exception message.

lookup_mls_complex sends the complex name, city, state, and the word soccer.
lookup_places_text sends the text it is given. A city and state passed to
lookup_places_text bias the request and are not appended to that text.
The first place is the top hit. A later place is not used. The state check
is states_match. A missing state does not pass.
"""

from __future__ import annotations

import os

import httpx

from app.places import SoccerComplexHit, names_match, soccer_complex_query, state_code, states_match

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = "places.id,places.displayName,places.formattedAddress,places.location,places.addressComponents,places.types"
BIAS_RADIUS_METERS = 50000.0
_CITY_POINTS: dict[tuple[str, str], tuple[float, float] | None] = {}
_CITY_TYPES = frozenset(
    {
        "locality",
        "administrative_area_level_1",
        "administrative_area_level_2",
        "administrative_area_level_3",
        "country",
        "postal_code",
        "colloquial_area",
    }
)
_SPECIFIC_VENUE_TYPES = frozenset(
    {
        "sports_complex",
        "stadium",
        "athletic_field",
        "park",
        "school",
        "university",
        "premise",
        "gym",
        "sports_club",
        "sports_activity_location",
    }
)
_ROAD_SUFFIXES = frozenset(
    {
        "street",
        "st",
        "road",
        "rd",
        "drive",
        "dr",
        "lane",
        "ln",
        "trail",
        "trails",
        "trl",
        "circle",
        "cir",
        "court",
        "ct",
        "avenue",
        "ave",
        "boulevard",
        "blvd",
        "way",
        "highway",
        "hwy",
        "parkway",
        "pkwy",
        "terrace",
        "ter",
        "loop",
        "path",
        "pike",
        "alley",
        "aly",
        "crossing",
        "row",
        "trace",
        "pass",
        "route",
        "rte",
        "place",
        "pl",
    }
)
_CARDINALS = frozenset({"n", "s", "e", "w", "north", "south", "east", "west", "ne", "nw", "se", "sw"})


class PlacesUnavailable(Exception):
    """Places could not be called. The message stays empty so the key cannot leak."""


def maps_api_key() -> str:
    """Places key from the API process environment. Public client variables are ignored."""

    return os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()


def clear_city_cache() -> None:
    _CITY_POINTS.clear()


def _text(value: object) -> str:
    if value is None:
        return ""
    return " ".join(str(value).replace("\xa0", " ").split())


def _fold(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else " " for ch in (value or "").casefold())
    return " ".join(cleaned.split())


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number:  # NaN
        return None
    return number


def _post(body: dict) -> dict:
    """POST one Text Search. Failures raise PlacesUnavailable with an empty message."""

    key = maps_api_key()
    if not key:
        raise PlacesUnavailable()
    try:
        response = httpx.post(
            SEARCH_URL,
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": key,
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json=body,
            timeout=12.0,
        )
        if response.status_code >= 400:
            raise PlacesUnavailable()
        payload = response.json()
    except PlacesUnavailable:
        raise
    except Exception:
        raise PlacesUnavailable() from None
    if not isinstance(payload, dict):
        raise PlacesUnavailable()
    return payload


def _types(place: dict) -> set[str]:
    raw = place.get("types")
    if not isinstance(raw, list):
        return set()
    return {str(item).casefold() for item in raw if isinstance(item, str)}


def _component(place: dict, type_name: str) -> str:
    """shortText for a state, longText for a city. Blank when that component is absent."""

    raw = place.get("addressComponents")
    if not isinstance(raw, list):
        return ""
    wanted = type_name.casefold()
    for row in raw:
        if not isinstance(row, dict):
            continue
        labels = row.get("types")
        if not isinstance(labels, list):
            continue
        if wanted not in {str(item).casefold() for item in labels if isinstance(item, str)}:
            continue
        short = _text(row.get("shortText"))
        long = _text(row.get("longText"))
        if wanted == "administrative_area_level_1":
            return short or long
        return long or short
    return ""


def _point(place: dict) -> tuple[float, float] | None:
    location = place.get("location")
    if not isinstance(location, dict):
        return None
    latitude = _number(location.get("latitude"))
    longitude = _number(location.get("longitude"))
    if latitude is None or longitude is None:
        return None
    if latitude < -90 or latitude > 90 or longitude < -180 or longitude > 180:
        return None
    return latitude, longitude


def _display_name(place: dict) -> str:
    raw = place.get("displayName")
    if isinstance(raw, dict):
        return _text(raw.get("text"))
    return _text(raw)


def place_kind(types: set[str]) -> str:
    """``city`` for a locality. ``venue`` for a field, park, or school. Otherwise ``place``."""

    if types & _SPECIFIC_VENUE_TYPES:
        return "venue"
    if types & _CITY_TYPES and "establishment" not in types and "point_of_interest" not in types:
        return "city"
    if "establishment" in types or "point_of_interest" in types:
        return "venue"
    return "place"


def _first_place(payload: dict) -> dict | None:
    places = payload.get("places")
    if not isinstance(places, list) or not places or not isinstance(places[0], dict):
        return None
    return places[0]


def _city_bias(city: str, state: str) -> tuple[float, float] | None:
    """Center of this city in this state. None when Places does not return that city.

    A wrong state is not used as the bias. The field's own state check is unchanged.
    """

    label = " ".join((city or "").split())
    code = state_code(state)
    if not label or code is None:
        return None
    key = (label.casefold(), code)
    if key in _CITY_POINTS:
        return _CITY_POINTS[key]
    payload = _post(
        {
            "textQuery": f"{label}, {code}",
            "pageSize": 1,
            "regionCode": "US",
            "languageCode": "en",
            "includedType": "locality",
            "strictTypeFiltering": True,
        }
    )
    place = _first_place(payload)
    point: tuple[float, float] | None = None
    if place is not None and "locality" in _types(place) and states_match(code, _component(place, "administrative_area_level_1")):
        point = _point(place)
    _CITY_POINTS[key] = point
    return point


def _hit_from_place(place: dict) -> SoccerComplexHit | None:
    point = _point(place)
    if point is None:
        return None
    return SoccerComplexHit(
        name=_display_name(place),
        formatted_address=_text(place.get("formattedAddress")),
        latitude=point[0],
        longitude=point[1],
        place_id=None,
        kind=place_kind(_types(place)),
        state=_component(place, "administrative_area_level_1"),
        city=_component(place, "locality"),
    )


def lookup_places_text(text: str, *, city: str = "", state: str = "") -> SoccerComplexHit | None:
    """Top Places hit for one text query. None when that first place has no point.

    The text is sent as given. City and state are not appended. When both name
    a city in that state, the request is biased to that city. The first place
    is the one Places ranked first. A later place is not used. ``state`` on
    the hit is the administrative area Places returned.
    """

    query = " ".join((text or "").split())
    if not query:
        return None
    bias = None
    if " ".join((city or "").split()) and state_code(state):
        bias = _city_bias(city, state)
    body: dict = {
        "textQuery": query,
        "pageSize": 1,
        "regionCode": "US",
        "languageCode": "en",
    }
    if bias is not None:
        body["locationBias"] = {
            "circle": {
                "center": {"latitude": bias[0], "longitude": bias[1]},
                "radius": BIAS_RADIUS_METERS,
            }
        }
    place = _first_place(_post(body))
    if place is None:
        return None
    return _hit_from_place(place)


def lookup_mls_complex(name: str, city: str, state: str) -> SoccerComplexHit | None:
    """Top Places hit for one complex. None when that first place has no point.

    The text stays the complex name, city, state, and the word soccer. A city
    bias is sent when Places names that city in that state. The first place is
    the one Places ranked first. A later place is not used. ``state`` is the
    administrative area Places returned. It is not read out of the formatted
    address. A different state, a full name, or a blank state is left as sent.
    """

    return lookup_places_text(soccer_complex_query(name, city, state), city=city, state=state)


def _is_street_or_trail(place_name: str) -> bool:
    """True when the place name is a road or a trail."""

    tokens = _fold(place_name).split()
    if not tokens:
        return False
    if tokens[-1] in _ROAD_SUFFIXES:
        return True
    if tokens[-1].isdigit() and any(token in _ROAD_SUFFIXES for token in tokens[:-1]):
        return True
    return any(token.isdigit() for token in tokens) and tokens[-1] in _CARDINALS


def _is_town_or_city_center(place_name: str, city: str, kind: str) -> bool:
    """True when the place is the town or the city, not a field."""

    if kind.casefold() == "city":
        return True
    folded = _fold(place_name)
    if not folded:
        return False
    city_folded = _fold(city)
    if city_folded and folded == city_folded:
        return True
    return any(phrase in folded for phrase in ("town center", "city center", "town centre", "city centre"))


def _address_has_city(city: str, formatted_address: str) -> bool:
    """True when a comma-separated address part names this city."""

    city_norm = _fold(city)
    if not city_norm:
        return False
    for part in (formatted_address or "").split(","):
        text = _fold(part)
        if text == city_norm:
            return True
        if not text.startswith(city_norm + " "):
            continue
        rest = text[len(city_norm) + 1 :]
        first = rest.split()[0] if rest else ""
        if first.isdigit() or state_code(first) is not None:
            return True
    return False


def place_skip_reason(item: dict) -> str | None:
    """Why this place is not the complex. None when it is that complex in that city.

    The place name has to be this complex, and the address has to name its
    city. A street, a trail, a town center, or a city center is not a field.
    """

    place = str(item.get("top_hit_name") or "")
    city = str(item.get("city") or "")
    kind = item.get("geocode_kind")
    kind_text = kind if isinstance(kind, str) else ""
    if _is_street_or_trail(place):
        return "street or trail"
    if _is_town_or_city_center(place, city, kind_text):
        return "town or city center"
    if not names_match(str(item.get("name") or ""), place):
        return "different place"
    if not _address_has_city(city, str(item.get("formatted_address") or "")):
        return "different city"
    return None
