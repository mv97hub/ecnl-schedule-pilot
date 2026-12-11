/**
 * One complex and address is one Fields-tab row.
 *
 * ECNL already does this before the list is built. `_buckets_from_rows` keys
 * each place with `make_venue_key`, and the name comes from `split_venue`:
 * "Davis Park - Field 1" and "Field 2" are "Davis Park". MLS Next and Academy
 * use that same list. The API key now peels a trailing dash-number when the
 * remaining name ends in field, pitch, or court ("IMG Academy Field - 11").
 * This label peel stays so a response that still has the number in the name
 * groups with the parent. The tap still opens the venue key the list returned.
 */

export type PlaceField = {
  venue_key: string;
  venue_name: string;
  city: string;
  state: string;
};

export type PlaceFieldGroup<T extends PlaceField> = {
  key: string;
  label: string;
  field: T;
  members: T[];
};

type UpcomingGame = { id: number; starts_at: string };

/** Same split as `split_venue` / `clean_venue_for_geocoding`. */
const ECNL_FIELD_SPLIT =
  /^(.+?)(?:\s*#\s*[A-Za-z0-9]+|\s*[-\u2013\u2014]\s*(?:field|fld|pitch|court)\s*#?\s*[A-Za-z0-9]+|\s+(?:field|fld|pitch|court)\s*#?\s*[A-Za-z0-9]+)\s*$/i;

/** "IMG Academy Field - 11". The complex already ends in Field, Pitch, or Court. */
const MLS_TRAILING_NUMBER = /^(.+?)\s*[-\u2013\u2014]\s*#?\s*([A-Za-z]?\d+[A-Za-z]?)\s*$/;
const FIELD_WORD = /\b(?:fields|field|fld|pitches|pitch|courts|court)\s*$/i;

function collapse(value: string): string {
  return (value || "").replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
}

function stripEdges(value: string): string {
  return value.replace(/^[\t \u2013\u2014-]+|[\t \u2013\u2014-]+$/g, "");
}

/** Complex name, with a field number removed the way `split_venue` removes one. */
export function complexName(venueName: string): string {
  const text = collapse(venueName);
  if (!text) return "";
  const ecnl = ECNL_FIELD_SPLIT.exec(text);
  if (ecnl?.[1]) {
    const name = stripEdges(ecnl[1]);
    if (name) return name;
  }
  const mls = MLS_TRAILING_NUMBER.exec(text);
  const mlsName = mls?.[1] ? stripEdges(mls[1]) : "";
  if (mlsName && FIELD_WORD.test(mlsName)) return mlsName;
  return text;
}

function groupKey(label: string, city: string, state: string): string {
  return `${label.toLowerCase()}|${collapse(city).toLowerCase()}|${collapse(state).toUpperCase()}`;
}

export function groupPlaceFields<T extends PlaceField>(fields: T[]): PlaceFieldGroup<T>[] {
  const grouped = new Map<string, T[]>();
  for (const field of fields) {
    const label = complexName(field.venue_name) || collapse(field.venue_name);
    const key = groupKey(label, field.city, field.state);
    const members = grouped.get(key);
    if (members) members.push(field);
    else grouped.set(key, [field]);
  }
  const rows: PlaceFieldGroup<T>[] = [];
  for (const [key, members] of grouped) {
    const first = members[0];
    if (!first) continue;
    const label = complexName(first.venue_name) || collapse(first.venue_name);
    const bare = members.find((member) => collapse(member.venue_name).toLowerCase() === label.toLowerCase());
    rows.push({ key, label, field: bare ?? first, members });
  }
  rows.sort((left, right) => left.label.toLowerCase().localeCompare(right.label.toLowerCase()) || left.key.localeCompare(right.key));
  return rows;
}

/** The opened field's next game, or the soonest game on a numbered row in the group. */
export function nextGameForGroup<T extends PlaceField>(
  group: PlaceFieldGroup<T>,
  upcoming: (venueKey: string) => UpcomingGame | undefined,
): UpcomingGame | undefined {
  const opened = upcoming(group.field.venue_key);
  if (opened?.starts_at) return opened;
  let best: UpcomingGame | undefined;
  for (const member of group.members) {
    if (member.venue_key === group.field.venue_key) continue;
    const game = upcoming(member.venue_key);
    if (!game?.starts_at) continue;
    if (!best || game.starts_at < best.starts_at || (game.starts_at === best.starts_at && game.id < best.id)) best = game;
  }
  return best;
}
