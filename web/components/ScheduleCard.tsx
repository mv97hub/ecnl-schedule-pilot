import { ArrowLeftRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { ClubMark } from "@/components/ClubMark";
import { KindBadge, eventKind } from "@/components/KindBadge";
import { VenueGuideLink } from "@/components/VenueGuideLink";
import { easternStamp } from "@/lib/format";
import { clubPlacesHref } from "@/lib/venueKey";
import type { Game } from "@/lib/types";

export function ScoutLink({ teamId, opponentId }: { teamId: number; opponentId: number }) {
  return (
    <Link
      href={`/head-to-head?teamA=${teamId}&teamB=${opponentId}`}
      className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-xs font-medium text-navy underline-offset-4 hover:underline"
    >
      Match Up
      <ArrowLeftRight className="size-3 shrink-0" aria-hidden="true" />
    </Link>
  );
}

export function fieldClubKey(game: Game, teamId: number, keys: ReadonlyMap<number, string>): string | null {
  const ownerId = game.side === "away" ? game.opponent.id : teamId;
  return keys.get(ownerId) ?? null;
}

export function PlaceLink({
  clubKey,
  label,
  className,
  children,
}: {
  clubKey: string | null;
  label: string;
  className: string;
  children: ReactNode;
}) {
  if (!clubKey) return <span className={className}>{children}</span>;
  return (
    <Link href={clubPlacesHref(clubKey)} aria-label={label} data-places-link={clubKey} className={className}>
      {children}
    </Link>
  );
}

const SCORE_STYLES = {
  W: "text-win",
  D: "text-ink",
  L: "text-stone-500",
} as const;

export function fieldLabel(value: string | null | undefined): string | null {
  const text = (value ?? "").trim();
  return text || null;
}

export function FieldBadge({ name, className = "" }: { name: string; className?: string }) {
  return (
    <span
      data-field={name}
      title={name}
      className={`inline-block max-w-28 shrink-0 truncate rounded-full bg-stone-100 px-1.5 py-0.5 text-[10px] font-medium leading-none text-stone-600 ${className}`}
    >
      {name}
    </span>
  );
}

export function ScheduleCard({
  game,
  teamName,
  teamId,
  teamLogo,
  clubKeys,
}: {
  game: Game;
  teamName: string;
  teamId: number;
  teamLogo?: string | null;
  clubKeys: ReadonlyMap<number, string>;
}) {
  const stamp = easternStamp(game.starts_at);
  const field = fieldLabel(game.field_name);
  const clubKey = fieldClubKey(game, teamId, clubKeys);
  const postponed = game.status === "POSTPONED" || game.status === "CANCELLED";
  const completed = game.status === "COMPLETED" && game.home_score != null && game.away_score != null;
  const homeName = game.side === "home" ? teamName : game.opponent.name;
  const awayName = game.side === "home" ? game.opponent.name : teamName;
  const homeLogo = game.side === "home" ? teamLogo : game.opponent.logo_url;
  const awayLogo = game.side === "away" ? teamLogo : game.opponent.logo_url;

  const scoreText = completed
    ? `${game.home_score}\u2013${game.away_score}`
    : postponed
      ? game.status === "POSTPONED"
        ? "Postponed"
        : "Cancelled"
      : stamp?.clock ?? "Kickoff TBD";

  return (
    <article className="min-w-0 rounded-2xl border border-stone-200 bg-white px-4 py-3 shadow-sm" data-result={game.team_result ?? game.status}>
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1fr)] items-center gap-x-3 gap-y-1">
        <div className="min-w-0 self-end text-left">
          <p className="text-[10px] font-medium uppercase tracking-wide text-stone-400">Home</p>
          <p className={`truncate text-sm font-semibold ${game.side === "home" ? "text-navy" : "text-ink"}`}>{homeName}</p>
        </div>
        <div className="flex justify-center self-end">
          <ScoutLink teamId={teamId} opponentId={game.opponent.id} />
        </div>
        <div className="min-w-0 self-end text-right">
          <p className="text-[10px] font-medium uppercase tracking-wide text-stone-400">Away</p>
          <p className={`truncate text-sm font-semibold ${game.side === "away" ? "text-navy" : "text-ink"}`}>{awayName}</p>
        </div>
        <ClubMark name={homeName} src={homeLogo} />
        <div className="flex min-w-0 flex-col items-center justify-center text-center">
          <p
            className={`text-2xl font-semibold leading-none tracking-tight ${
              completed && game.team_result ? SCORE_STYLES[game.team_result] : "text-ink"
            }`}
          >
            {scoreText}
          </p>
          {stamp && (
            <p className="mt-0.5 text-xs leading-tight text-stone-500">{completed || postponed ? stamp.dateLabel : `${stamp.weekday}, ${stamp.dateLabel}`}</p>
          )}
          {eventKind(game) !== "conference" ? (
            <div className="mt-1">
              <KindBadge kind={eventKind(game)} />
            </div>
          ) : null}
          <PlaceLink
            clubKey={clubKey}
            label={`Open ${game.venue_name}${field ? `, ${field}` : ""} on Places`}
            className="mt-0.5 flex w-full min-w-0 items-center justify-center gap-1.5 text-xs font-medium leading-tight text-stone-600 underline-offset-4 hover:underline"
          >
            <span className="min-w-0 truncate">
              {game.venue_name}
              <span className="text-stone-400"> · {game.city}, {game.state}</span>
            </span>
            {field ? <FieldBadge name={field} /> : null}
          </PlaceLink>
          <VenueGuideLink venueName={game.venue_name} city={game.city} state={game.state} className="text-xs" />
        </div>
        <ClubMark name={awayName} src={awayLogo} align="end" />
      </div>
    </article>
  );
}
