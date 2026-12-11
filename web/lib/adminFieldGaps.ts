import { ADMIN_SHELL_STYLE, adminShell } from "@/lib/adminLayout";

export type GapGame = {
  id: number;
  name: string;
  city: string;
  state: string;
  kickoff: string;
};

export type GapComplex = {
  venue_key: string;
  name: string;
  city: string;
  state: string;
  game_count: number;
};

export type FieldGaps = {
  blank_city_games: GapGame[];
  unpinned_complexes: GapComplex[];
  tbd_games: GapGame[];
};

const EXTRA_STYLE = `
h2 { font-size: 20px; line-height: 1.3; margin: 28px 0 8px; }
section .lede { margin: 0 0 12px; }
.table-wrap { overflow-x: auto; background: #fff; border: 1px solid #E4E0D4; border-radius: 16px; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid #E4E0D4; vertical-align: top; }
th { font-size: 12px; letter-spacing: 0.04em; text-transform: uppercase; color: #51565F; }
td.num { font-variant-numeric: tabular-nums; white-space: nowrap; }
form.manual { display: flex; flex-wrap: wrap; gap: 8px; align-items: end; margin-top: 8px; }
form.manual label { font-size: 13px; font-weight: 700; flex: 1 1 220px; }
form.manual input { width: 100%; min-width: 220px; border-radius: 12px; border: 1px solid #E4E0D4; padding: 10px 12px; margin-top: 6px; font: inherit; color: #14284B; background: #fff; min-height: 44px; font-variant-numeric: tabular-nums; }
button.primary { background: #F2B705; color: #14284B; border: 0; padding: 0 16px; }
.note { color: #51565F; }
`.trim();

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function textCell(value: string): string {
  const text = value.trim();
  return escapeHtml(text || "—");
}

function formatKickoff(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "America/New_York",
    timeZoneName: "short",
  }).format(date);
}

function isGapGame(value: unknown): value is GapGame {
  if (!value || typeof value !== "object") return false;
  const row = value as Partial<GapGame>;
  return typeof row.id === "number" && typeof row.name === "string" && typeof row.city === "string" && typeof row.state === "string" && typeof row.kickoff === "string";
}

function isGapComplex(value: unknown): value is GapComplex {
  if (!value || typeof value !== "object") return false;
  const row = value as Partial<GapComplex>;
  return typeof row.venue_key === "string" && typeof row.name === "string" && typeof row.city === "string" && typeof row.state === "string" && typeof row.game_count === "number";
}

export function readFieldGaps(payload: unknown): FieldGaps | null {
  if (!payload || typeof payload !== "object") return null;
  const body = payload as Partial<Record<keyof FieldGaps, unknown>>;
  if (!Array.isArray(body.blank_city_games) || !Array.isArray(body.unpinned_complexes) || !Array.isArray(body.tbd_games)) return null;
  return {
    blank_city_games: body.blank_city_games.filter(isGapGame),
    unpinned_complexes: body.unpinned_complexes.filter(isGapComplex),
    tbd_games: body.tbd_games.filter(isGapGame),
  };
}

function gameTable(rows: GapGame[]): string {
  if (!rows.length) return `<p class="empty">None.</p>`;
  return `<div class="table-wrap"><table>
<thead><tr>
<th>Name</th><th>City</th><th>State</th><th>Game id</th><th>Kickoff</th>
</tr></thead>
<tbody>
${rows
  .map(
    (row) => `<tr>
<td>${textCell(row.name)}</td>
<td>${textCell(row.city)}</td>
<td>${textCell(row.state)}</td>
<td class="num">${row.id}</td>
<td class="num">${escapeHtml(formatKickoff(row.kickoff))}</td>
</tr>`,
  )
  .join("")}
</tbody>
</table></div>`;
}

function canSavePin(row: GapComplex): boolean {
  const last = row.venue_key.lastIndexOf("|");
  const middle = last > 0 ? row.venue_key.lastIndexOf("|", last - 1) : -1;
  if (middle <= 0 || last <= middle) return false;
  const name = row.venue_key.slice(0, middle).trim();
  const city = row.venue_key.slice(middle + 1, last).trim();
  const state = row.venue_key.slice(last + 1).trim();
  return Boolean(name && city && state && row.name.trim() && row.city.trim() && row.state.trim());
}

