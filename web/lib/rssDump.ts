import { readFileSync } from "node:fs";

/** About 450 MiB. The 512 MiB instance was already at the cap when RSS was ~502 MiB. */
export const RSS_DUMP_THRESHOLD_BYTES = 450 * 1024 * 1024;

export const RSS_DUMP_INTERVAL_MS = 60_000;

const SMAPS_ROLLUP = "/proc/self/smaps_rollup";

export type SmapsResident = {
  rssAnon: number | null;
  rssFile: number | null;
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

function smapsKilobytes(text: string, name: string): number | null {
  const match = new RegExp(`^${name}:\\s+(\\d+)\\s+kB\\s*$`, "m").exec(text);
  if (!match) return null;
  const kilobytes = Number(match[1]);
  if (!Number.isSafeInteger(kilobytes)) return null;
  return kilobytes * 1024;
}

/** RssAnon and RssFile in bytes. Missing fields stay null. The rollup file is a few lines. */
export function smapsFields(text: string): SmapsResident {
  return {
    rssAnon: smapsKilobytes(text, "RssAnon"),
    rssFile: smapsKilobytes(text, "RssFile"),
  };
}

/** Linux rollup. Off Linux, or if the file cannot be read, both fields are null. */
export function readSmapsRollup(read: () => string = () => readFileSync(SMAPS_ROLLUP, "utf8")): SmapsResident {
  try {
    return smapsFields(read());
  } catch {
    return { rssAnon: null, rssFile: null };
  }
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

export function formatRssDump(input: {
  resident: SmapsResident;
  memory: NodeJS.MemoryUsage;
  resources: readonly string[];
  route: string | null;
}): string {
  return JSON.stringify({
    event: "rss.dump",
    rssAnon: input.resident.rssAnon,
    rssFile: input.resident.rssFile,
    rss: input.memory.rss,
    heapTotal: input.memory.heapTotal,
    heapUsed: input.memory.heapUsed,
    external: input.memory.external,
    arrayBuffers: input.memory.arrayBuffers,
    resources: countResources(input.resources),
    route: publicRoute(input.route),
  });
}

let lastDumpAt: number | null = null;

function activeResources(): readonly string[] {
  try {
    return process.getActiveResourcesInfo();
  } catch {
    return [];
  }
}

/** One stdout line, at most once a minute, once RSS is at the threshold. No extra buffer is allocated to measure. */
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
    }),
  );
}
