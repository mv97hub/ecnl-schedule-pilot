import { ADMIN_SHELL_STYLE, adminShell } from "@/lib/adminLayout";

export const PAGE_SIZE = 50;
export const MAX_GAPS_BYTES = 512 * 1024;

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

export type BlankCityLocation = {
  name: string;
  game_count: number;
  state: string;
};

export type GapPage<T> = {
  total: number;
  page: number;
  rows: T[];
};

export type FieldGaps = {
  blank_city_locations: GapPage<BlankCityLocation>;
  unpinned_complexes: GapPage<GapComplex>;
  tbd_games: GapPage<GapGame>;
};

export type GapPages = {
  blank: number;
  complex: number;
  tbd: number;
};

const EXTRA_STYLE = `
h2 { font-size: 20px; line-height: 1.3; margin: 28px 0 8px; }
section .lede { margin: 0 0 12px; }
.table-wrap { overflow-x: auto; background: #fff; border: 1px solid #E4E0D4; border-radius: 16px; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid #E4E0D4; vertical-align: top; }
th { font-size: 12px; letter-spacing: 0.04em; text-transform: uppercase; color: #51565F; }
td.num { font-variant-numeric: tabular-nums; white-space: nowrap; }
form.manual, form.pin, form.merge { display: flex; flex-wrap: wrap; gap: 8px; align-items: end; margin-top: 8px; }
form.merge { margin: 0 0 12px; }
form.manual label, form.pin label, form.merge label { font-size: 13px; font-weight: 700; flex: 1 1 160px; }
form.manual input, form.pin input, form.merge input[type="text"] { width: 100%; min-width: 140px; border-radius: 12px; border: 1px solid #E4E0D4; padding: 10px 12px; margin-top: 6px; font: inherit; color: #14284B; background: #fff; min-height: 44px; font-variant-numeric: tabular-nums; }
form.merge label { flex: 1 1 280px; }
td.pick { width: 52px; text-align: center; }
td.pick input { width: 22px; height: 22px; accent-color: #14284B; }
button.primary { background: #F2B705; color: #14284B; border: 0; padding: 0 16px; }
input.place { width: 100%; min-width: 8rem; border-radius: 12px; border: 1px solid #E4E0D4; padding: 8px 10px; font: inherit; color: #14284B; background: #fff; min-height: 44px; }
input.state { min-width: 4.5rem; max-width: 5.5rem; }
form.city { margin: 0; }
td.save { white-space: nowrap; }
.note { color: #51565F; }
.pager { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin: 16px 0; }
.pager a, .pager span.ghost { display: inline-flex; align-items: center; justify-content: center; min-height: 44px; padding: 0 16px; text-decoration: none; border-radius: 12px; color: #14284B; }
.pager span.ghost[aria-disabled="true"] { opacity: 0.45; }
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

function countText(total: number): string {
  return total.toLocaleString("en-US");
}

export function gapPageNumber(value: string | null): number {
  const parsed = Number(value || "1");
  if (!Number.isInteger(parsed) || parsed < 1) return 1;
  if (parsed > 100_000) return 100_000;
  return parsed;
}

export type CoordinatePair = { latitude: string; longitude: string };

function pasteText(value: string): string {
  return value.replace(/\u00a0/g, " ").replace(/\u202f/g, " ").trim();
}

function coordinate(value: string, low: number, high: number): string | null {
  const text = pasteText(value);
  if (!/^-?\d+(?:\.\d+)?$/.test(text)) return null;
  const number = Number(text);
  if (!Number.isFinite(number) || number < low || number > high) return null;
  return text;
}

/** One pasted box: latitude, optional space, comma, optional space, longitude. */
export function coordinatePair(value: string): CoordinatePair | null {
  const match = pasteText(value).match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/);
  if (!match) return null;
  const latitude = Number(match[1]);
  const longitude = Number(match[2]);
  if (!Number.isFinite(latitude) || latitude < -90 || latitude > 90) return null;
  if (!Number.isFinite(longitude) || longitude < -180 || longitude > 180) return null;
  return { latitude: match[1], longitude: match[2] };
}

/**
 * Blank-city pin boxes. The longitude box is first.
 * A Google Maps paste in either box is latitude, then longitude.
 * A single number still belongs in its own box.
 */
export function blankCityPinPoint(latitudeValue: string, longitudeValue: string): CoordinatePair | null {
  const latitudeText = pasteText(latitudeValue);
  const longitudeText = pasteText(longitudeValue);
  const pastedLongitude = coordinatePair(longitudeText);
  const pastedLatitude = coordinatePair(latitudeText);
  if (pastedLongitude && (!latitudeText || pastedLatitude)) return pastedLongitude;
  if (pastedLatitude && !longitudeText) return pastedLatitude;
  const latitude = coordinate(latitudeText, -90, 90);
  const longitude = coordinate(longitudeText, -180, 180);
  if (!latitude || !longitude) return null;
  return { latitude, longitude };
}

const NOTICES = new Set([
  "manual",
  "pin",
  "pincoords",
  "coords",
  "error",
  "saved",
  "empty",
  "missing",
  "state",
  "citylen",
  "merged",
  "same",
  "mergename",
  "mergemissing",
  "mergeempty",
]);

export function fieldGapsHref(pages: GapPages, notice: string | null = null, hash = "", updated: number | null = null): string {
  const params = new URLSearchParams();
  if (pages.blank > 1) params.set("blank_page", String(pages.blank));
  if (pages.complex > 1) params.set("complex_page", String(pages.complex));
  if (pages.tbd > 1) params.set("tbd_page", String(pages.tbd));
  if (notice && NOTICES.has(notice)) params.set("notice", notice);
  if ((notice === "saved" || notice === "merged") && updated && Number.isInteger(updated) && updated > 0) params.set("updated", String(updated));
  const query = params.toString();
  const path = query ? `/admin/field-gaps?${query}` : "/admin/field-gaps";
  return hash ? `${path}#${hash}` : path;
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

