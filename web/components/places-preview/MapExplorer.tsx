"use client";

import { ChevronDown, LoaderCircle, Search, Star } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";

import { TermsCheckbox } from "@/components/CommentFields";
import { KindBadge } from "@/components/KindBadge";
import { ClubMark } from "@/components/ClubMark";
import { TipCounts, tipCountMap, tipMark } from "@/components/TipMarks";
import { sortTips } from "@/components/TipVotes";
import { acceptTerms, fetchClubCatalog, fetchClubLocations, fetchClubMap, fetchFieldMap, fetchLocationDetail, postRating, voteRecommendation } from "@/lib/api";
import { leagueQuery, parseCompetition, type CompetitionLeague } from "@/lib/leagues";
import { easternStamp } from "@/lib/format";
import type { MapFieldPoint, MapTipPoint } from "@/lib/api";
import { signInHref, useAccount, type WebsiteAccount } from "@/lib/useAccount";
import type { ClubListItem, ClubLocationTip, LocationAggregate, LocationCard, LocationDetail, LocationGame, LocationScores, LocationTip, MyRating, TipCategory, TipVote } from "@/lib/types";

import { FieldMap, MapLegend, type MapPin } from "./FieldMap";
import { PreviewBack, TipCard, scoreText } from "./bits";

type ScoreKey = "field_quality" | "referees" | "parent_vibe" | "parking_access" | "amenities";

const SCORE_CRITERIA: { key: ScoreKey; label: string; short: string }[] = [
  { key: "field_quality", label: "Field quality", short: "Field quality" },
  { key: "referees", label: "Referees", short: "Referees" },
  { key: "parent_vibe", label: "Sideline vibe", short: "Sideline vibe" },
  { key: "parking_access", label: "Parking", short: "Parking" },
  { key: "amenities", label: "Amenities", short: "Amenities" },
];

type Scores = Record<ScoreKey, number>;

const EMPTY_SCORES: Scores = {
  field_quality: 0,
  referees: 0,
  parent_vibe: 0,
  parking_access: 0,
  amenities: 0,
};

function scoresFrom(rating: MyRating): Scores {
  return {
    field_quality: rating.field_quality,
    referees: rating.referees,
    parent_vibe: rating.parent_vibe,
    parking_access: rating.parking_access,
    amenities: rating.amenities,
  };
}

function scoresComplete(scores: Scores): boolean {
  return SCORE_CRITERIA.every((item) => scores[item.key] >= 1 && scores[item.key] <= 5);
}

function CriterionStars({
  label,
  value,
  disabled,
  onChange,
}: {
  label: string;
  value: number;
  disabled: boolean;
  onChange: (score: number) => void;
}) {
  const [hover, setHover] = useState(0);
  const shown = !disabled && hover > 0 ? hover : value;
  return (
    <div
      className={`inline-flex shrink-0 ${disabled ? "cursor-not-allowed" : ""}`}
      role="group"
      aria-label={`Your ${label} rating`}
      data-my-rating={value}
      onMouseLeave={() => setHover(0)}
    >
      {[1, 2, 3, 4, 5].map((score) => {
        const filled = score <= shown;
        return (
          <button
            key={score}
            type="button"
            disabled={disabled}
            aria-label={`${label} ${score} out of 5`}
            aria-pressed={value === score}
            onMouseEnter={() => {
              if (!disabled) setHover(score);
            }}
            onFocus={() => {
              if (!disabled) setHover(score);
            }}
            onBlur={() => setHover(0)}
            onClick={() => onChange(score)}
            className="rounded p-0.5 disabled:cursor-not-allowed"
          >
            <Star className={`size-5 ${filled ? "fill-amber-400 text-amber-500" : "text-stone-300"} ${disabled ? "opacity-50" : ""}`} />
          </button>
        );
      })}
    </div>
  );
}

