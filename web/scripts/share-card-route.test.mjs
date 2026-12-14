/**
 * Hits both share URLs on a running `next start` and checks PNG bytes.
 * NEXT_PUBLIC_API_URL must point at this mock (default http://127.0.0.1:8765).
 *
 *   node scripts/share-card-route.test.mjs
 */
import { createServer } from "node:http";
import { spawn } from "node:child_process";
import sharp from "sharp";

const API_PORT = Number(process.env.SHARE_TEST_API_PORT || 8765);
const WEB_PORT = Number(process.env.SHARE_TEST_WEB_PORT || 3456);
const API = `http://127.0.0.1:${API_PORT}`;
const WEB = `http://127.0.0.1:${WEB_PORT}`;

const seen = [];

function tape(id, name) {
  const record = { gp: 4, w: 3, l: 1, d: 0, gf: 8, ga: 2, gd: 6, pts: 9, ppg: 2.25 };
  const split = { gp: 2, w: 1, l: 1, d: 0, ppg: 1.5 };
  return {
    team_id: id,
    name,
    logo_url: `${API}/logos/${id}`,
    age_group: "U15",
    tier: "ECNL",
    conference: "Southeast",
    conference_rank: 3,
    official_ppg: 2.1,
    overall_record: record,
    home_record: split,
    away_record: split,
    avg_gf: 2,
    avg_ga: 0.5,
    last_5_form: [{ game_id: id * 10, date: "2026-03-01", opponent_name: "Other FC", result: "W", score: "2-0", venue_type: "H" }],
  };
}

const report = {
  team_a_stats: tape(11, "Alpha FC"),
  team_b_stats: tape(22, "Beta FC"),
  direct_matches: { summary: { team_a_wins: 1, team_b_wins: 0, draws: 0, team_a_goals: 2, team_b_goals: 1 }, games: [] },
  common_opponents: [],
  common_opponents_rollup: {
    team_a_vs_common: { gp: 0, w: 0, l: 0, d: 0, gf: 0, ga: 0, gd: 0, ppg: 0 },
    team_b_vs_common: { gp: 0, w: 0, l: 0, d: 0, gf: 0, ga: 0, gd: 0, ppg: 0 },
  },
  scouting_report: {
    verdict_headline: "Even",
    favored_team: "even",
    edge_meter: 0,
    projected_tempo: "Balanced Matchup",
    insights: [],
  },
};

const crest = await sharp({
  create: { width: 74, height: 74, channels: 4, background: { r: 20, g: 40, b: 180, alpha: 1 } },
}).png().toBuffer();

const api = createServer((req, res) => {
  const url = new URL(req.url, API);
  seen.push(url.pathname + url.search);
  if (url.pathname === "/head-to-head") {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify(report));
    return;
  }
  if (url.pathname === "/logos/11/card") {
    res.writeHead(200, { "content-type": "image/png" });
    res.end(crest);
    return;
  }
  res.writeHead(404);
  res.end();
});

await new Promise((resolve) => api.listen(API_PORT, "127.0.0.1", resolve));

const web = spawn(process.execPath, ["node_modules/next/dist/bin/next", "start", "-p", String(WEB_PORT), "-H", "127.0.0.1"], {
  cwd: new URL("..", import.meta.url).pathname,
  env: { ...process.env, NEXT_PUBLIC_API_URL: API },
  stdio: ["ignore", "pipe", "pipe"],
});
let webLog = "";
web.stdout.on("data", (chunk) => {
  webLog += chunk.toString();
});
web.stderr.on("data", (chunk) => {
  webLog += chunk.toString();
});

function isPng(bytes) {
  return bytes.length >= 8 && bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47;
}

async function ready() {
  const deadline = Date.now() + 30_000;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`${WEB}/api/og/h2h`);
      if (response.ok) return;
    } catch {
      // still booting
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`next start did not answer\n${webLog.slice(-2000)}`);
}

async function get(path) {
  const response = await fetch(`${WEB}${path}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  return { status: response.status, type: response.headers.get("content-type"), bytes };
}

function assertPng(label, result) {
  if (result.status !== 200 || result.type !== "image/png" || !isPng(result.bytes)) {
    throw new Error(`${label} was not a PNG (${result.status} ${result.type} ${result.bytes.length} bytes)`);
  }
}

let failed = false;
try {
  await ready();
  const missingH2h = await get("/api/og/h2h");
  const missingAway = await get("/api/og/away-day");
  const sameTeam = await get("/api/og/h2h?teamA=11&teamB=11");
  const boys = await get("/api/og/h2h?teamA=11&teamB=22");
  const girls = await get("/api/og/away-day?teamA=11&teamB=22&gender=girls");
  const conference = await get("/api/og/h2h?teamA=11&teamB=22&conferenceOnly=1&gender=girls");
  assertPng("h2h fallback", missingH2h);
  assertPng("away-day fallback", missingAway);
  assertPng("same team fallback", sameTeam);
  assertPng("boys card", boys);
  assertPng("girls card", girls);
  assertPng("conference card", conference);
  if (boys.bytes.equals(girls.bytes)) throw new Error("girls card matched the boys card");
  const head = seen.filter((path) => path.startsWith("/head-to-head"));
  if (!head.some((path) => path.includes("conference_only=false"))) throw new Error(`missing conference_only=false in ${head.join(" | ")}`);
  if (!head.some((path) => path.includes("conference_only=true"))) throw new Error(`missing conference_only=true in ${head.join(" | ")}`);
  if (seen.some((path) => path === "/logos/11" || path.startsWith("/logos/11?"))) throw new Error("share route fetched the full crest");
  if (!seen.includes("/logos/11/card")) throw new Error("share route did not read the stored 74px crest");
  console.log(JSON.stringify({
    fallback: missingH2h.bytes.length,
    away: missingAway.bytes.length,
    boys: boys.bytes.length,
    girls: girls.bytes.length,
    conference: conference.bytes.length,
    magic: "89504e47",
    head,
  }));
} catch (error) {
  failed = true;
  console.error(error);
} finally {
  web.kill("SIGKILL");
  api.closeAllConnections?.();
  api.close();
  setTimeout(() => process.exit(failed ? 1 : 0), 200);
}