function isBlankCityLocation(value: unknown): value is BlankCityLocation {
  if (!value || typeof value !== "object") return false;
  const row = value as Partial<BlankCityLocation>;
  return typeof row.name === "string" && typeof row.state === "string" && Number.isInteger(row.game_count) && (row.game_count as number) >= 0;
}

function readCount(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 0) return null;
  return value;
}

function readPageNumber(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 1 || value > 100_000) return null;
  return value;
}

function readList<T>(value: unknown, isRow: (row: unknown) => row is T): GapPage<T> | null {
  if (!value || typeof value !== "object") return null;
  const body = value as { total?: unknown; page?: unknown; rows?: unknown };
  const total = readCount(body.total);
  const page = readPageNumber(body.page);
  if (total === null || page === null || !Array.isArray(body.rows)) return null;
  const limited = body.rows.length > PAGE_SIZE ? body.rows.slice(0, PAGE_SIZE) : body.rows;
  const rows: T[] = [];
  for (const row of limited) {
    if (isRow(row)) rows.push(row);
  }
  return { total, page, rows };
}

export function readFieldGaps(payload: unknown): FieldGaps | null {
  if (!payload || typeof payload !== "object") return null;
  const body = payload as { page_size?: unknown; blank_city_locations?: unknown; unpinned_complexes?: unknown; tbd_games?: unknown };
  if (body.page_size !== PAGE_SIZE) return null;
  const blank = readList(body.blank_city_locations, isBlankCityLocation);
  const complexes = readList(body.unpinned_complexes, isGapComplex);
  const tbd = readList(body.tbd_games, isGapGame);
  if (!blank || !complexes || !tbd) return null;
  return { blank_city_locations: blank, unpinned_complexes: complexes, tbd_games: tbd };
}

export function parseFieldGapsBody(bytes: Uint8Array): FieldGaps | null {
  if (bytes.byteLength > MAX_GAPS_BYTES) return null;
  let payload: unknown;
  try {
    payload = JSON.parse(new TextDecoder().decode(bytes));
  } catch {
    return null;
  }
  return readFieldGaps(payload);
}

export async function takeLimitedBytes(stream: ReadableStream<Uint8Array>, maxBytes: number): Promise<Uint8Array | null> {
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let received = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (!value?.byteLength) continue;
      if (received + value.byteLength > maxBytes) {
        await reader.cancel();
        return null;
      }
      received += value.byteLength;
      chunks.push(value);
    }
  } catch {
    await reader.cancel().catch(() => undefined);
    return null;
  }
  const bytes = new Uint8Array(received);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return bytes;
}

