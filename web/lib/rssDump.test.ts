import assert from "node:assert/strict";
import { test } from "node:test";

import {
  RSS_DUMP_INTERVAL_MS,
  RSS_DUMP_THRESHOLD_BYTES,
  formatRssDump,
  readSmapsRollup,
  recentRoutesSnapshot,
  rememberRoute,
  resetRecentRoutes,
  residentFromProc,
  shouldDumpRss,
  smapsFields,
} from "./rssDump.ts";

const memory = {
  rss: RSS_DUMP_THRESHOLD_BYTES,
  heapTotal: 70,
  heapUsed: 40,
  external: 27,
  arrayBuffers: 9,
};

test("rss dump stays quiet under the threshold and repeats at most once a minute", () => {
  assert.equal(shouldDumpRss(RSS_DUMP_THRESHOLD_BYTES - 1, 1_000, null), false);
  assert.equal(shouldDumpRss(RSS_DUMP_THRESHOLD_BYTES, 1_000, null), true);
  assert.equal(shouldDumpRss(RSS_DUMP_THRESHOLD_BYTES + 5_000_000, 1_000 + RSS_DUMP_INTERVAL_MS - 1, 1_000), false);
  assert.equal(shouldDumpRss(RSS_DUMP_THRESHOLD_BYTES, 1_000 + RSS_DUMP_INTERVAL_MS, 1_000), true);
  assert.equal(shouldDumpRss(Number.NaN, 1_000, null), false);
  assert.equal(shouldDumpRss(RSS_DUMP_THRESHOLD_BYTES, 500, 1_000), false);
});

const SMAPS_ROLLUP_SAMPLE = [
  "561eef258000-7ffe8f4ac000 ---p 00000000 00:00 0                          [rollup]",
  "Rss:                2020 kB",
  "Pss_Anon:            108 kB",
  "Pss_File:            122 kB",
  "Shared_Clean:       1876 kB",
  "Shared_Dirty:          0 kB",
  "Private_Clean:        36 kB",
  "Private_Dirty:       108 kB",
  "Anonymous:           108 kB",
  "ShmemPmdMapped:        0 kB",
  "FilePmdMapped:         0 kB",
  "",
].join("\n");

const STATUS_SAMPLE = ["VmRSS:\t    2460 kB", "RssAnon:\t     188 kB", "RssFile:\t    2272 kB", "RssShmem:\t       0 kB", ""].join(
  "\n",
);

test("smaps rollup reads RssAnon and RssFile as bytes and leaves missing fields empty", () => {
  const parsed = smapsFields("Rss: 2048 kB\nRssAnon: 1024 kB\nRssFile: 512 kB\n");
  assert.deepEqual(parsed, { rssAnon: 1024 * 1024, rssFile: 512 * 1024 });
  assert.deepEqual(smapsFields(""), { rssAnon: null, rssFile: null });
  assert.deepEqual(smapsFields("RssAnon: nope kB\n"), { rssAnon: null, rssFile: null });
  assert.deepEqual(smapsFields("Anonymous:    12345 kB\n"), { rssAnon: 12345 * 1024, rssFile: null });
});

test("status RssAnon and RssFile win, and the rollup sums file-backed fields", () => {
  assert.deepEqual(residentFromProc(SMAPS_ROLLUP_SAMPLE, STATUS_SAMPLE), {
    rssAnon: 188 * 1024,
    rssFile: 2272 * 1024,
  });
  assert.deepEqual(residentFromProc(SMAPS_ROLLUP_SAMPLE, "VmRSS:\t    2020 kB\n"), {
    rssAnon: 108 * 1024,
    rssFile: (1876 + 0 + 36 + 108 - 108) * 1024,
  });

  const failed = readSmapsRollup(
    () => {
      throw new Error("ENOENT: smaps_rollup");
    },
    () => {
      throw new Error("EACCES: status");
    },
  );
  assert.equal(failed.rssAnon, null);
  assert.equal(failed.rssFile, null);
  assert.equal(failed.error, "smaps_rollup: ENOENT: smaps_rollup; status: EACCES: status");
  const line = formatRssDump({
    resident: failed,
    memory,
    resources: [],
    route: "/locations/[venueKey]",
  });
  assert.equal(line.includes("\n"), false);
  assert.equal(JSON.parse(line).error, failed.error);
  assert.equal(JSON.parse(line).route, "/locations/[venueKey]");
});

