import type { CompetitionKind, WeekendGame, WeekendMap, WeekendPin, WeekendTeam } from "./types.ts";

const EMPTY_NOTE = { surface: null, parking: null, line: null };

/** Same calendar day, clamped when the target month is shorter. */
export function addMonths(value: string, count: number): string {
  const [year, month, day] = value.split("-").map(Number);
  const cursor = new Date(Date.UTC(year || 1970, (month || 1) - 1, 1));
  cursor.setUTCMonth(cursor.getUTCMonth() + count);
  const last = new Date(Date.UTC(cursor.getUTCFullYear(), cursor.getUTCMonth() + 1, 0)).getUTCDate();
  cursor.setUTCDate(Math.min(day || 1, last));
  return cursor.toISOString().slice(0, 10);
}

/** Default home slider: today through the same calendar day three months later. */
export function homeWindowEnd(today: string): string {
  return addMonths(today, 3);
}

/** The track reaches the default window, and any game day after it. */
export function sliderRangeEnd(rangeStart: string, rangeEnd: string): string {
  if (!rangeStart) return rangeEnd;
  const wanted = homeWindowEnd(rangeStart);
  if (!rangeEnd || wanted > rangeEnd) return wanted;
  return rangeEnd;
}

/**
 * Home chips follow the device favorite list, in that order.
 * An empty list drops every chip, including squads still sitting on a cached club-wide weekend.
 * Home passes club games as false so that cache cannot keep the previous club's squads.
 */
export function homeFavoriteChips<T extends { id: number }>(
  teams: readonly T[],
  favoriteIds: readonly number[],
  clubGames = false,
): T[] {
  if (favoriteIds.length === 0) return clubGames ? [...teams] : [];
  const byId = new Map(teams.map((team) => [team.id, team]));
  const chips: T[] = [];
  const seen = new Set<number>();
  for (const id of favoriteIds) {
    if (seen.has(id)) continue;
    const team = byId.get(id);
    if (!team) continue;
    seen.add(id);
    chips.push(team);
  }
  return chips;
}

/**
 * A club name is shown only when it was loaded for the club saved on the phone.
 * A cached weekend from another club, or a name that arrived before that club was known, stays off Home.
 */
export function visibleHomeClub(
  savedClubId: string | null | undefined,
  loadedClubId: string | number | null | undefined,
  cachedClubName: string | null | undefined,
): string | null {
  const saved = (savedClubId ?? "").trim();
  const loaded = loadedClubId == null ? "" : String(loadedClubId).trim();
  if (!saved || saved !== loaded) return null;
  const name = (cachedClubName ?? "").trim();
  return name || null;
}

/** An empty favorite list asks for teams, even when a cached weekend still lists club games. */
export function homeShowsAddFavorites(favoriteTeamIds: readonly number[]): boolean {
  return favoriteTeamIds.length === 0;
}

/** Keep team rows already shown so a chip can drop or move before the next weekend response. */
export function rememberedHomeTeams<T extends { id: number }>(remembered: readonly T[], incoming: readonly T[]): T[] {
  const byId = new Map<number, T>();
  for (const team of remembered) byId.set(team.id, team);
  for (const team of incoming) byId.set(team.id, team);
  return [...byId.values()];
}

/** Selected home teams are the chips still turned on. An empty chip list clears the cache. */
export function homeEnabledIds(chipIds: readonly number[], turnedOff: readonly number[]): number[] {
  if (chipIds.length === 0) return [];
  const off = new Set(turnedOff);
  const enabled = chipIds.filter((id) => !off.has(id));
  return enabled.length > 0 ? enabled : [...chipIds];
}

export function easternDay(instant: Date): string {
  if (Number.isNaN(instant.getTime())) return "";
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(instant);
  const year = parts.find((part) => part.type === "year")?.value ?? "1970";
  const month = parts.find((part) => part.type === "month")?.value ?? "01";
  const day = parts.find((part) => part.type === "day")?.value ?? "01";
  return `${year}-${month}-${day}`;
}

export function emptyWeekend(today: string): WeekendMap {
  const end = homeWindowEnd(today);
  return {
    has_favorites: false,
    club_name: null,
    club_logo_url: null,
    record: null,
    club_games: false,
    lead_team_id: null,
    range_start: today,
    range_end: end,
    window_start: today,
    window_end: end,
    home: null,
    teams: [],
    games: [],
  };
}

export type DeviceGame = {
  id: number;
  starts_at: string;
  timezone: string;
  status: WeekendGame["status"];
  side: "home" | "away";
  venue_name: string;
  city: string;
  state: string;
  field_name: string | null;
  squad: WeekendTeam;
  opponent_id: number;
  opponent_name: string;
  opponent_logo_url: string | null;
  opponent_club_name: string | null;
  event?: string | null;
  competition_kind?: CompetitionKind;
};

