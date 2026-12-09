import type { LocationDetail, LocationGame, LocationTip, MyRating, SurfaceVote, TipCategory, TipVote } from "./types.ts";

/** The field screen stops waiting on the detail request after this long. */
export const FIELD_LOAD_LIMIT_MS = 12_000;

const TIP_CATEGORIES = new Set<TipCategory>(["HOTEL", "RESTAURANT", "COFFEE_GAP", "ACTIVITY", "SIDELINE_TIP"]);

export type FieldLoadPhase = "missing" | "loading" | "error" | "ready";

export type FieldFallback = {
  venueKey?: string;
  venueName?: string;
  city?: string;
  state?: string;
};

/**
 * Spinner only while the detail request is actually in flight and nothing can be shown.
 * A thin body is ready. A paused, failed, or finished request with no place is an error.
 */
export function fieldLoadPhase(input: {
  canRequest: boolean;
  fetching: boolean;
  paused: boolean;
  place: LocationDetail | null;
}): FieldLoadPhase {
  if (!input.canRequest) return "missing";
  if (input.place) return "ready";
  if (input.fetching && !input.paused) return "loading";
  return "error";
}

/** Reject when `work` does not settle. A late response cannot flip a settled timeout. */
export function withDeadline<T>(work: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Request failed.")), ms);
    work.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error: unknown) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function textOrNull(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

function finite(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function count(value: unknown): number {
  const number = finite(value);
  return number != null && number >= 0 ? Math.round(number) : 0;
}

function surface(value: unknown): SurfaceVote | null {
  return value === "GRASS" || value === "TURF" || value === "MIXED" ? value : null;
}

function category(value: unknown): TipCategory {
  return typeof value === "string" && TIP_CATEGORIES.has(value as TipCategory) ? (value as TipCategory) : "SIDELINE_TIP";
}

function vote(value: unknown): TipVote | null {
  return value === "up" || value === "down" ? value : null;
}

function asTip(value: unknown): LocationTip | null {
  if (!value || typeof value !== "object") return null;
  const tip = value as Partial<LocationTip>;
  if (typeof tip.id !== "number" || !Number.isFinite(tip.id)) return null;
  return {
    id: tip.id,
    venue_key: text(tip.venue_key),
    category: category(tip.category),
    title: text(tip.title),
    rating: finite(tip.rating) ?? 0,
    review_text: text(tip.review_text),
    tags: Array.isArray(tip.tags) ? tip.tags.filter((tag): tag is string => typeof tag === "string") : [],
    author_name: text(tip.author_name),
    upvotes: count(tip.upvotes),
    downvotes: count(tip.downvotes),
    my_vote: vote(tip.my_vote),
    created_at: text(tip.created_at),
    map_url: text(tip.map_url),
    edited: tip.edited === true,
    matched_name: textOrNull(tip.matched_name),
    formatted_address: textOrNull(tip.formatted_address),
    place_provider: textOrNull(tip.place_provider),
  };
}

function asGame(value: unknown): LocationGame | null {
  if (!value || typeof value !== "object") return null;
  const game = value as Partial<LocationGame>;
  if (typeof game.id !== "number" || !Number.isFinite(game.id)) return null;
  return {
    id: game.id,
    starts_at: text(game.starts_at),
    home_team: text(game.home_team),
    away_team: text(game.away_team),
    status: text(game.status),
    home_score: finite(game.home_score),
    away_score: finite(game.away_score),
    field_name: textOrNull(game.field_name),
  };
}

function asRating(value: unknown): MyRating | null {
  if (!value || typeof value !== "object") return null;
  const row = value as Partial<MyRating>;
  const scores = [row.field_quality, row.referees, row.parent_vibe, row.parking_access, row.amenities];
  if (scores.some((score) => finite(score) == null)) return null;
  return {
    field_quality: row.field_quality as number,
    referees: row.referees as number,
    parent_vibe: row.parent_vibe as number,
    parking_access: row.parking_access as number,
    amenities: row.amenities as number,
    surface_vote: surface(row.surface_vote),
    comment: textOrNull(row.comment),
    author_name: textOrNull(row.author_name),
    updated_at: text(row.updated_at),
    edited: row.edited === true,
  };
}

function list<T>(value: unknown, map: (item: unknown) => T | null): T[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    const mapped = map(item);
    return mapped ? [mapped] : [];
  });
}

/**
 * A detail body the field screen can render. Missing lists become empty.
 * `null` and non-objects stay missing so a failed request can show an error.
 */
export function normalizeFieldDetail(data: unknown, fallback?: FieldFallback): LocationDetail | null {
  if (!data || typeof data !== "object" || Array.isArray(data)) return null;
  const row = data as Partial<LocationDetail>;
  const recommendations = list(row.recommendations, asTip);
  const upcoming = list(row.upcoming, asGame);
  const recent = list(row.recent, asGame);
  const links = row.links;
  return {
    venue_key: text(row.venue_key) || text(fallback?.venueKey),
    venue_name: text(row.venue_name) || text(fallback?.venueName),
    city: text(row.city) || text(fallback?.city),
    state: text(row.state) || text(fallback?.state),
    field_quality: finite(row.field_quality),
    referees: finite(row.referees),
    parent_vibe: finite(row.parent_vibe),
    parking_access: finite(row.parking_access),
    amenities: finite(row.amenities),
    overall: finite(row.overall),
    ratings_count: count(row.ratings_count),
    dominant_surface: surface(row.dominant_surface),
    listed_surface: surface(row.listed_surface),
    recommendations_count: count(row.recommendations_count) || recommendations.length,
    upcoming_games: count(row.upcoming_games) || upcoming.length,
    total_games: count(row.total_games),
    drive_minutes: finite(row.drive_minutes),
    my_rating: asRating(row.my_rating),
    recommendations,
    upcoming,
    recent,
    links: {
      directions: text(links?.directions),
      hotels: text(links?.hotels),
      restaurants: text(links?.restaurants),
    },
  };
}