function ScorecardCard({
  scoreKey,
  label,
  average,
  mine,
  disabled,
  onChange,
}: {
  scoreKey: ScoreKey;
  label: string;
  average: number | null;
  mine: number;
  disabled: boolean;
  onChange: (score: number) => void;
}) {
  const width = average == null ? 0 : Math.max(0, Math.min(100, (average / 5) * 100));
  return (
    <article data-score-key={scoreKey} className="min-w-0 rounded-2xl border border-stone-200 bg-white p-3 shadow-sm sm:p-4">
      <h3 className="text-sm font-semibold leading-snug text-navy">{label}</h3>
      <p className="mt-3 text-xs text-stone-500" data-score-header="everyone">
        Overall from everyone
      </p>
      <div className="mt-1 flex items-center gap-2" data-everyone-score>
        <div className="h-1.5 min-w-0 flex-1 rounded-full bg-stone-200" aria-hidden="true">
          <div className="h-1.5 rounded-full bg-gold" style={{ width: `${width}%` }} />
        </div>
        <span
          className={`w-8 shrink-0 text-right text-sm tabular-nums ${average == null ? "text-stone-400" : "font-medium text-navy"}`}
          data-average={average == null ? "" : average.toFixed(1)}
        >
          <span className="sr-only">Overall from everyone </span>
          {scoreText(average)}
        </span>
      </div>
      <p className="mt-3 text-xs text-stone-500" data-score-header="yours">
        Your rating
      </p>
      <div className="mt-1" data-your-rating>
        <CriterionStars label={label} value={mine} disabled={disabled} onChange={onChange} />
      </div>
    </article>
  );
}

function FieldScorecard({
  detail,
  account,
  returnHref,
  onDetail,
}: {
  detail: LocationDetail;
  account: WebsiteAccount | null | undefined;
  returnHref: string;
  onDetail: (next: LocationDetail) => void;
}) {
  const [mine, setMine] = useState<Scores>(() => (detail.my_rating ? scoresFrom(detail.my_rating) : { ...EMPTY_SCORES }));
  const [saving, setSaving] = useState(false);
  const [ratingError, setRatingError] = useState<string | null>(null);
  const [ratingMessage, setRatingMessage] = useState<string | null>(null);
  const [agreed, setAgreed] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState(false);
  const latest = useRef(mine);
  const saved = useRef<Scores>(detail.my_rating ? scoresFrom(detail.my_rating) : { ...EMPTY_SCORES });
  const inflight = useRef(false);
  const queued = useRef(false);
  const detailRef = useRef(detail);
  const onDetailRef = useRef(onDetail);
  const needsTerms = Boolean(account && !account.terms_accepted && !termsAccepted);
  const needsTermsRef = useRef(needsTerms);
  const agreedRef = useRef(agreed);
  const signedIn = account != null;

  useEffect(() => {
    detailRef.current = detail;
    onDetailRef.current = onDetail;
    needsTermsRef.current = needsTerms;
    agreedRef.current = agreed;
  }, [agreed, detail, needsTerms, onDetail]);
  const partial = !scoresComplete(mine) && SCORE_CRITERIA.some((item) => mine[item.key] > 0);

  async function persist() {
    const current = detailRef.current;
    const scores = { ...latest.current };
    if (!scoresComplete(scores)) return;
    if (inflight.current) {
      queued.current = true;
      return;
    }
    if (needsTermsRef.current && !agreedRef.current) {
      setRatingError("Agree to the Terms of Use.");
      setRatingMessage(null);
      return;
    }
    inflight.current = true;
    setSaving(true);
    setRatingError(null);
    setRatingMessage(null);
    try {
      if (needsTermsRef.current) {
        await acceptTerms();
        setTermsAccepted(true);
        needsTermsRef.current = false;
      }
      await postRating({
        venue_name: current.venue_name,
        city: current.city,
        state: current.state,
        ...scores,
        surface_vote: current.my_rating?.surface_vote ?? null,
        comment: current.my_rating?.comment ?? null,
      });
      const next = await fetchLocationDetail(current.venue_key, null);
      if (!queued.current) {
        onDetailRef.current(next);
        if (next.my_rating) {
          const stored = scoresFrom(next.my_rating);
          latest.current = stored;
          saved.current = stored;
          setMine(stored);
        }
        setRatingMessage("Rating saved.");
      }
    } catch (err: unknown) {
      if (!queued.current) {
        setRatingError(err instanceof Error ? err.message : "Could not save that rating.");
      }
    } finally {
      inflight.current = false;
      const again = queued.current;
      queued.current = false;
      if (again) void persist();
      else setSaving(false);
    }
  }

  function rate(key: ScoreKey, score: number) {
    if (!signedIn) return;
    if (latest.current[key] === score && saved.current[key] === score) return;
    const next = { ...latest.current, [key]: score };
    latest.current = next;
    setMine(next);
    setRatingMessage(null);
    if (!scoresComplete(next)) {
      setRatingError(null);
      return;
    }
    if (needsTerms && !agreed) {
      setRatingError("Agree to the Terms of Use.");
      return;
    }
    setRatingError(null);
    void persist();
  }

  function agree(next: boolean) {
    setAgreed(next);
    agreedRef.current = next;
    if (!next) return;
    if (!scoresComplete(latest.current)) return;
    setRatingError(null);
    void persist();
  }

  return (
    <section aria-label="Scorecard">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 className="text-lg font-semibold text-navy">Scorecard</h2>
        <p className="ml-auto text-sm text-stone-500">
          {detail.overall == null || detail.ratings_count === 0
            ? "No family ratings yet"
            : `${detail.overall.toFixed(1)} overall · ${detail.ratings_count} ${detail.ratings_count === 1 ? "rating" : "ratings"}`}
        </p>
      </div>
      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {SCORE_CRITERIA.map((item) => (
          <ScorecardCard
            key={item.key}
            scoreKey={item.key}
            label={item.label}
            average={detail[item.key]}
            mine={mine[item.key]}
            disabled={!signedIn}
            onChange={(score) => rate(item.key, score)}
          />
        ))}
      </div>
      {needsTerms ? <TermsCheckbox id="map-rating-terms" checked={agreed} onChange={agree} /> : null}
      {ratingError || saving || ratingMessage || (signedIn && partial) ? (
        <p className="mt-3 text-sm" aria-live="polite">
          {ratingError ? (
            <span className="text-ink">{ratingError}</span>
          ) : saving ? (
            <span className="text-stone-500">Saving</span>
          ) : ratingMessage ? (
            <span className="text-navy">{ratingMessage}</span>
          ) : (
            <span className="text-stone-500">Choose 1 to 5 on each card to save.</span>
          )}
        </p>
      ) : null}
      {account === null ? (
        <p className="mt-3 text-sm text-stone-500">
          <Link href={returnHref} className="font-medium text-navy underline underline-offset-4">
            Sign in
          </Link>{" "}
          to rate
        </p>
      ) : null}
    </section>
  );
}

