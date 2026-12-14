import { readFileSync } from "node:fs";

/** About 450 MiB. The 512 MiB instance was already at the cap when RSS was ~502 MiB. */
export const RSS_DUMP_THRESHOLD_BYTES = 450 * 1024 * 1024;

export const RSS_DUMP_INTERVAL_MS = 60_000;

/** Route templates kept on the dump line. The raw path, query, headers, and body are not. */
export const RECENT_ROUTES = 8;

const SMAPS_ROLLUP = "/proc/self/smaps_rollup";
const PROC_STATUS = "/proc/self/status";

/** Resident file pages sit in these buckets together with anonymous pages. */
const RESIDENT_BUCKETS = ["Shared_Clean", "Shared_Dirty", "Private_Clean", "Private_Dirty"] as const;

export type SmapsResident = {
  rssAnon: number | null;
  rssFile: number | null;
  /** Set when a proc file cannot be read. Field misses stay null without this. */
  error?: string;
};

export function shouldDumpRss(
  rss: number,
  now: number,
  lastDumpAt: number | null,
  threshold = RSS_DUMP_THRESHOLD_BYTES,
  intervalMs = RSS_DUMP_INTERVAL_MS,
): boolean {
  if (!Number.isFinite(rss) || rss < threshold) return false;
  if (lastDumpAt !== null && now - lastDumpAt < intervalMs) return false;
  return true;
}

/** A proc line is "Anonymous:    12345 kB" or "RssAnon:\t     188 kB". The unit is 1024 bytes. */
function procKilobytes(text: string, name: string): number | null {
  const match = new RegExp(`^${name}:\\s*(\\d+)\\s+kB\\s*$`, "m").exec(text);
  if (!match) return null;
  const kilobytes = Number(match[1]);
  if (!Number.isSafeInteger(kilobytes)) return null;
  return kilobytes * 1024;
}

/**
 * smaps_rollup has no RssFile. File-backed RSS is the resident buckets minus Anonymous.
 * FilePmdMapped and ShmemPmdMapped are huge-page subsets already inside those buckets.
 */
function fileBackedBytes(smaps: string): number | null {
  let sum = 0;
  let found = false;
  for (const name of RESIDENT_BUCKETS) {
    const value = procKilobytes(smaps, name);
    if (value === null) continue;
    found = true;
    sum += value;
  }
  const anonymous = procKilobytes(smaps, "Anonymous");
  if (!found || anonymous === null || sum < anonymous) return null;
  return sum - anonymous;
}

/**
 * Bytes. Status RssAnon and RssFile win when those lines exist.
 * The rollup fallback is Anonymous, and the file-backed resident sum.
 * VmRSS is already process.memoryUsage().rss, so it is not copied into the dump.
 */
export function residentFromProc(smaps: string, status: string): SmapsResident {
  const statusAnon = procKilobytes(status, "RssAnon");
  const statusFile = procKilobytes(status, "RssFile");
  const rollupAnon = procKilobytes(smaps, "RssAnon") ?? procKilobytes(smaps, "Anonymous");
  const rollupFile = procKilobytes(smaps, "RssFile") ?? fileBackedBytes(smaps);
  return {
    rssAnon: statusAnon ?? rollupAnon,
    rssFile: statusFile ?? rollupFile,
  };
}

/** Rollup text alone. Status lines named RssAnon and RssFile still count when they are present. */
export function smapsFields(text: string): SmapsResident {
  return residentFromProc(text, "");
}

function readProcText(label: string, read: () => string): { text: string; error: string | null } {
  try {
    return { text: read(), error: null };
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return { text: "", error: `${label}: ${message}` };
  }
}

/** Linux rollup plus status. A failed read sets error instead of hiding it behind null fields. */
export function readSmapsRollup(
  readSmaps: () => string = () => readFileSync(SMAPS_ROLLUP, "utf8"),
  readStatus: () => string = () => readFileSync(PROC_STATUS, "utf8"),
): SmapsResident {
  const smaps = readProcText("smaps_rollup", readSmaps);
  const status = readProcText("status", readStatus);
  const resident = residentFromProc(smaps.text, status.text);
  const error = [smaps.error, status.error].filter((item) => item !== null).join("; ");
  if (error) resident.error = error;
  return resident;
}

export function countResources(types: readonly string[]): Record<string, number> {
  const counts = new Map<string, number>();
  for (const type of types) counts.set(type, (counts.get(type) ?? 0) + 1);
  const sorted: Record<string, number> = {};
  for (const key of [...counts.keys()].sort()) sorted[key] = counts.get(key) ?? 0;
  return sorted;
}

function publicRoute(route: string | null): string | null {
  if (!route || route.includes("?") || route.includes("#") || route.includes(" ") || route.length > 160) return null;
  return route;
}

function publishedRecentRoutes(routes: readonly string[]): string[] {
  const safe: string[] = [];
  for (const route of routes) {
    const cleaned = publicRoute(route);
    if (cleaned) safe.push(cleaned);
  }
  return safe.slice(-RECENT_ROUTES);
}

export function formatRssDump(input: {
  resident: SmapsResident;
  memory: NodeJS.MemoryUsage;
  resources: readonly string[];
  route: string | null;
  recentRoutes?: readonly string[];
}): string {
  const line: Record<string, unknown> = {
    event: "rss.dump",
    rssAnon: input.resident.rssAnon,
    rssFile: input.resident.rssFile,
  };
  if (input.resident.error) line.error = input.resident.error;
  line.rss = input.memory.rss;
  line.heapTotal = input.memory.heapTotal;
  line.heapUsed = input.memory.heapUsed;
  line.external = input.memory.external;
  line.arrayBuffers = input.memory.arrayBuffers;
  line.resources = countResources(input.resources);
  line.route = publicRoute(input.route);
  line.recentRoutes = publishedRecentRoutes(input.recentRoutes ?? []);
  return JSON.stringify(line);
}

let lastDumpAt: number | null = null;
const recentRoutes: string[] = [];

/** One arrival. The route template only; a query, a hash, or a header-shaped value is dropped. */
export function rememberRoute(route: string | null): void {
  const cleaned = publicRoute(route);
  if (!cleaned) return;
  recentRoutes.push(cleaned);
  while (recentRoutes.length > RECENT_ROUTES) recentRoutes.shift();
}

export function recentRoutesSnapshot(): readonly string[] {
  return recentRoutes.slice();
}

export function resetRecentRoutes(): void {
  recentRoutes.length = 0;
}

function activeResources(): readonly string[] {
  try {
    return process.getActiveResourcesInfo();
  } catch {
    return [];
  }
}

/** One stdout line, at most once a minute, once RSS is at the threshold. No extra buffer is allocated to measure. The line names the in-flight route and the last few route templates. */
export function dumpRss(route: string | null, now = Date.now()): void {
  const memory = process.memoryUsage();
  if (!shouldDumpRss(memory.rss, now, lastDumpAt)) return;
  lastDumpAt = now;
  console.log(
    formatRssDump({
      resident: readSmapsRollup(),
      memory,
      resources: activeResources(),
      route,
      recentRoutes: recentRoutesSnapshot(),
    }),
  );
}