export type StoredField = {
  venue_key: string;
  venue_name: string;
  city: string;
  state: string;
  status: string;
  latitude: number | null;
  longitude: number | null;
};

function fold(value: string): string {
  return value.trim().replace(/\s+/g, " ").toLowerCase();
}

function placeKey(name: string, city: string, state: string): string {
  return `${fold(name)}|${fold(city)}|${fold(state)}`;
}

function isTbd(name: string): boolean {
  return fold(name) === "tbd";
}

export type PinPlace = {
  venue_name: string;
  city: string;
  state: string;
};

/** One request row per place on the schedule, home or away. TBD and repeats stay off the lookup. */
export function devicePinPlaces(games: readonly { venue_name: string; city: string; state: string }[]): PinPlace[] {
  const places: PinPlace[] = [];
  const seen = new Set<string>();
  for (const game of games) {
    if (isTbd(game.venue_name)) continue;
    const key = placeKey(game.venue_name, game.city, game.state);
    if (seen.has(key)) continue;
    seen.add(key);
    places.push({ venue_name: game.venue_name, city: game.city, state: game.state });
  }
  return places;
}

function foundPin(field: StoredField): WeekendPin | null {
  if (field.status !== "found") return null;
  if (typeof field.latitude !== "number" || typeof field.longitude !== "number") return null;
  if (!Number.isFinite(field.latitude) || !Number.isFinite(field.longitude)) return null;
  if (field.latitude < -90 || field.latitude > 90 || field.longitude < -180 || field.longitude > 180) return null;
  return { latitude: field.latitude, longitude: field.longitude };
}

function indexFields(fields: StoredField[]): Map<string, StoredField> {
  const index = new Map<string, StoredField>();
  for (const field of fields) {
    const key = placeKey(field.venue_name, field.city, field.state);
    const current = index.get(key);
    if (!current || (foundPin(current) == null && foundPin(field) != null)) index.set(key, field);
  }
  return index;
}

/**
 * Weekend payload for a phone with no session.
 * Pins come from stored fields with status `found`: the club home-field map, plus a
 * stored-pin lookup for every scheduled place, including away venues. That lookup
 * uses the same saved points as a signed-in weekend. Schedule coordinates are not an input.
 */
export function assembleDeviceWeekend(input: {
  today: string;
  clubName: string | null;
  clubLogo: string | null;
  record: { wins: number; draws: number; losses: number } | null;
  clubGames: boolean;
  teams: WeekendTeam[];
  games: DeviceGame[];
  fields: StoredField[];
}): WeekendMap {
  const today = input.today;
  const windowEnd = homeWindowEnd(today);
  const fields = indexFields(input.fields);
  const games: WeekendGame[] = [];
  let lastDay = windowEnd;
  for (const game of input.games) {
    const day = easternDay(new Date(game.starts_at));
    if (!day || day < today) continue;
    if (day > lastDay) lastDay = day;
    const listed = game.status === "SCHEDULED" || game.status === "COMPLETED";
    const match = isTbd(game.venue_name) ? undefined : fields.get(placeKey(game.venue_name, game.city, game.state));
    const pin = listed && match ? foundPin(match) : null;
    games.push({
      id: game.id,
      starts_at: game.starts_at,
      timezone: game.timezone || "America/New_York",
      status: game.status,
      side: game.side,
      day,
      complex_name: game.venue_name,
      field_name: game.field_name,
      city: game.city,
      state: game.state,
      venue_key: match?.venue_key ?? "",
      squad: game.squad,
      opponent_id: game.opponent_id,
      opponent_name: game.opponent_name,
      opponent_logo_url: game.opponent_logo_url,
      opponent_club_name: game.opponent_club_name,
      event: game.event ?? null,
      competition_kind: game.competition_kind,
      pin,
      pin_missing: listed && pin == null,
      note: EMPTY_NOTE,
    });
  }
  games.sort((left, right) => left.starts_at.localeCompare(right.starts_at) || left.id - right.id);
  const hasFavorites = input.teams.length > 0 || Boolean(input.clubName);
  return {
    has_favorites: hasFavorites,
    club_name: input.clubName,
    club_logo_url: input.clubLogo,
    record: input.record,
    club_games: input.clubGames && input.teams.length > 0,
    lead_team_id: input.teams[0]?.id ?? null,
    range_start: today,
    range_end: lastDay,
    window_start: today,
    window_end: windowEnd,
    home: null,
    teams: input.teams,
    games,
  };
}