type TipSummary = {
  hotels: number;
  food: number;
  hangouts: number;
  parking: number;
  lines: string[];
};

function tipLine(tip: ClubLocationTip): string {
  const name = (tip.matched_name || tip.title).trim();
  const note = tip.review_text.trim();
  if (!note) return name;
  const short = note.length > 72 ? `${note.slice(0, 69)}…` : note;
  return `${name} — ${short}`;
}

function summarizeTips(tips: ClubLocationTip[]): TipSummary {
  const ranked = [...tips].sort((left, right) => {
    const score = right.upvotes - right.downvotes - (left.upvotes - left.downvotes);
    if (score !== 0) return score;
    return right.created_at.localeCompare(left.created_at);
  });
  return {
    hotels: tips.filter((tip) => tip.category === "HOTEL").length,
    food: tips.filter((tip) => tip.category === "RESTAURANT").length,
    hangouts: tips.filter((tip) => tip.category === "COFFEE_GAP").length,
    parking: tips.filter((tip) => tip.category === "SIDELINE_TIP").length,
    lines: ranked.slice(0, 2).map(tipLine),
  };
}

function ScoreLine({ scores }: { scores: LocationScores }) {
  return (
    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-stone-600">
      {SCORE_CRITERIA.map((item) => (
        <span key={item.key} className="inline-flex items-center gap-1 whitespace-nowrap">
          <span>{item.key === "amenities" ? "Amenities" : item.short}</span>
          <span className="font-medium text-ink">{scoreText(scores[item.key])}</span>
          <Star className={`size-3 ${scores[item.key] == null ? "text-stone-300" : "fill-amber-400 text-amber-500"}`} />
        </span>
      ))}
    </div>
  );
}

function pinKind(category: string): MapPin["kind"] {
  if (category === "HOTEL") return "stay";
  if (category === "RESTAURANT") return "eat";
  if (category === "COFFEE_GAP") return "hangout";
  if (category === "ACTIVITY") return "activity";
  if (category === "SIDELINE_TIP") return "parking";
  return "tip";
}

const TIP_GROUPS: { title: string; category: TipCategory }[] = [
  { title: "Stay", category: "HOTEL" },
  { title: "Restaurants", category: "RESTAURANT" },
  { title: "Hangouts", category: "COFFEE_GAP" },
  { title: "Activities", category: "ACTIVITY" },
  { title: "Sideline and parking", category: "SIDELINE_TIP" },
];

function overallLine(overall: number | null, count: number): string {
  if (overall == null || count === 0) return "No ratings yet";
  const ratings = count === 1 ? "rating" : "ratings";
  return `${scoreText(overall)} overall · ${count} ${ratings}`;
}

