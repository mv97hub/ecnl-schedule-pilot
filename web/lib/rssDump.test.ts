import assert from "node:assert/strict";
import { test } from "node:test";

import {
  RSS_DUMP_INTERVAL_MS,
  RSS_DUMP_THRESHOLD_BYTES,
  formatRssDump,
  readSmapsRollup,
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

test("smaps rollup reads RssAnon and RssFile as bytes and leaves missing fields empty", () => {
  const parsed = smapsFields("Rss: 2048 kB\nRssAnon: 1024 kB\nRssFile: 512 kB\n");
  assert.deepEqual(parsed, { rssAnon: 1024 * 1024, rssFile: 512 * 1024 });
  assert.deepEqual(smapsFields(""), { rssAnon: null, rssFile: null });
  assert.deepEqual(smapsFields("RssAnon: nope kB\n"), { rssAnon: null, rssFile: null });
  assert.deepEqual(
    readSmapsRollup(() => {
      throw new Error("no proc");
    }),
    { rssAnon: null, rssFile: null },
  );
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
    resources: Record<string, number>;
    route: string | null;
  };
  assert.equal(parsed.event, "rss.dump");
  assert.equal(parsed.rssAnon, null);
  assert.equal(parsed.rssFile, null);
  assert.equal(parsed.arrayBuffers, 9);
  assert.equal(parsed.external, 27);
  assert.deepEqual(parsed.resources, { PipeWrap: 2, TCPServerWrap: 1, Timeout: 1 });
  assert.equal(parsed.route, "/backend/[...path]");

  const secret = formatRssDump({
    resident: { rssAnon: 1, rssFile: 2 },
    memory,
    resources: [],
    route: "/api/auth/google/callback?code=secret",
  });
  assert.equal(JSON.parse(secret).route, null);
  assert.equal(secret.includes("secret"), false);
});
