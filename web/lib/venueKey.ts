/** Same field split as `split_venue` / `clean_venue_for_geocoding` on the API. */

const FIELD_SPLIT =
  /^(.+?)(?:\s*#\s*[A-Za-z0-9]+|\s*[-\u2013\u2014]\s*(?:field|fld|pitch|court)\s*#?\s*[A-Za-z0-9]+|\s+(?:field|fld|pitch|court)\s*#?\s*[A-Za-z0-9]+)\s*$/i;

/** "IMG Academy Field - 11". The remaining name must end in field, pitch, or court. */
const TRAILING_NUMBER = /^(.+?)\s*[-\u2013\u2014]\s*#?\s*([A-Za-z]?\d+[A-Za-z]?)\s*$/;
const PLACE_WORD = /\b(?:fields|field|fld|pitches|pitch|courts|court)\s*$/i;

function collapse(value: string): string {
  return (value || "").replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
}

function stripEdges(value: string): string {
  return value.replace(/^[\t \u2013\u2014-]+|[\t \u2013\u2014-]+$/g, "");
}

export function cleanVenueForGeocoding(venueName: string): string {
  const text = collapse(venueName);
  if (!text) return "";
  const match = FIELD_SPLIT.exec(text);
  const fromFieldWord = match?.[1] ? stripEdges(match[1]) : "";
  if (fromFieldWord) return fromFieldWord;
  const trailing = TRAILING_NUMBER.exec(text);
  const fromNumber = trailing?.[1] ? stripEdges(trailing[1]) : "";
  if (fromNumber && PLACE_WORD.test(fromNumber)) return fromNumber;
  return text;
}

export function makeVenueKey(venueName: string, city: string, state: string): string {
  const name = cleanVenueForGeocoding(venueName).toLowerCase();
  const cityText = collapse(city).toLowerCase();
  const stateText = collapse(state).toUpperCase();
  return `${name}|${cityText}|${stateText}`;
}

export function venueGuideHref(venueName: string, city: string, state: string): string {
  return `/locations/${encodeURIComponent(makeVenueKey(venueName, city, state))}`;
}

/** Public `/locations?club=` id. A split club uses `club_key`, not the bare numeric id. */
export function publicClubKey(team: { club_key?: string | null; club_id?: number | null }): string | null {
  const key = (team.club_key ?? "").trim();
  if (key) return key;
  if (team.club_id != null) return String(team.club_id);
  return null;
}

export function clubPlacesHref(clubKey: string): string {
  return `/locations?club=${encodeURIComponent(clubKey)}`;
}