function manualForm(row: GapComplex): string {
  if (!canSavePin(row)) return "";
  return `<form class="manual" method="post" action="/admin/field-gaps" novalidate>
<input type="hidden" name="action" value="manual">
<input type="hidden" name="venue_key" value="${escapeHtml(row.venue_key)}">
<input type="hidden" name="venue_name" value="${escapeHtml(row.name)}">
<input type="hidden" name="city" value="${escapeHtml(row.city)}">
<input type="hidden" name="state" value="${escapeHtml(row.state)}">
<label>Coordinates<input class="pin-point" type="text" name="point" autocomplete="off" spellcheck="false" placeholder="30.09074022710416, -81.56896571349351"></label>
<button class="primary" type="submit">Save manual pin</button>
</form>`;
}

function complexTable(rows: GapComplex[]): string {
  if (!rows.length) return `<p class="empty">None.</p>`;
  return `<div class="table-wrap"><table>
<thead><tr>
<th>Name</th><th>City</th><th>State</th><th>Games</th>
</tr></thead>
<tbody>
${rows
  .map(
    (row) => `<tr>
<td>${textCell(row.name)}${manualForm(row)}</td>
<td>${textCell(row.city)}</td>
<td>${textCell(row.state)}</td>
<td class="num">${row.game_count}</td>
</tr>`,
  )
  .join("")}
</tbody>
</table></div>`;
}

function gapNotice(kind: string | null): string {
  if (kind === "manual") return `<p class="note">Manual pin saved. A later lookup will not replace it. This is not a verification.</p>`;
  if (kind === "coords") return `<p class="error">Paste latitude, longitude. For example 30.09074022710416, -81.56896571349351.</p>`;
  if (kind === "error") return `<p class="error">That action did not finish.</p>`;
  return "";
}

export function fieldGapsPage(gaps: FieldGaps, failed: boolean, notice: string | null = null): string {
  const banner = `${failed ? `<p class="error">Could not load field gaps.</p>` : ""}${gapNotice(notice)}`;
  const body = adminShell(
    "field-gaps",
    `<div class="bar">
<h1>Field gaps</h1>
<form method="post" action="/api/auth/logout"><button class="ghost" type="submit">Sign out</button></form>
</div>
<p class="lede">Each list is read from the database when this page opens.</p>
${banner}
<section aria-labelledby="blank-city-heading">
<h2 id="blank-city-heading">MLS games with a blank city (${gaps.blank_city_games.length})</h2>
<p class="lede">City is blank. TBD games are in the last list.</p>
${gameTable(gaps.blank_city_games)}
</section>
<section aria-labelledby="unpinned-heading">
<h2 id="unpinned-heading">MLS complexes with a city and no pin (${gaps.unpinned_complexes.length})</h2>
<p class="lede">City is filled in. No pin row is stored for that complex. Paste latitude, longitude to save a manual pin. A later lookup will not replace it.</p>
${complexTable(gaps.unpinned_complexes)}
</section>
<section aria-labelledby="tbd-heading">
<h2 id="tbd-heading">TBD games (${gaps.tbd_games.length})</h2>
<p class="lede">Every game whose venue is TBD.</p>
${gameTable(gaps.tbd_games)}
</section>`,
  );
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer">
<title>Field gaps</title>
<style>
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; background: #FAF8F3; color: #14284B; font: 16px/1.45 "Segoe UI", system-ui, sans-serif; }
main { max-width: 1100px; margin: 0 auto; padding: 32px 20px 64px; }
h1 { font-size: 28px; line-height: 1.2; margin: 0; }
.bar { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
button { font: inherit; font-weight: 700; border-radius: 12px; min-height: 44px; cursor: pointer; }
.ghost { background: transparent; color: #14284B; border: 1px solid #E4E0D4; padding: 0 16px; }
.error { color: #8C2F2F; font-weight: 700; }
.lede { color: #51565F; }
.empty { margin: 0; }
${EXTRA_STYLE}
${ADMIN_SHELL_STYLE}
</style>
</head>
<body>
<main>
${body}
</main>
</body>
</html>`;
}