test("rss dump is one json line with memory, resource counts, and no query", () => {
  const line = formatRssDump({
    resident: { rssAnon: null, rssFile: null },
    memory,
    resources: ["TCPServerWrap", "PipeWrap", "PipeWrap", "Timeout"],
    route: "/backend/[...path]",
  });
  assert.equal(line.includes("\n"), false);
  const parsed = JSON.parse(line) as {
    event: string;
    rssAnon: number | null;
    rssFile: number | null;
    arrayBuffers: number;
    external: number;
    heapUsed: number;
    resources: Record<string, number>;
    route: string | null;
    recentRoutes: string[];
  };
  assert.equal(parsed.event, "rss.dump");
  assert.equal(parsed.rssAnon, null);
  assert.equal(parsed.rssFile, null);
  assert.equal(parsed.arrayBuffers, 9);
  assert.equal(parsed.external, 27);
  assert.equal(parsed.heapUsed, 40);
  assert.deepEqual(parsed.resources, { PipeWrap: 2, TCPServerWrap: 1, Timeout: 1 });
  assert.equal(parsed.route, "/backend/[...path]");
  assert.deepEqual(parsed.recentRoutes, []);

  const secret = formatRssDump({
    resident: { rssAnon: 1, rssFile: 2 },
    memory,
    resources: [],
    route: "/api/auth/google/callback?code=secret",
    recentRoutes: ["/api/auth/google/callback?code=secret"],
  });
  assert.equal(JSON.parse(secret).route, null);
  assert.deepEqual(JSON.parse(secret).recentRoutes, []);
  assert.equal(secret.includes("secret"), false);
  assert.equal(secret.includes("code="), false);
});

test("recent routes are the last eight templates and never a query or a header", () => {
  resetRecentRoutes();
  const routes = [
    "/",
    "/standings",
    "/clubs",
    "/clubs/[id]",
    "/locations",
    "/locations/[venueKey]",
    "/locations/[venueKey]/tip",
    "/backend/[...path]",
    "/logos/[club_id]",
    "/api/og/h2h",
  ];
  try {
    for (const route of routes) rememberRoute(route);
    rememberRoute("/api/auth/google/callback?code=secret&state=secret");
    rememberRoute("/api/og/h2h#fragment");
    rememberRoute("Authorization: Bearer secret");
    const snapshot = recentRoutesSnapshot();
    assert.deepEqual(snapshot, routes.slice(-8));

    const line = formatRssDump({
      resident: { rssAnon: 1, rssFile: 2 },
      memory,
      resources: [],
      route: "/logos/[club_id]",
      recentRoutes: [...snapshot, "/api/auth/google/callback?code=secret", "Cookie: session=secret"],
    });
    assert.equal(line.includes("\n"), false);
    assert.equal(line.includes("secret"), false);
    assert.equal(line.includes("Authorization"), false);
    assert.equal(line.includes("Cookie"), false);
    assert.equal(line.includes("?"), false);
    const parsed = JSON.parse(line) as { route: string; recentRoutes: string[]; rss: number; heapUsed: number };
    assert.equal(parsed.route, "/logos/[club_id]");
    assert.deepEqual(parsed.recentRoutes, routes.slice(-8));
    assert.equal(parsed.rss, memory.rss);
    assert.equal(parsed.heapUsed, 40);
    assert.equal(parsed.recentRoutes.at(-1), "/api/og/h2h");
  } finally {
    resetRecentRoutes();
  }
});