function ClubScores({ scores, tips }: { scores: LocationAggregate; tips: ClubLocationTip[] }) {
  const keys = ["field_quality", "referees", "parent_vibe", "parking_access", "amenities"] as const;
  return (
    <section data-aggregate className="mt-4 text-center" aria-label="Club Ratings">
      <h2 className="text-base font-semibold text-navy">Club Ratings</h2>
      <div className="mt-1 flex flex-wrap items-center justify-center gap-x-6 gap-y-2">
        <p className="text-sm text-stone-500">{overallLine(scores.overall, scores.ratings_count)}</p>
        <TipCounts counts={tipCountMap(tips)} className="justify-center" />
      </div>
      <div className="mt-3 flex flex-wrap items-start justify-center gap-x-8 gap-y-4">
        {keys.map((key) => {
          const item = SCORE_CRITERIA.find((row) => row.key === key);
          const value = scores[key];
          return (
            <div key={key} className="flex min-w-24 flex-col items-center" data-club-score={key}>
              <span className="inline-flex items-center gap-1.5 text-3xl font-semibold tracking-tight text-navy">
                {scoreText(value)}
                <Star className={`size-5 ${value == null ? "text-stone-300" : "fill-amber-400 text-amber-500"}`} />
              </span>
              <span className="mt-1 text-sm font-medium text-ink">{item?.short}</span>
            </div>
          );
        })}
      </div>
    </section>
  );
}

