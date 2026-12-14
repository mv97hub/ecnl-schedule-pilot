import { readFile } from "node:fs/promises";
import { join } from "node:path";

import { NextRequest } from "next/server";
import type { ReactElement, ReactNode } from "react";

import { previousDirectMatch, previousMatchLabel } from "@/lib/directMatch";
import { teamDisplayLabel } from "@/lib/format";
import { leagueBadge, upcomingDirectMatch, upcomingTitleParts } from "@/lib/formatShareText";
import { renderShareCard } from "@/lib/renderShareCard";
import type { DirectMatch, HeadToHeadReport, ScoutingAdvantage, TeamTape } from "@/lib/types";

export const size = { width: 540, height: 430 };

const BONE = "#FAF8F3";
const NAVY = "#14284B";
const GOLD = "#F2B705";
const LINE = "#E4E0D4";
const WHITE = "#FFFFFF";
const WIN = "#1F9D63";
const DRAW = "#C98A0B";
const LOSS = "#D64545";

const NEXT_DIGESTS = new Set(["NEXT_PRERENDER_INTERRUPTED", "HANGING_PROMISE_REJECTION", "DYNAMIC_SERVER_USAGE", "BAILOUT_TO_CLIENT_SIDE_RENDERING"]);

function rethrowNext(error: unknown) {
  if (typeof error === "object" && error !== null && "digest" in error && NEXT_DIGESTS.has(String((error as { digest: unknown }).digest))) {
    throw error;
  }
}

async function graphic(element: ReactElement) {
  const png = await renderShareCard(element, size);
  return new Response(new Uint8Array(png), {
    headers: {
      "content-type": "image/png",
      "cache-control": "no-store",
    },
  });
}

function shell(children: ReactNode) {
  return (
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        backgroundColor: BONE,
        color: NAVY,
        fontFamily: "sans-serif",
      }}
    >
      <div style={{ display: "flex", height: 6, backgroundColor: GOLD }} />
      <div style={{ display: "flex", flexDirection: "column", flexGrow: 1, padding: "14px 20px 14px" }}>{children}</div>
    </div>
  );
}