function pageRows<T>(rows: T[]): T[] {
  return rows.length > PAGE_SIZE ? rows.slice(0, PAGE_SIZE) : rows;
}

function gameTable(rows: GapGame[], total: number): string {
  const page = pageRows(rows);
  if (!page.length) {
    return total > 0 ? `<p class="empty">No games on this page.</p>` : `<p class="empty">None.</p>`;
  }
  return `<div class="table-wrap"><table>
<thead><tr>
<th>Name</th><th>City</th><th>State</th><th>Game id</th><th>Kickoff</th>
</tr></thead>
<tbody>
${page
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

function placeLabel(kind: string, name: string): string {
  const place = name.trim();
  return place ? `${kind} for ${place}` : kind;
}

function pickBox(name: string, value: string, label: string): string {
  return `<td class="pick"><input form="merge-fields" type="checkbox" name="${name}" value="${escapeHtml(value)}" aria-label="${escapeHtml(label)}"></td>`;
}

function pinForm(row: BlankCityLocation, pages: GapPages): string {
  const place = row.name.trim();
  return `<form class="pin" method="post" action="/admin/field-gaps">
<input type="hidden" name="action" value="pin">
${hiddenPages(pages)}
<input type="hidden" name="location" value="${escapeHtml(row.name)}">
<label>Longitude<input type="text" name="longitude" inputmode="decimal" autocomplete="off" spellcheck="false" placeholder="28.400011, -81.206240" aria-label="${escapeHtml(placeLabel("Longitude", place))}"></label>
<label>Latitude<input type="text" name="latitude" inputmode="decimal" autocomplete="off" spellcheck="false" placeholder="30.09074022710416" aria-label="${escapeHtml(placeLabel("Latitude", place))}"></label>
<button class="primary" type="submit">Save pin</button>
</form>`;
}

function locationTable(rows: BlankCityLocation[], total: number, pages: GapPages): string {
  const page = pageRows(rows);
  if (!page.length) {
    return total > 0 ? `<p class="empty">No locations on this page.</p>` : `<p class="empty">None.</p>`;
  }
  return `<div class="table-wrap"><table>
<thead><tr>
<th>Pick</th><th>Name</th><th>Games</th><th>City</th><th>State</th><th>Save</th>
</tr></thead>
<tbody>
${page
  .map((row, index) => {
    const formId = `blank-city-${index}`;
    return `<tr>
${pickBox("pick_location", row.name, `Include ${row.name.trim() || "location"} in one complex`)}
<td>${textCell(row.name)}${pinForm(row, pages)}</td>
<td class="num">${row.game_count}</td>
<td><input form="${formId}" class="place" type="text" name="city" maxlength="80" autocomplete="off" aria-label="${escapeHtml(placeLabel("City", row.name))}"></td>
<td><input form="${formId}" class="place state" type="text" name="state" maxlength="2" autocomplete="off" spellcheck="false" aria-label="${escapeHtml(placeLabel("State", row.name))}" value="${escapeHtml(row.state)}"></td>
<td class="save"><form id="${formId}" class="city" method="post" action="/admin/field-gaps">
<input type="hidden" name="action" value="city">
${hiddenPages(pages)}
<input type="hidden" name="location" value="${escapeHtml(row.name)}">
<button class="primary" type="submit">Save</button>
</form></td>
</tr>`;
  })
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

function hiddenPages(pages: GapPages): string {
  return `<input type="hidden" name="blank_page" value="${pages.blank}"><input type="hidden" name="complex_page" value="${pages.complex}"><input type="hidden" name="tbd_page" value="${pages.tbd}">`;
}

function manualForm(row: GapComplex, pages: GapPages): string {
  if (!canSavePin(row)) return "";
  return `<form class="manual" method="post" action="/admin/field-gaps" novalidate>
<input type="hidden" name="action" value="manual">
${hiddenPages(pages)}
<input type="hidden" name="venue_key" value="${escapeHtml(row.venue_key)}">
<input type="hidden" name="venue_name" value="${escapeHtml(row.name)}">
<input type="hidden" name="city" value="${escapeHtml(row.city)}">
<input type="hidden" name="state" value="${escapeHtml(row.state)}">
<label>Coordinates<input class="pin-point" type="text" name="point" autocomplete="off" spellcheck="false" placeholder="30.09074022710416, -81.56896571349351"></label>
<button class="primary" type="submit">Save manual pin</button>
</form>`;
}

function complexTable(rows: GapComplex[], total: number, pages: GapPages): string {
  const page = pageRows(rows);
  if (!page.length) {
    return total > 0 ? `<p class="empty">No complexes on this page.</p>` : `<p class="empty">None.</p>`;
  }
  return `<div class="table-wrap"><table>
<thead><tr>
<th>Pick</th><th>Name</th><th>City</th><th>State</th><th>Games</th>
</tr></thead>
<tbody>
${page
  .map(
    (row) => `<tr>
${pickBox("pick_venue_key", row.venue_key, `Include ${row.name.trim() || "complex"} in one complex`)}
<td>${textCell(row.name)}${manualForm(row, pages)}</td>
<td>${textCell(row.city)}</td>
<td>${textCell(row.state)}</td>
<td class="num">${row.game_count}</td>
</tr>`,
  )
  .join("")}
</tbody>
</table></div>`;
}

function mergeForm(pages: GapPages): string {
  return `<form id="merge-fields" class="merge" method="post" action="/admin/field-gaps">
<input type="hidden" name="action" value="merge">
${hiddenPages(pages)}
<label>Corrected complex name<input type="text" name="complex_name" maxlength="160" autocomplete="off" required aria-label="Corrected complex name"></label>
<button class="primary" type="submit">Combine into one complex</button>
</form>
<p class="lede">Check rows on this page in either list. The name you type is the complex, and a field number on a checked name is stored as the pitch. City and state stay as they are.</p>`;
}

function pageCount(total: number): number {
  if (total <= 0) return 1;
  return Math.ceil(total / PAGE_SIZE);
}

function showing(page: number, total: number): string {
  const pages = pageCount(total);
  const full = countText(total);
  if (total <= 0) return `Showing 0. Page ${page} of ${pages}`;
  const start = (page - 1) * PAGE_SIZE + 1;
  if (start > total) return `Showing 0 of ${full}. Page ${page} of ${pages}`;
  const end = Math.min(page * PAGE_SIZE, total);
  return `Showing ${countText(start)}–${countText(end)} of ${full}. Page ${page} of ${pages}`;
}

function sectionHash(key: keyof GapPages): string {
  if (key === "blank") return "blank-city";
  if (key === "complex") return "unpinned";
  return "tbd";
}

function pager(label: string, key: keyof GapPages, pages: GapPages, total: number): string {
  const pagesTotal = pageCount(total);
  const page = pages[key];
  const previous =
    page > 1
      ? `<a class="ghost" href="${escapeHtml(fieldGapsHref({ ...pages, [key]: page - 1 }, null, sectionHash(key)))}">Previous</a>`
      : `<span class="ghost" aria-disabled="true">Previous</span>`;
  const next =
    page < pagesTotal
      ? `<a class="ghost" href="${escapeHtml(fieldGapsHref({ ...pages, [key]: page + 1 }, null, sectionHash(key)))}">Next</a>`
      : `<span class="ghost" aria-disabled="true">Next</span>`;
  const last =
    page > pagesTotal
      ? `<a class="ghost" href="${escapeHtml(fieldGapsHref({ ...pages, [key]: pagesTotal }, null, sectionHash(key)))}">Last page</a>`
      : "";
  return `<nav class="pager" aria-label="${label}">${previous}<span>${showing(page, total)}</span>${next}${last}</nav>`;
}

function gapNotice(kind: string | null, updated: number | null): string {
  if (kind === "saved") {
    const count = updated && updated > 0 ? updated.toLocaleString("en-US") : "";
    const games = count ? `${count} MLS ${updated === 1 ? "game" : "games"}` : "the MLS games";
    return `<p class="note">Saved city and state on ${games} at that location.</p>`;
  }
  if (kind === "empty") return `<p class="note">City and state were blank, so nothing was saved.</p>`;
  if (kind === "missing") return `<p class="error">No blank-city MLS games matched that location.</p>`;
  if (kind === "state") return `<p class="error">Enter a two-letter state.</p>`;
  if (kind === "citylen") return `<p class="error">City is too long.</p>`;
  if (kind === "manual") return `<p class="note">Manual pin saved. A later lookup will not replace it. This is not a verification.</p>`;
  if (kind === "pin") return `<p class="note">Manual pin saved for that blank-city location. City and state were not changed. A later lookup will not replace it. This is not a verification.</p>`;
  if (kind === "pincoords") return `<p class="error">Enter a latitude between -90 and 90 and a longitude between -180 and 180, or paste latitude, longitude into one box.</p>`;
  if (kind === "coords") return `<p class="error">Paste latitude, longitude. For example 30.09074022710416, -81.56896571349351.</p>`;
  if (kind === "merged") {
    const count = updated && updated > 0 ? updated.toLocaleString("en-US") : "";
    const games = count ? `${count} MLS ${updated === 1 ? "game" : "games"}` : "the MLS games";
    return `<p class="note">Combined the checked rows into one complex on ${games}. A field number moved onto the pitch. City and state were not changed.</p>`;
  }
  if (kind === "same") return `<p class="note">Those games already use that complex name. City and state were not changed.</p>`;
  if (kind === "mergename") return `<p class="error">Enter a complex name.</p>`;
  if (kind === "mergemissing") return `<p class="error">Those checked rows are not on the lists.</p>`;
  if (kind === "mergeempty") return `<p class="error">Check at least one row.</p>`;
  if (kind === "error") return `<p class="error">That action did not finish.</p>`;
  return "";
}

export function fieldGapsPage(
  gaps: FieldGaps,
  failed: boolean,
  notice: string | null = null,
  pages: GapPages = { blank: 1, complex: 1, tbd: 1 },
  updated: number | null = null,
): string {
  const banner = `${failed ? `<p class="error">Could not load field gaps.</p>` : ""}${gapNotice(notice, updated)}`;
  const body = adminShell(
    "field-gaps",
    `<div class="bar">
<h1>Field gaps</h1>
<form method="post" action="/api/auth/logout"><button class="ghost" type="submit">Sign out</button></form>
</div>
<p class="lede">Each list is read from the database when this page opens. Place lists are sorted by games, most games first. One page is ${PAGE_SIZE} rows. The heading count is the full list.</p>
${banner}
${mergeForm(pages)}
<section id="blank-city" aria-labelledby="blank-city-heading">
<h2 id="blank-city-heading">MLS locations with a blank city (${countText(gaps.blank_city_locations.total)})</h2>
<p class="lede">One row per complex. A field number on the name is left off, so every kickoff at that complex is one location. Save writes this city and state onto every MLS game there. Longitude and latitude save a manual pin and leave the city and state on the games as they are. Paste latitude, longitude into the longitude box or the latitude box. Both boxes blank changes nothing. TBD games are in the last list.</p>
${locationTable(gaps.blank_city_locations.rows, gaps.blank_city_locations.total, pages)}
${pager("Blank city location pages", "blank", pages, gaps.blank_city_locations.total)}
</section>
<section id="unpinned" aria-labelledby="unpinned-heading">
<h2 id="unpinned-heading">MLS complexes with a city and no pin (${countText(gaps.unpinned_complexes.total)})</h2>
<p class="lede">City is filled in. No pin row is stored for that complex. Paste latitude, longitude to save a manual pin. A later lookup will not replace it.</p>
${complexTable(gaps.unpinned_complexes.rows, gaps.unpinned_complexes.total, pages)}
<p><button class="primary" type="submit" form="merge-fields">Combine into one complex</button></p>
${pager("Unpinned complex pages", "complex", pages, gaps.unpinned_complexes.total)}
</section>
<section id="tbd" aria-labelledby="tbd-heading">
<h2 id="tbd-heading">TBD games (${countText(gaps.tbd_games.total)})</h2>
<p class="lede">Every game whose venue is TBD.</p>
${gameTable(gaps.tbd_games.rows, gaps.tbd_games.total)}
${pager("TBD pages", "tbd", pages, gaps.tbd_games.total)}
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