export function MapExplorerDirectory() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const account = useAccount();
  const clubId = (searchParams.get("club") ?? "").trim();
  const [clubs, setClubs] = useState<ClubListItem[]>([]);
  const [league, setLeague] = useState<CompetitionLeague>("ECNL");
  const [clubQuery, setClubQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [fields, setFields] = useState<LocationCard[]>([]);
  const [tips, setTips] = useState<ClubLocationTip[]>([]);
  const [aggregate, setAggregate] = useState<LocationAggregate | null>(null);
  const [points, setPoints] = useState<MapFieldPoint[]>([]);
  const [tipPoints, setTipPoints] = useState<MapTipPoint[]>([]);
  const [pointsClub, setPointsClub] = useState("");
  const [clubName, setClubName] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [loadedClub, setLoadedClub] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pendingVote, setPendingVote] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    fetchClubCatalog(leagueQuery(league))
      .then((list) => {
        if (active) setClubs(list);
      })
      .catch(() => {
        if (active) setClubs([]);
      });
    return () => {
      active = false;
    };
  }, [league]);

  useEffect(() => {
    if (!clubId) return;
    let active = true;
    fetchClubLocations(clubId)
      .then((directory) => {
        if (!active) return;
        setFields(directory.fields);
        setTips(directory.tips);
        setAggregate(directory.aggregate);
        setClubName(directory.club_name);
        setSelected(null);
        setLoadedClub(clubId);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setFields([]);
        setTips([]);
        setAggregate(null);
        setLoadedClub(clubId);
        setError(err instanceof Error ? err.message : "Could not load this club");
      });
    fetchClubMap(clubId)
      .then((map) => {
        if (!active) return;
        setPoints(map.fields);
        setTipPoints(map.tips ?? []);
        setPointsClub(clubId);
      })
      .catch(() => {
        if (!active) return;
        setPoints([]);
        setTipPoints([]);
        setPointsClub(clubId);
      });
    return () => {
      active = false;
    };
  }, [clubId]);

  const visibleClubs = useMemo(() => {
    const needle = clubQuery.trim().toLowerCase();
    const list = needle ? clubs.filter((club) => club.name.toLowerCase().includes(needle)) : clubs;
    return list.slice(0, 30);
  }, [clubQuery, clubs]);

  const summaries = useMemo(() => {
    const grouped = new Map<string, ClubLocationTip[]>();
    for (const tip of tips) {
      const list = grouped.get(tip.venue_key) ?? [];
      list.push(tip);
      grouped.set(tip.venue_key, list);
    }
    return grouped;
  }, [tips]);

  const selectedName = clubName ?? clubs.find((club) => String(club.id) === clubId)?.name ?? null;
  const loading = Boolean(clubId) && loadedClub !== clubId;
  const ready = Boolean(clubId) && loadedClub === clubId;
  const visibleFields = ready ? fields : [];
  const pinsReady = pointsClub === clubId;
  const visiblePins = useMemo<MapPin[]>(() => {
    if (!pinsReady) return [];
    const keys = new Set(visibleFields.map((field) => field.venue_key));
    const fieldPins = points.flatMap((point) =>
      point.latitude != null && point.longitude != null && keys.has(point.venue_key)
        ? [{ id: point.venue_key, latitude: point.latitude, longitude: point.longitude, label: point.venue_name, kind: "field" as const }]
        : [],
    );
    const savedPins = tipPoints.flatMap((tip) =>
      tip.latitude != null && tip.longitude != null && keys.has(tip.venue_key)
        ? [{ id: `tip-${tip.id}`, latitude: tip.latitude, longitude: tip.longitude, label: tip.title, kind: pinKind(tip.category) }]
        : [],
    );
    return [...fieldPins, ...savedPins];
  }, [pinsReady, points, tipPoints, visibleFields]);
  const rankedTips = useMemo(() => (ready ? sortTips(tips) : []), [ready, tips]);
  const returnHref = signInHref(clubId ? `/locations?club=${encodeURIComponent(clubId)}` : "/locations");

  function openFamilyTip(event: MouseEvent<HTMLAnchorElement>) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
    event.preventDefault();
    const params = new URLSearchParams({ club: clubId, draft: String(Date.now()) });
    router.push(`/locations/tip?${params.toString()}`);
  }

  async function vote(id: number, choice: TipVote) {
    setPendingVote(id);
    try {
      const updated = await voteRecommendation(id, choice);
      setTips((current) => current.map((tip) => (tip.id === id ? { ...tip, ...updated, venue_name: tip.venue_name } : tip)));
    } finally {
      setPendingVote(null);
    }
  }

  function hide(id: number) {
    setTips((current) => current.filter((tip) => tip.id !== id));
    setTipPoints((current) => current.filter((tip) => tip.id !== id));
  }

  return (
    <div className="min-h-full bg-bone">
      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
        <h1 className="text-3xl font-semibold tracking-tight text-navy">Places</h1>
        <p className="mt-1 max-w-2xl text-sm text-stone-500">Pick a club. Its fields are listed from the schedule right away. Saved pins fill in on the map. A pin is a saved lookup, not a verified location.</p>
        <label className="mt-4 block max-w-xs text-sm font-medium text-navy">
          League
          <select
            aria-label="League"
            value={league}
            onChange={(event) => setLeague(parseCompetition(event.target.value))}
            className="mt-1 h-10 w-full rounded-xl border border-stone-200 bg-white px-3 text-sm"
          >
            <option value="ECNL">ECNL</option>
            <option value="MLS NEXT">MLS NEXT</option>
          </select>
        </label>
        <div className="relative mt-4 max-w-sm">
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((current) => !current)}
            className="flex h-10 w-full items-center justify-between gap-2 rounded-xl border border-stone-200 bg-white px-3 text-sm text-navy shadow-sm"
          >
            <span className="flex min-w-0 items-center gap-2">
              {clubId ? <ClubMark name={selectedName ?? "Club"} src={clubs.find((club) => String(club.id) === clubId)?.logo_url} size="sm" /> : null}
              <span className="truncate">{selectedName ?? "Choose a club"}</span>
            </span>
            <ChevronDown className={`size-4 text-stone-400 ${open ? "rotate-180" : ""}`} />
          </button>
          {open ? (
            <div className="absolute z-20 mt-1 w-full overflow-hidden rounded-xl border border-stone-200 bg-white shadow-lg">
              <div className="relative border-b border-stone-100">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-stone-400" />
                <input
                  type="search"
                  value={clubQuery}
                  onChange={(event) => setClubQuery(event.target.value)}
                  placeholder="Type to filter clubs"
                  aria-label="Filter clubs"
                  className="h-9 w-full bg-transparent pr-2 pl-8 text-sm outline-none"
                />
              </div>
              <ul className="max-h-72 overflow-y-auto py-1">
                {visibleClubs.map((club) => (
                  <li key={`${club.id}:${club.name}`}>
                    <button
                      type="button"
                      onClick={() => {
                        setOpen(false);
                        setClubQuery("");
                        router.push(`/locations?club=${encodeURIComponent(String(club.id))}`);
                      }}
                      className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm hover:bg-stone-50"
                    >
                      <ClubMark name={club.name} src={club.logo_url} size="sm" />
                      <span className="truncate">{club.name}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
        {!clubId ? <p className="mt-4 text-sm text-stone-500">Choose a club to see its fields on the map.</p> : null}
        {loading ? (
          <p className="mt-4 flex items-center gap-2 text-sm text-stone-500">
            <LoaderCircle className="size-4 animate-spin" />
            Loading this club’s fields
          </p>
        ) : null}
        {error ? <p className="mt-4 text-sm text-ink">{error}</p> : null}
        {clubId && !loading && !error && aggregate ? <ClubScores scores={aggregate} tips={ready ? tips : []} /> : null}
        {clubId && !loading && !error ? (
          <div className="mt-4 grid items-start gap-4 lg:grid-cols-[28rem_minmax(0,1fr)]">
            <ul className="max-h-[32rem] space-y-2 overflow-y-auto">
              {ready && fields.length === 0 ? <li className="text-sm text-stone-500">No home fields stored.</li> : null}
              {visibleFields.map((field) => {
                const active = field.venue_key === selected;
                const summary = summarizeTips(summaries.get(field.venue_key) ?? []);
                return (
                  <li key={field.venue_key}>
                    <div className={`rounded-xl border bg-white px-3 py-2 shadow-sm ${active ? "border-gold" : "border-stone-200"}`}>
                      <div className="flex items-baseline justify-between gap-2">
                        <button type="button" onClick={() => setSelected(field.venue_key)} className="min-w-0 flex-1 text-left">
                          <span className="block truncate text-sm font-semibold text-navy">{field.venue_name}</span>
                        </button>
                        <Link
                          href={`/locations/${encodeURIComponent(field.venue_key)}?club=${encodeURIComponent(clubId)}`}
                          data-open-field={field.venue_key}
                          className="shrink-0 text-xs font-medium text-navy underline-offset-4 hover:underline"
                        >
                          Open field
                        </Link>
                      </div>
                      <button type="button" onClick={() => setSelected(field.venue_key)} className="mt-0.5 block w-full text-left">
                        <span className="block text-xs text-stone-500">{[field.city, field.state].filter(Boolean).join(", ")}</span>
                        <span className="mt-1 block text-xs text-stone-600">
                          {field.overall == null || field.ratings_count === 0
                            ? "No ratings yet"
                            : `${scoreText(field.overall)} overall · ${field.ratings_count} ${field.ratings_count === 1 ? "rating" : "ratings"}`}
                        </span>
                        <ScoreLine scores={field} />
                        <TipCounts className="mt-2" spread counts={tipCountMap(summaries.get(field.venue_key) ?? [])} />
                        {summary.lines.map((line, index) => (
                          <span key={`${field.venue_key}-line-${index}`} className="mt-0.5 block truncate text-xs text-ink">
                            {line}
                          </span>
                        ))}
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
            <div>
              <div className="mb-2 flex justify-end">
                <Link
                  href={`/locations/tip?club=${encodeURIComponent(clubId)}`}
                  data-add-family-tip
                  onClick={openFamilyTip}
                  className="inline-flex rounded-full bg-gold px-3 py-1.5 text-sm font-medium text-navy"
                >
                  Add a Family Tip
                </Link>
              </div>
              <FieldMap pins={visiblePins} focusId={selected && visibleFields.some((field) => field.venue_key === selected) ? selected : undefined} className="h-[32rem]" />
              <MapLegend />
              <p className="mt-2 text-xs text-stone-400">
                {pinsReady ? "Map tiles © OpenStreetMap contributors. Saved pins are not verified locations." : "Field list is ready. Saved pins are loading onto the map."}
              </p>
            </div>
          </div>
        ) : null}
        {clubId && !loading && !error && ready ? (
          <section className="mt-8" aria-label="Family tips">
            <h2 className="text-lg font-semibold text-navy">Family tips</h2>
            {rankedTips.length === 0 ? (
              <p className="mt-2 text-sm text-stone-500">No family tips for these fields yet.</p>
            ) : (
              <div className="mt-3 space-y-3">
                {rankedTips.map((tip) => (
                  <TipCard
                    key={tip.id}
                    tip={tip}
                    kicker={
                      <Link href={`/locations/${encodeURIComponent(tip.venue_key)}?club=${encodeURIComponent(clubId)}`} className="text-xs font-medium text-navy underline-offset-4 hover:underline">
                        {tip.venue_name}
                      </Link>
                    }
                    pending={pendingVote === tip.id || account === undefined}
                    signInHref={account === null ? returnHref : null}
                    showReport={account !== undefined}
                    onVote={(choice) => void vote(tip.id, choice)}
                    onHidden={() => hide(tip.id)}
                  />
                ))}
              </div>
            )}
          </section>
        ) : null}
      </main>
    </div>
  );
}

function FieldGames({ games, label }: { games: LocationGame[]; label: string }) {
  if (games.length === 0) return null;
  return (
    <div className="mt-4">
      <h2 className="text-sm font-semibold uppercase tracking-[0.16em] text-stone-500">{label}</h2>
      <ul className="mt-2 divide-y divide-stone-100 rounded-2xl border border-stone-200 bg-white">
        {games.map((game) => {
          const stamp = easternStamp(game.starts_at);
          return (
            <li key={game.id} className="px-4 py-3 text-sm" data-field-game={game.id}>
              <div className="flex items-baseline justify-between gap-3">
                <p className="font-medium text-navy">
                  {game.home_team} vs {game.away_team}
                </p>
                <KindBadge kind={game.competition_kind} />
              </div>
              <p className="text-stone-500">
                {stamp ? stamp.dateLabel : "Date TBD"}
                {game.event ? ` · ${game.event}` : ""}
                {game.field_name ? ` · ${game.field_name}` : ""}
              </p>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function MapExplorerField({ venueKey, clubId = "" }: { venueKey: string; clubId?: string }) {
  const router = useRouter();
  const account = useAccount();
  const placesHref = clubId ? `/locations?club=${encodeURIComponent(clubId)}` : "/locations";
  const returnHref = signInHref(`/locations/${encodeURIComponent(venueKey)}${clubId ? `?club=${encodeURIComponent(clubId)}` : ""}`);
  const [detail, setDetail] = useState<LocationDetail | null>(null);
  const [mapTips, setMapTips] = useState<MapTipPoint[]>([]);
  const [fieldPoint, setFieldPoint] = useState<MapFieldPoint | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pendingVote, setPendingVote] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([fetchLocationDetail(venueKey, null, clubId || null), fetchFieldMap(venueKey).catch(() => null)])
      .then(([next, map]) => {
        if (!active) return;
        setDetail(next);
        setFieldPoint(map);
        setMapTips(map?.tips ?? []);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load this field");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [clubId, venueKey]);

  const distance = useMemo(() => new Map(mapTips.map((tip) => [tip.id, tip.distance_miles])), [mapTips]);
  const ranked = sortTips(detail?.recommendations ?? []);
  const groups = TIP_GROUPS.map((group) => ({
    ...group,
    tips: ranked.filter((tip) => tip.category === group.category),
  })).filter((group) => group.tips.length > 0);

  const pins = useMemo<MapPin[]>(() => {
    const next: MapPin[] = [];
    if (fieldPoint?.latitude != null && fieldPoint.longitude != null) {
      next.push({
        id: "field",
        latitude: fieldPoint.latitude,
        longitude: fieldPoint.longitude,
        label: fieldPoint.venue_name,
        kind: "field",
      });
    }
    for (const tip of mapTips) {
      if (tip.latitude == null || tip.longitude == null) continue;
      next.push({ id: `tip-${tip.id}`, latitude: tip.latitude, longitude: tip.longitude, label: tip.title, kind: pinKind(tip.category) });
    }
    return next;
  }, [fieldPoint, mapTips]);

  async function vote(id: number, choice: TipVote) {
    setPendingVote(id);
    try {
      const updated = await voteRecommendation(id, choice);
      setDetail((current) => (current ? { ...current, recommendations: current.recommendations.map((tip) => (tip.id === id ? updated : tip)) } : current));
    } finally {
      setPendingVote(null);
    }
  }

  function hide(id: number) {
    setDetail((current) => (current ? { ...current, recommendations: current.recommendations.filter((tip) => tip.id !== id) } : current));
    setMapTips((current) => current.filter((tip) => tip.id !== id));
  }

  return (
    <div className="min-h-full bg-bone">
      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8">
        <PreviewBack href={placesHref} label="Places" />
        {loading ? (
          <p className="mt-6 flex items-center gap-2 text-sm text-stone-500">
            <LoaderCircle className="size-4 animate-spin" />
            Loading field
          </p>
        ) : null}
        {error ? <p className="mt-4 text-sm text-ink">{error}</p> : null}
        {detail ? (
          <>
            <div className="mt-4 flex flex-wrap items-start justify-between gap-3">
              <div className="flex min-w-0 items-start gap-3">
                {detail.club ? <ClubMark name={detail.club.name} src={detail.club.logo_url} /> : null}
                <div className="min-w-0">
                  {detail.club ? (
                    <p className="text-[10px] font-medium uppercase tracking-wide text-stone-400" data-field-club={String(detail.club.id)}>
                      Club ·{" "}
                      <Link
                        href={`/locations?club=${encodeURIComponent(String(detail.club.id))}`}
                        className="text-navy underline-offset-4 hover:underline"
                      >
                        {detail.club.name}
                      </Link>
                    </p>
                  ) : null}
                  <h1 className="text-3xl font-semibold tracking-tight text-navy">{detail.venue_name}</h1>
                  <p className="mt-1 text-sm text-stone-500">
                    {detail.city}, {detail.state}
                    {fieldPoint?.formatted_address ? ` · ${fieldPoint.formatted_address}` : ""}
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                <a href={detail.links.directions} target="_blank" rel="noopener noreferrer" className="rounded-full border border-stone-300 bg-white px-3 py-1.5 text-sm font-medium text-ink">
                  Directions
                </a>
                <Link
                  href={`/locations/${encodeURIComponent(detail.venue_key)}/tip${clubId ? `?club=${encodeURIComponent(clubId)}` : ""}`}
                  onClick={(event) => {
                    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
                    event.preventDefault();
                    const params = new URLSearchParams({ draft: String(Date.now()) });
                    if (clubId) params.set("club", clubId);
                    router.push(`/locations/${encodeURIComponent(detail.venue_key)}/tip?${params.toString()}`);
                  }}
                  className="rounded-full bg-gold px-3 py-1.5 text-sm font-medium text-navy"
                >
                  Add a tip
                </Link>
              </div>
            </div>
            <div className="mt-6">
              <FieldScorecard detail={detail} account={account} returnHref={returnHref} onDetail={setDetail} />
            </div>
            <section aria-label="Games at this field">
              <FieldGames games={detail.upcoming} label="Upcoming" />
              <FieldGames games={detail.recent} label="Recent" />
            </section>
            <div className="mt-6 grid items-start gap-4 lg:grid-cols-[minmax(18rem,24rem)_minmax(0,1fr)]">
              <section aria-label="Available tips">
                <h2 className="text-lg font-semibold text-navy">Available tips</h2>
                <div className="mt-3 rounded-2xl border border-stone-200 bg-white px-4 py-2.5 shadow-sm">
                  <TipCounts spread counts={tipCountMap(detail.recommendations)} />
                </div>
                {groups.length === 0 ? (
                  <p className="mt-3 text-sm text-stone-500">No tips for this field yet.</p>
                ) : (
                  <div className="mt-4 space-y-5">
                    {groups.map((group) => (
                      <Rail
                        key={group.category}
                        title={group.title}
                        category={group.category}
                        tips={group.tips}
                        distance={distance}
                        account={account}
                        returnHref={returnHref}
                        pendingVote={pendingVote}
                        onVote={vote}
                        onHidden={hide}
                        empty=""
                      />
                    ))}
                  </div>
                )}
              </section>
              <div className="min-w-0">
                {pins.length > 0 ? (
                  <FieldMap pins={pins} focusId={pins.length > 1 ? undefined : "field"} boundsPadding={56} className="h-80 lg:h-[32rem]" />
                ) : (
                  <p className="rounded-2xl border border-stone-200 bg-white p-4 text-sm text-stone-500">No map point for this field yet.</p>
                )}
                <MapLegend />
              </div>
            </div>
          </>
        ) : null}
      </main>
    </div>
  );
}

function Rail({
  title,
  category,
  tips,
  distance,
  account,
  returnHref,
  pendingVote,
  onVote,
  onHidden,
  empty,
}: {
  title: string;
  category: TipCategory;
  tips: LocationTip[];
  distance: Map<number, number | null>;
  account: ReturnType<typeof useAccount>;
  returnHref: string;
  pendingVote: number | null;
  onVote: (id: number, choice: TipVote) => Promise<void>;
  onHidden: (id: number) => void;
  empty: string;
}) {
  const Icon = tipMark(category).icon;
  return (
    <section>
      <h2 className="flex items-center gap-2 text-lg font-semibold text-navy">
        <Icon className="size-4 shrink-0" aria-hidden="true" />
        {title}
      </h2>
      {tips.length === 0 ? (
        <p className="mt-2 text-sm text-stone-500">{empty}</p>
      ) : (
        <div className="mt-2 space-y-3">
          {tips.map((tip) => (
            <TipCard
              key={tip.id}
              tip={tip}
              distance={distance.get(tip.id)}
              pending={pendingVote === tip.id || account === undefined}
              signInHref={account === null ? returnHref : null}
              showReport={account !== undefined}
              onVote={(choice) => void onVote(tip.id, choice)}
              onHidden={() => onHidden(tip.id)}
            />
          ))}
        </div>
      )}
    </section>
  );
}