function brand(icon: string | null) {
  return (
    <div style={{ display: "flex", justifyContent: "flex-end", alignItems: "center" }}>
      {icon ? (
        <div style={{ display: "flex", width: 28, height: 28, borderRadius: 7, overflow: "hidden", marginRight: 6 }}>
          {/* Satori paints <img>. next/image does not run inside ImageResponse. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={icon} alt="" width={28} height={28} />
        </div>
      ) : null}
      <div style={{ display: "flex", fontSize: 14, fontWeight: 800, borderBottom: "2px solid #F2B705", paddingBottom: 1 }}>Premier Gameday HQ</div>
    </div>
  );
}

async function fallbackCard(mark: string, icon: string | null) {
  return graphic(
    shell(
      <div style={{ display: "flex", flexDirection: "column", flexGrow: 1 }}>
        <div style={{ display: "flex", fontSize: 9, fontWeight: 800, letterSpacing: 1 }}>{mark}</div>
        <div style={{ display: "flex", marginTop: 14, fontSize: 32, fontWeight: 800 }}>Match Up</div>
        <div style={{ display: "flex", marginTop: 8, fontSize: 14 }}>Choose two teams to preview a matchup.</div>
        <div style={{ display: "flex", flexGrow: 1 }} />
        {brand(icon)}
      </div>,
    ),
  );
}

function initials(name: string): string {
  const words = name.replace(/[^A-Za-z0-9 ]/g, " ").split(/\s+/).filter(Boolean);
  const letters = words.slice(0, 2).map((word) => word[0]?.toUpperCase() ?? "");
  return letters.join("") || "FC";
}

function crest(name: string, src: string | null) {
  return (
    <div
      style={{
        display: "flex",
        width: 74,
        height: 74,
        borderRadius: 37,
        overflow: "hidden",
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: src ? WHITE : GOLD,
        border: "1.5px solid #14284B",
      }}
    >
      {src ? (
        // Satori paints <img>. next/image does not run inside ImageResponse.
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt="" width={74} height={74} style={{ objectFit: "contain" }} />
      ) : (
        <div style={{ display: "flex", fontSize: 22, fontWeight: 800 }}>{initials(name)}</div>
      )}
    </div>
  );
}

function dotColor(result: "W" | "L" | "D"): string {
  if (result === "W") return WIN;
  if (result === "L") return LOSS;
  return DRAW;
}

function pointsPerGame(team: TeamTape): string {
  return (team.official_ppg ?? team.overall_record.ppg).toFixed(2);
}

function teamColumn(team: TeamTape, src: string | null, gender: "boys" | "girls") {
  const record = `${team.overall_record.w}-${team.overall_record.l}-${team.overall_record.d}`;
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: 160 }}>
      {crest(team.name, src)}
      <div style={{ display: "flex", width: 150, marginTop: 8, justifyContent: "center", textAlign: "center", fontSize: 16, fontWeight: 800, lineHeight: 1.15 }}>{teamDisplayLabel({ name: team.name, age_group: team.age_group, gender, tier: team.tier })}</div>
      <div style={{ display: "flex", marginTop: 7, backgroundColor: GOLD, color: NAVY, fontSize: 11, fontWeight: 800, padding: "4px 7px", borderRadius: 6 }}>
        {team.conference_rank != null ? `#${team.conference_rank}` : "—"}
      </div>
      <div style={{ display: "flex", marginTop: 8, fontSize: 18, fontWeight: 800 }}>{record}</div>
      <div style={{ display: "flex", marginTop: 2, fontSize: 7, fontWeight: 800, letterSpacing: 0.7 }}>W-L-D</div>
      <div style={{ display: "flex", marginTop: 8, fontSize: 26, fontWeight: 800, lineHeight: 1 }}>{pointsPerGame(team)}</div>
      <div style={{ display: "flex", marginTop: 3, fontSize: 7, fontWeight: 800, letterSpacing: 0.6 }}>POINTS PER GAME</div>
      <div style={{ display: "flex", marginTop: 8, fontSize: 7, fontWeight: 800, letterSpacing: 0.6 }}>LAST FIVE</div>
      <div style={{ display: "flex", marginTop: 5, justifyContent: "center", height: 11 }}>
        {team.last_5_form.length === 0 ? (
          <div style={{ display: "flex", fontSize: 8, fontWeight: 700 }}>No results yet</div>
        ) : (
          team.last_5_form.map((game) => (
            <div key={game.game_id} style={{ display: "flex", width: 11, height: 11, borderRadius: 5.5, backgroundColor: dotColor(game.result), marginLeft: 2, marginRight: 2 }} />
          ))
        )}
      </div>
    </div>
  );
}

/** Same placement as mobile EdgeMeter: favored_team picks the side, and the distance is |edge_meter|. */
function markerPercent(meter: number, favored: ScoutingAdvantage): number {
  const magnitude = Math.max(0, Math.min(100, Math.abs(meter)));
  const toward = favored === "team_a" ? -magnitude : favored === "team_b" ? magnitude : 0;
  return ((toward + 100) / 200) * 100;
}

function edgeMeter(meter: number, favored: ScoutingAdvantage) {
  const track = 120;
  const knob = 13;
  const center = (markerPercent(meter, favored) / 100) * track;
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: 140 }}>
      <div style={{ display: "flex", fontSize: 6.5, fontWeight: 800, letterSpacing: 1 }}>EDGE</div>
      <div style={{ display: "flex", position: "relative", width: track, height: 14, marginTop: 5 }}>
        <div style={{ display: "flex", position: "absolute", left: 0, top: 4, width: track, height: 6, borderRadius: 3, backgroundColor: LINE }} />
        <div style={{ display: "flex", position: "absolute", left: track / 2 - 0.5, top: 2, width: 1, height: 10, backgroundColor: NAVY }} />
        <div
          style={{
            display: "flex",
            position: "absolute",
            left: center - knob / 2,
            top: 0.5,
            width: knob,
            height: knob,
            borderRadius: knob / 2,
            backgroundColor: GOLD,
            border: "1px solid #14284B",
          }}
        />
      </div>
    </div>
  );
}

function activeGameTitle(game: DirectMatch) {
  const { date, time, place } = upcomingTitleParts(game);
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: 240, marginLeft: -30, marginRight: -30 }}>
      <div style={{ display: "flex", width: 240, justifyContent: "center", textAlign: "center", fontSize: 20, fontWeight: 800, lineHeight: 1.1 }}>{date}</div>
      {time ? (
        <div style={{ display: "flex", width: 240, marginTop: 3, justifyContent: "center", textAlign: "center", fontSize: 17, fontWeight: 800, lineHeight: 1.1 }}>{time}</div>
      ) : null}
      {place ? (
        <div style={{ display: "flex", width: 240, marginTop: 5, justifyContent: "center", textAlign: "center", fontSize: 13, fontWeight: 700, lineHeight: 1.2 }}>{place}</div>
      ) : null}
    </div>
  );
}

/** Date, time, and venue sit between the crests. The edge gauge stays under that title. */
function centerStack(meter: number, favored: ScoutingAdvantage, upcoming: DirectMatch | null) {
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: 180 }}>
      {upcoming ? activeGameTitle(upcoming) : <div style={{ display: "flex", height: 24.5 }} />}
      <div style={{ display: "flex", marginTop: upcoming ? 7 : 0 }}>{edgeMeter(meter, favored)}</div>
    </div>
  );
}

