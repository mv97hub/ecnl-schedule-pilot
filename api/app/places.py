"""Geoapify lookups for one field point and for hotel, restaurant, or hangout tips.

The key is read from GEOAPIFY_API_KEY. Requests send the query and the field
point. The account id, email, and display name are not sent. A home-address
lookup sends that street address and nothing else. The key is not logged and
is not returned.

A name search uses one category per request. Geoapify's name filter returns
no places when several categories are sent together.
"""

from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

import httpx

PROVIDER = "geoapify"
GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"
PLACES_URL = "https://api.geoapify.com/v2/places"
DETAILS_URL = "https://api.geoapify.com/v2/place-details"
SEARCH_RADIUS_METERS = 40234  # 25 miles
SUGGEST_LIMIT = 5
# Geoapify's name filter only looks at a window that grows with limit. At 5,
# "Island Wing" misses Island Wing Company Grill & Bar, 12 miles from the
# Veterans Park pin. 20 returns that match. The response still keeps 5.
PLACES_NAME_LIMIT = 20
MIN_QUERY_CHARS = 3
NEAR_MILES = 25.0
FIELD_NEAR_CITY_MILES = 25.0
PIN_RULE_MATCH = "name-state-city-v1"
PIN_RULE_MISS = "miss"
PIN_RULE_ADMIN = "admin"
PIN_RULE_MAPS = "maps-mismatch"
PIN_RULE_MAPS_FAILED = "maps-failed"
PIN_RULE_MAPS_RESULT = "maps-result"
PIN_RULE_MANUAL = "manual"
_CITY_POINTS: dict[tuple[str, str], tuple[float, float] | None] = {}
_STATE_POINTS: dict[str, tuple[float, float] | None] = {}
PLACE_LIMIT = 30
PLACE_WINDOW_SECONDS = 10 * 60

_HOTEL_CATEGORIES = ("accommodation.hotel", "accommodation.motel", "accommodation.guest_house")
_FOOD_CATEGORIES = ("catering.restaurant", "catering.fast_food", "catering.cafe")
_HANGOUT_CATEGORIES = ("catering.cafe", "catering.ice_cream", "commercial.shopping_mall")
_HOTEL_PREFIXES = _HOTEL_CATEGORIES
_FOOD_PREFIXES = _FOOD_CATEGORIES
_HANGOUT_PREFIXES = _HANGOUT_CATEGORIES
_PLACE_ID = re.compile(r"^[A-Za-z0-9]{8,512}$")
_LOCK = threading.Lock()
_HITS: dict[int, list[float]] = {}


class PlacesUnavailable(Exception):
    """Geoapify could not be called. The message stays empty so the key cannot leak."""


class PlacesBusy(Exception):
    """This account used its place-lookup allowance for the current window."""


@dataclass(frozen=True)
class GeocodeHit:
    place_id: str | None
    formatted_address: str
    latitude: float
    longitude: float
    kind: str = "place"


@dataclass(frozen=True)
class PlaceSuggestionHit:
    place_id: str
    name: str
    formatted_address: str
    street: str
    city: str
    state: str
    postal_code: str
    latitude: float | None = None
    longitude: float | None = None


@dataclass(frozen=True)
class PlaceHit:
    place_id: str
    name: str
    formatted_address: str
    latitude: float
    longitude: float
    categories: tuple[str, ...]


def reset_place_rate_limit() -> None:
    with _LOCK:
        _HITS.clear()
        _CITY_POINTS.clear()


def claim_place_slot(user_id: int) -> None:
    """Count one outbound Geoapify call for this account. Raise when the window is full."""

    moment = time.monotonic()
    with _LOCK:
        recent = [stamp for stamp in _HITS.get(user_id, []) if moment - stamp < PLACE_WINDOW_SECONDS]
        if len(recent) >= PLACE_LIMIT:
            _HITS[user_id] = recent
            raise PlacesBusy()
        recent.append(moment)
        _HITS[user_id] = recent


