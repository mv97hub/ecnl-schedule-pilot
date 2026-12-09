import { readFile } from "node:fs/promises";
import { join } from "node:path";

import { ImageResponse } from "next/og";
import { NextRequest } from "next/server";
import type { ReactElement, ReactNode } from "react";

import { previousDirectMatch, previousMatchLabel } from "@/lib/directMatch";
import { teamDisplayLabel } from "@/lib/format";
import { leagueBadge, upcomingDirectMatch, upcomingTitleParts } from "@/lib/formatShareText";
import type { DirectMatch, HeadToHeadReport, ScoutingAdvantage, TeamTape } from "@/lib/types";

export const size = { width: 1080, height: 860 };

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

function graphic(element: ReactElement) {
  return new ImageResponse(element, {
    width: size.width,
    height: size.height,
    headers: { "cache-control": "no-store" },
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
      <div style={{ display: "flex", height: 12, backgroundColor: GOLD }} />
      <div style={{ display: "flex", flexDirection: "column", flexGrow: 1, padding: "28px 40px 28px" }}>{children}</div>
    </div>
  );
}

function brand(icon: string | null) {
  return (
    <div style={{ display: "flex", justifyContent: "flex-end", alignItems: "center" }}>
      {icon ? (
        <div style={{ display: "flex", width: 56, height: 56, borderRadius: 14, overflow: "hidden", marginRight: 12 }}>
          {/* Satori paints <img>. next/image does not run inside ImageResponse. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={icon} alt="" width={56} height={56} />
        </div>
      ) : null}
      <div style={{ display: "flex", fontSize: 28, fontWeight: 800, borderBottom: "4px solid #F2B705", paddingBottom: 2 }}>Premier Gameday HQ</div>
    </div>
  );
}

function fallbackCard(mark: string, icon: string | null) {
  return graphic(
    shell(
      <div style={{ display: "flex", flexDirection: "column", flexGrow: 1 }}>
        <div style={{ display: "flex", fontSize: 18, fontWeight: 800, letterSpacing: 2 }}>{mark}</div>
        <div style={{ display: "flex", marginTop: 28, fontSize: 64, fontWeight: 800 }}>Match Up</div>
        <div style={{ display: "flex", marginTop: 16, fontSize: 28 }}>Choose two teams to preview a matchup.</div>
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
        width: 148,
        height: 148,
        borderRadius: 74,
        overflow: "hidden",
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: src ? WHITE : GOLD,
        border: "3px solid #14284B",
      }}
    >
      {src ? (
        // Satori paints <img>. next/image does not run inside ImageResponse.
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt="" width={148} height={148} style={{ objectFit: "contain" }} />
      ) : (
        <div style={{ display: "flex", fontSize: 44, fontWeight: 800 }}>{initials(name)}</div>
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
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: 320 }}>
      {crest(team.name, src)}
      <div style={{ display: "flex", width: 300, marginTop: 16, justifyContent: "center", textAlign: "center", fontSize: 32, fontWeight: 800, lineHeight: 1.15 }}>{teamDisplayLabel({ name: team.name, age_group: team.age_group, gender, tier: team.tier })}</div>
      <div style={{ display: "flex", marginTop: 14, backgroundColor: GOLD, color: NAVY, fontSize: 22, fontWeight: 800, padding: "8px 14px", borderRadius: 12 }}>
        {team.conference_rank != null ? `#${team.conference_rank}` : "—"}
      </div>
      <div style={{ display: "flex", marginTop: 16, fontSize: 36, fontWeight: 800 }}>{record}</div>
      <div style={{ display: "flex", marginTop: 4, fontSize: 14, fontWeight: 800, letterSpacing: 1.4 }}>W-L-D</div>
      <div style={{ display: "flex", marginTop: 16, fontSize: 52, fontWeight: 800, lineHeight: 1 }}>{pointsPerGame(team)}</div>
      <div style={{ display: "flex", marginTop: 6, fontSize: 14, fontWeight: 800, letterSpacing: 1.2 }}>POINTS PER GAME</div>
      <div style={{ display: "flex", marginTop: 16, fontSize: 14, fontWeight: 800, letterSpacing: 1.2 }}>LAST FIVE</div>
      <div style={{ display: "flex", marginTop: 10, justifyContent: "center", height: 22 }}>
        {team.last_5_form.length === 0 ? (
          <div style={{ display: "flex", fontSize: 16, fontWeight: 700 }}>No results yet</div>
        ) : (
          team.last_5_form.map((game) => (
            <div key={game.game_id} style={{ display: "flex", width: 22, height: 22, borderRadius: 11, backgroundColor: dotColor(game.result), marginLeft: 4, marginRight: 4 }} />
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
  const track = 240;
  const knob = 26;
  const center = (markerPercent(meter, favored) / 100) * track;
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: 280 }}>
      <div style={{ display: "flex", fontSize: 13, fontWeight: 800, letterSpacing: 2 }}>EDGE</div>
      <div style={{ display: "flex", position: "relative", width: track, height: 28, marginTop: 10 }}>
        <div style={{ display: "flex", position: "absolute", left: 0, top: 8, width: track, height: 12, borderRadius: 6, backgroundColor: LINE }} />
        <div style={{ display: "flex", position: "absolute", left: track / 2 - 1, top: 4, width: 2, height: 20, backgroundColor: NAVY }} />
        <div
          style={{
            display: "flex",
            position: "absolute",
            left: center - knob / 2,
            top: 1,
            width: knob,
            height: knob,
            borderRadius: knob / 2,
            backgroundColor: GOLD,
            border: "2px solid #14284B",
          }}
        />
      </div>
    </div>
  );
}

function activeGameTitle(game: DirectMatch) {
  const { date, time, place } = upcomingTitleParts(game);
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: 480, marginLeft: -60, marginRight: -60 }}>
      <div style={{ display: "flex", width: 480, justifyContent: "center", textAlign: "center", fontSize: 40, fontWeight: 800, lineHeight: 1.1 }}>{date}</div>
      {time ? (
        <div style={{ display: "flex", width: 480, marginTop: 6, justifyContent: "center", textAlign: "center", fontSize: 34, fontWeight: 800, lineHeight: 1.1 }}>{time}</div>
      ) : null}
      {place ? (
        <div style={{ display: "flex", width: 480, marginTop: 10, justifyContent: "center", textAlign: "center", fontSize: 26, fontWeight: 700, lineHeight: 1.2 }}>{place}</div>
      ) : null}
    </div>
  );
}

/** Date, time, and venue sit between the crests. The edge gauge stays under that title. */
function centerStack(meter: number, favored: ScoutingAdvantage, upcoming: DirectMatch | null) {
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", width: 360 }}>
      {upcoming ? activeGameTitle(upcoming) : <div style={{ display: "flex", height: 49 }} />}
      <div style={{ display: "flex", marginTop: upcoming ? 14 : 0 }}>{edgeMeter(meter, favored)}</div>
    </div>
  );
}

function matchupCard(data: HeadToHeadReport, crestA: string | null, crestB: string | null, gender: "boys" | "girls", icon: string | null) {
  const left = data.team_a_stats;
  const right = data.team_b_stats;
  const upcoming = upcomingDirectMatch(data);
  const previous = previousDirectMatch(data.direct_matches.games, left.team_id);
  const lastMatch = previous ? previousMatchLabel(previous, left.team_id) : null;
  const report = data.scouting_report;
  return graphic(
    shell(
      <div style={{ display: "flex", flexDirection: "column", flexGrow: 1, width: 1000 }}>
        <div style={{ display: "flex", width: 1000, fontSize: 16, fontWeight: 800, letterSpacing: 1.1, lineHeight: 1.3 }}>{leagueBadge(data)}</div>
        <div style={{ display: "flex", width: 1000, marginTop: 28, justifyContent: "space-between", alignItems: "flex-start" }}>
          {teamColumn(left, crestA, gender)}
          {centerStack(report.edge_meter, report.favored_team, upcoming)}
          {teamColumn(right, crestB, gender)}
        </div>
        {lastMatch ? (
          <div style={{ display: "flex", width: 1000, marginTop: 28, justifyContent: "center", textAlign: "center", fontSize: 26, fontWeight: 800, lineHeight: 1.3 }}>{lastMatch}</div>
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

async function loadCrest(url: string | null | undefined): Promise<string | null> {
  if (!url || !/^https?:\/\//i.test(url)) return null;
  try {
    const response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(4000) });
    if (!response.ok) return null;
    const bytes = new Uint8Array(await response.arrayBuffer());
    if (bytes.byteLength < 24 || bytes.byteLength > 1_000_000) return null;
    const mime = sniff(bytes);
    if (!mime) return null;
    return `data:${mime};base64,${Buffer.from(bytes).toString("base64")}`;
  } catch {
    return null;
  }
}

function teamId(value: string | null): string | null {
  if (!value || !/^[1-9]\d*$/.test(value)) return null;
  return value;
}

async function loadAppIcon(): Promise<string | null> {
  const paths = [join(process.cwd(), "public/app-icon.png"), join(process.cwd(), "web/public/app-icon.png")];
  for (const path of paths) {
    try {
      const bytes = await readFile(path);
      if (bytes.byteLength < 24) continue;
      return `data:image/png;base64,${bytes.toString("base64")}`;
    } catch {
      continue;
    }
  }
  return null;
}

export async function GET(request: NextRequest) {
  const icon = await loadAppIcon();
  const mark = request.nextUrl.searchParams.get("gender") === "girls" ? "ECNL GIRLS" : "ECNL BOYS";
  const teamA = teamId(request.nextUrl.searchParams.get("teamA"));
  const teamB = teamId(request.nextUrl.searchParams.get("teamB"));
  const conferenceOnly = request.nextUrl.searchParams.get("conferenceOnly");
  if (!teamA || !teamB || teamA === teamB) return fallbackCard(mark, icon);
  const conference = conferenceOnly === "1" || conferenceOnly === "true" ? "true" : "false";
  const api = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
  try {
    const response = await fetch(`${api}/head-to-head?team_a_id=${teamA}&team_b_id=${teamB}&conference_only=${conference}`, { cache: "no-store" });
    if (!response.ok) return fallbackCard(mark, icon);
    const data = (await response.json()) as HeadToHeadReport;
    if (!data.team_a_stats?.name || !data.team_b_stats?.name || !data.scouting_report) return fallbackCard(mark, icon);
    const gender = request.nextUrl.searchParams.get("gender") === "girls" ? "girls" : "boys";
    const [crestA, crestB] = await Promise.all([loadCrest(data.team_a_stats.logo_url), loadCrest(data.team_b_stats.logo_url)]);
    try {
      return matchupCard(data, crestA, crestB, gender, icon);
    } catch (error) {
      rethrowNext(error);
      return matchupCard(data, null, null, gender, icon);
    }
  } catch (error) {
    rethrowNext(error);
    return fallbackCard(mark, icon);
  }
}