async function matchupCard(data: HeadToHeadReport, crestA: string | null, crestB: string | null, gender: "boys" | "girls", icon: string | null) {
  const left = data.team_a_stats;
  const right = data.team_b_stats;
  const upcoming = upcomingDirectMatch(data);
  const previous = previousDirectMatch(data.direct_matches.games, left.team_id);
  const lastMatch = previous ? previousMatchLabel(previous, left.team_id) : null;
  const report = data.scouting_report;
  return graphic(
    shell(
      <div style={{ display: "flex", flexDirection: "column", flexGrow: 1, width: 500 }}>
        <div style={{ display: "flex", width: 500, fontSize: 8, fontWeight: 800, letterSpacing: 0.55, lineHeight: 1.3 }}>{leagueBadge(data)}</div>
        <div style={{ display: "flex", width: 500, marginTop: 14, justifyContent: "space-between", alignItems: "flex-start" }}>
          {teamColumn(left, crestA, gender)}
          {centerStack(report.edge_meter, report.favored_team, upcoming)}
          {teamColumn(right, crestB, gender)}
        </div>
        {lastMatch ? (
          <div style={{ display: "flex", width: 500, marginTop: 14, justifyContent: "center", textAlign: "center", fontSize: 13, fontWeight: 800, lineHeight: 1.3 }}>{lastMatch}</div>
        ) : null}
        <div style={{ display: "flex", flexGrow: 1 }} />
        {brand(icon)}
      </div>,
    ),
  );
}

function sniff(bytes: Uint8Array): "image/png" | "image/jpeg" | null {
  if (bytes.length >= 8 && bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47) return "image/png";
  if (bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return "image/jpeg";
  return null;
}

function clubIdFromLogo(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const match = new URL(url).pathname.match(/\/logos\/([1-9]\d*)$/);
    return match?.[1] ?? null;
  } catch {
    return null;
  }
}

/** Stored 74px crest. The original file stays on /logos/{id}. This request does not resize. */
async function loadCrest(api: string, url: string | null | undefined): Promise<string | null> {
  const clubId = clubIdFromLogo(url);
  if (!clubId) return null;
  try {
    const response = await fetch(`${api}/logos/${clubId}/card`, { cache: "no-store", signal: AbortSignal.timeout(4000) });
    if (!response.ok) return null;
    const bytes = new Uint8Array(await response.arrayBuffer());
    if (bytes.byteLength < 24 || bytes.byteLength > 100_000) return null;
    if (sniff(bytes) !== "image/png") return null;
    return `data:image/png;base64,${Buffer.from(bytes).toString("base64")}`;
  } catch {
    return null;
  }
}

function teamId(value: string | null): string | null {
  if (!value || !/^[1-9]\d*$/.test(value)) return null;
  return value;
}

async function iconData(path: string): Promise<string | null> {
  try {
    const bytes = await readFile(/*turbopackIgnore: true*/ path);
    if (bytes.byteLength < 24 || bytes.byteLength > 20_000) return null;
    return `data:image/png;base64,${bytes.toString("base64")}`;
  } catch {
    return null;
  }
}

async function loadAppIcon(): Promise<string | null> {
  return (
    (await iconData(join(process.cwd(), "public/app-icon-28.png"))) ??
    (await iconData(join(process.cwd(), "web/public/app-icon-28.png")))
  );
}

export async function GET(request: NextRequest) {
  const icon = await loadAppIcon();
  const mark = request.nextUrl.searchParams.get("gender") === "girls" ? "ECNL GIRLS" : "ECNL BOYS";
  const teamA = teamId(request.nextUrl.searchParams.get("teamA"));
  const teamB = teamId(request.nextUrl.searchParams.get("teamB"));
  const conferenceOnly = request.nextUrl.searchParams.get("conferenceOnly");
  if (!teamA || !teamB || teamA === teamB) return fallbackCard(mark, icon);
  const conference = conferenceOnly === "1" || conferenceOnly === "true" ? "true" : "false";
  const api = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");
  try {
    const response = await fetch(`${api}/head-to-head?team_a_id=${teamA}&team_b_id=${teamB}&conference_only=${conference}`, { cache: "no-store" });
    if (!response.ok) return fallbackCard(mark, icon);
    const data = (await response.json()) as HeadToHeadReport;
    if (!data.team_a_stats?.name || !data.team_b_stats?.name || !data.scouting_report) return fallbackCard(mark, icon);
    const gender = request.nextUrl.searchParams.get("gender") === "girls" ? "girls" : "boys";
    const [crestA, crestB] = await Promise.all([loadCrest(api, data.team_a_stats.logo_url), loadCrest(api, data.team_b_stats.logo_url)]);
    try {
      return await matchupCard(data, crestA, crestB, gender, icon);
    } catch (error) {
      rethrowNext(error);
      return await matchupCard(data, null, null, gender, icon);
    }
  } catch (error) {
    rethrowNext(error);
    return await fallbackCard(mark, icon);
  }
}