def clean_place_id(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if _PLACE_ID.fullmatch(text) is None:
        raise ValueError("invalid place id")
    return text


def category_fits(category: str, labels: tuple[str, ...]) -> bool:
    """True when details omit categories, or one label is lodging or food for this tip."""

    if not labels:
        return True
    prefixes = (
        _HOTEL_PREFIXES
        if category == "HOTEL"
        else _FOOD_PREFIXES
        if category == "RESTAURANT"
        else _HANGOUT_PREFIXES
        if category == "COFFEE_GAP"
        else ()
    )
    if not prefixes:
        return False
    for label in labels:
        for prefix in prefixes:
            if label == prefix or label.startswith(f"{prefix}."):
                return True
    return False


def miles_between(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius_miles = 3958.8
    phi1, phi2 = radians(lat1), radians(lat2)
    delta_phi = radians(lat2 - lat1)
    delta_lng = radians(lng2 - lng1)
    chord = sin(delta_phi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(delta_lng / 2) ** 2
    return 2 * radius_miles * asin(min(1.0, sqrt(chord)))


def geocode_street_address(street: str, unit: str, city: str, state: str, postal_code: str) -> tuple[float, float] | None:
    """One point for a saved home address. None when Geoapify has no match.

    Sends the street address only. Does not send an account id, email, or name.
    """

    parts = [street.strip(), unit.strip(), city.strip(), f"{state.strip()} {postal_code.strip()}".strip()]
    text = ", ".join(part for part in parts if part)
    if not text:
        return None
    rows = _geocode_rows(text, "1")
    if not rows or not isinstance(rows[0], dict):
        return None
    hit = _geocode_hit(rows[0])
    if hit is None:
        return None
    return hit.latitude, hit.longitude


def geocode_complex(name: str, city: str, state: str) -> GeocodeHit | None:
    """One point for a complex name, city, and state. None when Geoapify has no match."""

    if not str(city or "").strip() or not str(state or "").strip():
        return None
    payload = _get(
        GEOCODE_URL,
        {
            "text": f"{name}, {city}, {state}",
            "format": "json",
            "limit": "1",
            "filter": "countrycode:us",
            "lang": "en",
        },
    )
    results = payload.get("results")
    if not isinstance(results, list) or not results:
        return None
    row = results[0]
    if not isinstance(row, dict):
        return None
    return _geocode_hit(row)


def geocode_venue(name: str, city: str, state: str) -> GeocodeHit | None:
    """Saved map pin for one field. None when no result passes the field checks.

    The tip form still uses ``geocode_complex``. A miss is not a verified absence.
    A venue with no city or no state is not sent to Geoapify.
    """

    if not str(city or "").strip() or not str(state or "").strip():
        return None
    return lookup_field_pin(name, city, state).hit


def singular_place_query(query: str) -> str | None:
    """Drop a trailing s so "Island Wings" can match "Island Wing Company".

    Geoapify's name filter is a substring check. "Wings" is not contained in
    "Wing". A second search uses the shorter form only when the typed text
    finds nothing. Words of four letters or fewer, and words ending in ss,
    stay as typed.
    """

    changed = False
    stems: list[str] = []
    for word in query.split(" "):
        if len(word) >= 5 and word.isalpha() and word.endswith("s") and not word.endswith("ss"):
            stems.append(word[:-1])
            changed = True
        else:
            stems.append(word)
    if not changed:
        return None
    return " ".join(stems)


def suggest_places(query: str, category: str, latitude: float, longitude: float) -> list[PlaceSuggestionHit]:
    """Places whose names contain the typed text, inside twenty-five miles of the field.

    Each lodging, food, or hangout category is a separate request. One combined
    category list makes Geoapify's name filter return an empty collection.
    The request asks for more rows than we show, because a small limit drops a
    matching place that sits farther out in the circle. When the typed name
    finds nothing, one more pass drops a trailing s ("Island Wings" to
    "Island Wing").
    """

    labels = (
        _HOTEL_CATEGORIES
        if category == "HOTEL"
        else _FOOD_CATEGORIES
        if category == "RESTAURANT"
        else _HANGOUT_CATEGORIES
        if category == "COFFEE_GAP"
        else ()
    )
    if not labels:
        return []
    point = f"{longitude:.6f},{latitude:.6f}"
    circle = f"circle:{point},{SEARCH_RADIUS_METERS}"
    bias = f"proximity:{point}"
    ranked = _ranked_places(query, labels, circle, bias)
    if not ranked:
        singular = singular_place_query(query)
        if singular is not None and singular.casefold() != query.casefold():
            ranked = _ranked_places(singular, labels, circle, bias)
    return _suggestions({"features": [feature for _, _, feature in ranked]})


def _ranked_places(
    query: str, labels: tuple[str, ...], circle: str, bias: str
) -> list[tuple[float, int, dict]]:
    ranked: list[tuple[float, int, dict]] = []
    order = 0
    for label in labels:
        payload = _get(
            PLACES_URL,
            {
                "categories": label,
                "name": query,
                "filter": circle,
                "bias": bias,
                "limit": str(PLACES_NAME_LIMIT),
                "lang": "en",
            },
        )
        features = payload.get("features")
        if not isinstance(features, list):
            continue
        for feature in features:
            if not isinstance(feature, dict):
                continue
            props = feature.get("properties")
            distance = _number(props.get("distance")) if isinstance(props, dict) else None
            ranked.append((distance if distance is not None else 1e12, order, feature))
            order += 1
    ranked.sort(key=lambda item: (item[0], item[1]))
    return ranked


def retrieve_place(place_id: str) -> PlaceHit | None:
    """Details for one picked place. The stored address comes from this response."""

    payload = _get(DETAILS_URL, {"id": place_id, "features": "details", "lang": "en"})
    feature = _details_feature(payload)
    if feature is None:
        return None
    props = feature.get("properties")
    if not isinstance(props, dict):
        return None
    name = _text(props.get("name")) or _text(props.get("address_line1"))
    address = _formatted(props)
    coords = _coordinates(props, feature)
    if not name or not address or coords is None:
        return None
    returned: str | None = None
    raw_id = _text(props.get("place_id"))
    if raw_id:
        try:
            returned = clean_place_id(raw_id)
        except ValueError:
            returned = None
    try:
        stored_id = returned or clean_place_id(place_id)
    except ValueError:
        return None
    if stored_id is None:
        return None
    latitude, longitude = coords
    return PlaceHit(
        place_id=stored_id,
        name=name[:200],
        formatted_address=address[:500],
        latitude=latitude,
        longitude=longitude,
        categories=_categories(props.get("categories")),
    )


def _api_key() -> str:
    key = os.environ.get("GEOAPIFY_API_KEY", "").strip()
    if not key:
        raise PlacesUnavailable()
    return key


def _get(url: str, params: dict[str, str]) -> dict:
    """GET Geoapify. Failures raise PlacesUnavailable with an empty message."""

    query = dict(params)
    query["apiKey"] = _api_key()
    try:
        response = httpx.get(url, params=query, timeout=8.0)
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


_VENUE_TYPES = frozenset({"amenity", "building"})
_CENTROID_TYPES = frozenset({"city", "county", "state", "country"})
_CITY_TYPES = _CENTROID_TYPES | frozenset({"postcode"})
_VENUE_PREFIXES = ("leisure", "sport", "tourism", "entertainment", "natural", "building")
_NAME_STOP = frozenset(
    {
        "park",
        "parks",
        "field",
        "fields",
        "regional",
        "sports",
        "sport",
        "complex",
        "stadium",
        "center",
        "centre",
        "county",
        "the",
        "of",
        "and",
        "at",
        "fc",
        "soccer",
        "club",
        "national",
        "high",
        "school",
        "athletic",
        "athletics",
        "recreation",
        "community",
        "youth",
    }
)
_STATE_NAMES = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "district of columbia": "DC",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
}
_STATE_BY_CODE = {code: name for name, code in _STATE_NAMES.items()}


def _category_text(row: dict) -> str:
    parts: list[str] = []
    for key in ("category", "categories"):
        value = row.get(key)
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            parts.extend(str(part) for part in value)
    return " ".join(parts).casefold()


def geocode_kind(row: dict) -> str:
    """``venue`` for a park, building, or amenity; ``city`` for a city or county centroid."""

    result_type = (_text(row.get("result_type")) or "").casefold()
    category = _category_text(row)
    labels = category.split()
    if result_type in _VENUE_TYPES or any(label.startswith(prefix) for label in labels for prefix in _VENUE_PREFIXES):
        return "venue"
    if result_type in _CITY_TYPES:
        return "city"
    return "place"


def _normalize_name(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else " " for ch in value.casefold())
    return " ".join(cleaned.split())


def names_match(field_name: str, result_name: str) -> bool:
    """True when the result is this field, not merely another sports complex."""

    field = _normalize_name(field_name)
    result = _normalize_name(result_name)
    if not field or not result:
        return False
    if field in result or (len(result) >= 8 and result in field):
        return True
    field_tokens = [token for token in field.split() if token not in _NAME_STOP and len(token) > 2]
    result_tokens = [token for token in result.split() if token not in _NAME_STOP and len(token) > 2]
    if not field_tokens or not result_tokens:
        return False
    return all(any(token == other or token in other or other in token for other in result_tokens) for token in field_tokens)


def state_code(value: str | None) -> str | None:
    """Two-letter US state code. A full name or a US-XX code counts. Case does not."""

    raw = " ".join((value or "").replace("\xa0", " ").split())
    if not raw:
        return None
    upper = raw.upper()
    if len(upper) == 2 and upper.isalpha():
        return upper
    if upper.startswith("US-") and len(upper) == 5 and upper[3:].isalpha():
        return upper[3:]
    return _STATE_NAMES.get(raw.casefold())


def states_match(wanted: str | None, found: str | None) -> bool:
    """True when both values name the same state."""

    left = state_code(wanted)
    right = state_code(found)
    return left is not None and left == right


def result_state(row: dict) -> str | None:
    for key in ("state_code", "state"):
        found = state_code(_text(row.get(key)))
        if found:
            return found
    return None


def _result_state_label(row: dict) -> str:
    """State text Geoapify returned. A code stays as sent. A missing state is blank."""

    for key in ("state_code", "state"):
        raw = _text(row.get(key))
        if raw:
            return raw
    return ""


def is_centroid(row: dict) -> bool:
    return (_text(row.get("result_type")) or "").casefold() in _CENTROID_TYPES


def is_field_venue(row: dict) -> bool:
    if is_centroid(row):
        return False
    result_type = (_text(row.get("result_type")) or "").casefold()
    if result_type in _VENUE_TYPES:
        return True
    category = _category_text(row)
    return any(category.startswith(prefix) or f" {prefix}" in f" {category}" for prefix in ("leisure", "sport", "stadium", "park"))


def field_result_passes(row: dict, name: str, state: str, city_lat: float, city_lng: float) -> bool:
    """A pin must match the field name and state, sit near that city, and not be a centroid."""

    if is_centroid(row) or not is_field_venue(row):
        return False
    if result_state(row) != state.strip().upper():
        return False
    if not names_match(name, _text(row.get("name"))):
        return False
    latitude = _number(row.get("lat"))
    longitude = _number(row.get("lon"))
    if latitude is None or longitude is None:
        return False
    return miles_between(latitude, longitude, city_lat, city_lng) <= FIELD_NEAR_CITY_MILES


def _pin_rank(row: dict) -> int:
    category = _category_text(row)
    if any(hint in category for hint in ("sport", "leisure.park", "stadium")):
        return 0
    return 1


def choose_field_pin(
    results: list,
    name: str,
    state: str,
    city_lat: float,
    city_lng: float,
) -> GeocodeHit | None:
    """Pick a passing park, stadium, or sports complex. None when every result fails."""

    best: tuple[int, int, GeocodeHit] | None = None
    for index, row in enumerate(results):
        if not isinstance(row, dict) or not field_result_passes(row, name, state, city_lat, city_lng):
            continue
        hit = _geocode_hit(row)
        if hit is None:
            continue
        rank = _pin_rank(row)
        if best is None or (rank, index) < (best[0], best[1]):
            best = (rank, index, hit)
    return None if best is None else best[2]


@dataclass(frozen=True)
class FieldLookup:
    hit: GeocodeHit | None
    outcome: str


def _geocode_rows(text: str, limit: str, bias: tuple[float, float] | None = None) -> list:
    params = {
        "text": text,
        "format": "json",
        "limit": limit,
        "filter": "countrycode:us",
        "lang": "en",
    }
    if bias is not None:
        params["bias"] = f"proximity:{bias[1]:.6f},{bias[0]:.6f}"
    payload = _get(GEOCODE_URL, params)
    results = payload.get("results")
    return results if isinstance(results, list) else []


def _pick_typed_point(
    rows: list,
    state: str | None,
    bias: tuple[float, float] | None,
    *,
    skip_centroid: bool = False,
) -> tuple[float, float] | None:
    """Prefer a street or building in the venue's state, nearest the field when we have a pin."""

    ranked: list[tuple[int, float, float, float]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        hit = _geocode_hit(row)
        if hit is None:
            continue
        if state:
            found = result_state(row)
            if found and found != state:
                continue
        centroid = 1 if is_centroid(row) else 0
        if skip_centroid and centroid:
            continue
        distance = miles_between(bias[0], bias[1], hit.latitude, hit.longitude) if bias else 0.0
        ranked.append((centroid, distance, hit.latitude, hit.longitude))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (item[0], item[1]))
    centroid, distance, latitude, longitude = ranked[0]
    if bias is not None and centroid and distance > NEAR_MILES:
        return None
    return latitude, longitude


def geocode_typed_tip(
    address: str,
    title: str,
    city: str,
    state: str,
    bias: tuple[float, float] | None = None,
) -> tuple[float, float] | None:
    """Geocode the typed address, then the tip name at the field's city when that misses.

    A misspelled city can still land on the business when the name and the venue
    city resolve. None when both lookups miss. A provider failure still raises.
    """

    text = " ".join(address.split())
    if not text:
        return None
    wanted = state.strip().upper() if state and state.strip() else None
    address_rows = _geocode_rows(text, "5", bias)
    point = _pick_typed_point(address_rows, wanted, bias, skip_centroid=True)
    if point is not None:
        return point
    fallback = ", ".join(part for part in (" ".join(title.split()), city.strip(), state.strip()) if part)
    if fallback and fallback.casefold() != text.casefold():
        named = _pick_typed_point(_geocode_rows(fallback, "5", bias), wanted, bias, skip_centroid=True)
        if named is not None:
            return named
    return _pick_typed_point(address_rows, wanted, bias)


def geocode_city_point(city: str, state: str) -> tuple[float, float] | None:
    """Reference point for the named city. Not a field pin."""

    key = (" ".join(city.split()).casefold(), state.strip().upper())
    with _LOCK:
        if key in _CITY_POINTS:
            return _CITY_POINTS[key]
    point: tuple[float, float] | None = None
    wanted = key[1]
    for row in _geocode_rows(f"{city}, {state}", "5"):
        if not isinstance(row, dict) or result_state(row) != wanted:
            continue
        if (_text(row.get("result_type")) or "").casefold() != "city":
            continue
        latitude = _number(row.get("lat"))
        longitude = _number(row.get("lon"))
        if latitude is None or longitude is None or not _valid(latitude, longitude):
            continue
        point = (latitude, longitude)
        break
    with _LOCK:
        _CITY_POINTS[key] = point
    return point


def geocode_state_point(state: str) -> tuple[float, float] | None:
    """Reference point for one state. Not a field pin."""

    code = state_code(state)
    if code is None:
        return None
    with _LOCK:
        if code in _STATE_POINTS:
            return _STATE_POINTS[code]
    point: tuple[float, float] | None = None
    for row in _geocode_rows(_STATE_BY_CODE.get(code, code), "5"):
        if not isinstance(row, dict) or result_state(row) != code:
            continue
        if (_text(row.get("result_type")) or "").casefold() != "state":
            continue
        latitude = _number(row.get("lat"))
        longitude = _number(row.get("lon"))
        if latitude is None or longitude is None or not _valid(latitude, longitude):
            continue
        point = (latitude, longitude)
        break
    with _LOCK:
        _STATE_POINTS[code] = point
    return point


def lookup_field_pin(name: str, city: str, state: str) -> FieldLookup:
    """One Geoapify pass for a field. A failed check leaves the pin unset."""

    city_point = geocode_city_point(city, state)
    if city_point is None:
        return FieldLookup(None, "no-city")
    results = _geocode_rows(f"{name}, {city}, {state}", "8")
    hit = choose_field_pin(results, name, state, city_point[0], city_point[1])
    if hit is None:
        return FieldLookup(None, "rejected")
    return FieldLookup(hit, "accepted")


def soccer_complex_query(name: str, city: str, state: str) -> str:
    """Text sent to Geoapify: complex name, city, state, and the word soccer."""

    parts = (
        " ".join((name or "").split()),
        " ".join((city or "").split()),
        " ".join((state or "").split()),
        "soccer",
    )
    return ", ".join(part for part in parts if part)


@dataclass(frozen=True)
class SoccerComplexHit:
    name: str
    formatted_address: str
    latitude: float
    longitude: float
    place_id: str | None
    kind: str
    state: str = ""


def lookup_soccer_complex(name: str, city: str, state: str) -> SoccerComplexHit | None:
    """Top Geoapify geocode hit for one complex. None when that first row has no point.

    The text stays the complex name, city, state, and the word soccer. The
    request also sends a proximity bias at that city, the location parameter
    this client already supports. The first result is the one Geoapify ranked
    first. A later row is not used. `state` is the provider's state and may
    be a different state, a full name, or blank. This does not apply the park
    or distance checks used for an automatic field pin.
    """

    point = None
    code = state_code(state)
    if " ".join((city or "").split()) and code:
        point = geocode_city_point(city, code)
    rows = _geocode_rows(soccer_complex_query(name, city, state), "1", point)
    if not rows or not isinstance(rows[0], dict):
        return None
    row = rows[0]
    hit = _geocode_hit(row)
    if hit is None:
        return None
    return SoccerComplexHit(
        name=_text(row.get("name")),
        formatted_address=hit.formatted_address,
        latitude=hit.latitude,
        longitude=hit.longitude,
        place_id=hit.place_id,
        kind=hit.kind,
        state=_result_state_label(row),
    )


def soccer_home_team_query(name: str, home_team: str) -> str:
    """Text sent to Geoapify: cleaned complex name, home team, and the word soccer."""

    parts = (
        " ".join((name or "").split()),
        " ".join((home_team or "").split()),
        "soccer",
    )
    return ", ".join(part for part in parts if part)


@dataclass(frozen=True)
class SoccerHomeTeamHit:
    name: str
    formatted_address: str
    city: str
    state: str
    latitude: float
    longitude: float
    place_id: str | None
    kind: str


def lookup_soccer_home_team(name: str, home_team: str, state: str = "") -> SoccerHomeTeamHit | None:
    """Top hit for a complex that has no city. None when that first row has no point.

    The text is the complex name, the home team, and the word soccer. It does
    not include a city. When `state` names a state, the request is biased to
    that state. The first result is the one Geoapify ranked first. `state` on
    the hit is the provider's state and may not match.
    """

    point = geocode_state_point(state) if state_code(state) else None
    rows = _geocode_rows(soccer_home_team_query(name, home_team), "1", point)
    if not rows or not isinstance(rows[0], dict):
        return None
    row = rows[0]
    hit = _geocode_hit(row)
    if hit is None:
        return None
    return SoccerHomeTeamHit(
        name=_text(row.get("name")),
        formatted_address=hit.formatted_address,
        city=_text(row.get("city")),
        state=_result_state_label(row),
        latitude=hit.latitude,
        longitude=hit.longitude,
        place_id=hit.place_id,
        kind=hit.kind,
    )


@dataclass(frozen=True)
class NamedFieldLookup:
    hit: GeocodeHit | None
    city: str
    state: str
    outcome: str


def _result_city(row: dict) -> str:
    return _text(row.get("city"))


def lookup_club_city(club_name: str, conference: str) -> tuple[str, str] | None:
    """City and state from the first result for the club plus its conference.

    The query is the club name and the conference, nothing else. A later row
    is not used. A first result with no city or no state leaves the place blank.
    """

    text = " ".join(f"{club_name} {conference}".split())
    if not text:
        return None
    rows = _geocode_rows(text, "5")
    if not rows or not isinstance(rows[0], dict):
        return None
    city = " ".join(_result_city(rows[0]).split())
    state = result_state(rows[0]) or ""
    if not city or not state:
        return None
    return city[:80], state[:2]


def lookup_named_field(name: str) -> NamedFieldLookup:
    """Find one park, stadium, or school from the field name alone.

    A city, county, or state centroid is ignored. Two matches in different
    states, or more than 25 miles apart, stay unresolved. This does not fall
    back to the city center.
    """

    label = " ".join((name or "").split())
    if not label or label.casefold() == "tbd":
        return NamedFieldLookup(None, "", "", "rejected")
    passing: list[tuple[int, dict, str, str, float, float, GeocodeHit]] = []
    for index, row in enumerate(_geocode_rows(label, "8")):
        if not isinstance(row, dict) or is_centroid(row) or not is_field_venue(row):
            continue
        if not names_match(label, _text(row.get("name"))):
            continue
        state = result_state(row)
        city = _result_city(row)
        if not state or not city:
            continue
        latitude = _number(row.get("lat"))
        longitude = _number(row.get("lon"))
        if latitude is None or longitude is None or not _valid(latitude, longitude):
            continue
        hit = _geocode_hit(row)
        if hit is None or hit.kind == "city":
            continue
        passing.append((index, row, city, state, latitude, longitude, hit))
    if not passing:
        return NamedFieldLookup(None, "", "", "rejected")
    passing.sort(key=lambda item: (_pin_rank(item[1]), item[0]))
    _index, _row, city, state, latitude, longitude, hit = passing[0]
    for other in passing[1:]:
        if other[3] != state or miles_between(latitude, longitude, other[4], other[5]) > FIELD_NEAR_CITY_MILES:
            return NamedFieldLookup(None, "", "", "ambiguous")
    return NamedFieldLookup(hit, city, state, "accepted")


def _geocode_hit(row: dict) -> GeocodeHit | None:
    latitude = _number(row.get("lat"))
    longitude = _number(row.get("lon"))
    address = _text(row.get("formatted"))
    if latitude is None or longitude is None or not address or not _valid(latitude, longitude):
        return None
    place_id = _text(row.get("place_id"))
    stored_id: str | None = None
    if place_id:
        try:
            stored_id = clean_place_id(place_id)
        except ValueError:
            stored_id = None
    return GeocodeHit(
        place_id=stored_id,
        formatted_address=address[:500],
        latitude=latitude,
        longitude=longitude,
        kind=geocode_kind(row),
    )


def _suggestions(payload: dict) -> list[PlaceSuggestionHit]:
    features = payload.get("features")
    if not isinstance(features, list):
        return []
    found: list[PlaceSuggestionHit] = []
    seen: set[str] = set()
    for feature in features:
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties")
        if not isinstance(props, dict):
            continue
        place_id = _text(props.get("place_id"))
        name = _text(props.get("name")) or _text(props.get("address_line1"))
        address = _formatted(props)
        if not place_id or not name or not address:
            continue
        try:
            cleaned = clean_place_id(place_id)
        except ValueError:
            continue
        if cleaned is None or cleaned in seen:
            continue
        seen.add(cleaned)
        street, city, state, postal = _address_parts(props, name)
        found.append(
            PlaceSuggestionHit(
                place_id=cleaned,
                name=name[:200],
                formatted_address=address[:500],
                street=street,
                city=city,
                state=state,
                postal_code=postal,
                latitude=_number(props.get("lat")),
                longitude=_number(props.get("lon")),
            )
        )
        if len(found) >= SUGGEST_LIMIT:
            break
    return found


def _details_feature(payload: dict) -> dict | None:
    features = payload.get("features")
    if not isinstance(features, list):
        return None
    fallback: dict | None = None
    for feature in features:
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties")
        if not isinstance(props, dict):
            continue
        if fallback is None:
            fallback = feature
        if props.get("feature_type") == "details":
            return feature
    return fallback


def _same(left: str, right: str) -> bool:
    return bool(left) and bool(right) and left.casefold() == right.casefold()


def _without_leading_name(value: str, name: str) -> str:
    text = value.strip()
    if name and text.casefold().startswith(name.casefold()):
        return text[len(name) :].lstrip(" ,")
    return text


def _street_line(props: dict, name: str) -> str:
    """The street only. Geoapify puts the business name in address_line1 for a place."""

    housenumber = _text(props.get("housenumber"))
    street_name = _text(props.get("street"))
    composed = " ".join(part for part in (housenumber, street_name) if part)
    if composed and not _same(composed, name):
        return composed[:160]
    line1 = _text(props.get("address_line1"))
    if line1 and not _same(line1, name):
        return line1[:160]
    city = _text(props.get("city")) or _text(props.get("town")) or _text(props.get("village"))
    for source in (_text(props.get("address_line2")), _without_leading_name(_text(props.get("formatted")), name)):
        first = source.split(",")[0].strip() if source else ""
        if not first or _same(first, name) or _same(first, city):
            continue
        return first[:160]
    return ""


def _address_parts(props: dict, name: str) -> tuple[str, str, str, str]:
    city = _text(props.get("city")) or _text(props.get("town")) or _text(props.get("village"))
    code = _text(props.get("state_code"))
    state = code.upper() if code else _text(props.get("state"))
    postal = _text(props.get("postcode"))
    return _street_line(props, name), city[:80], state[:40], postal[:20]


def _formatted(props: dict) -> str:
    formatted = _text(props.get("formatted"))
    if formatted:
        return formatted
    line1 = _text(props.get("address_line1"))
    line2 = _text(props.get("address_line2"))
    return ", ".join(part for part in (line1, line2) if part)


def _coordinates(props: dict, feature: dict) -> tuple[float, float] | None:
    latitude = _number(props.get("lat"))
    longitude = _number(props.get("lon"))
    if latitude is None or longitude is None:
        geometry = feature.get("geometry")
        coords = geometry.get("coordinates") if isinstance(geometry, dict) else None
        if isinstance(coords, list) and len(coords) >= 2:
            longitude = _number(coords[0])
            latitude = _number(coords[1])
    if latitude is None or longitude is None or not _valid(latitude, longitude):
        return None
    return latitude, longitude


def _categories(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, list):
        parts = [str(part) for part in value]
    else:
        return ()
    return tuple(part.strip() for part in parts if part.strip())


def _text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _valid(latitude: float, longitude: float) -> bool:
    return -90 <= latitude <= 90 and -180 <= longitude <= 180
