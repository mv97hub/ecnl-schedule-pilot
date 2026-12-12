import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  clubChoices,
  filterClubs,
  filterTeamCatalog,
  loadClubCatalog,
  loadTeamCatalog,
  mergeTeamLists,
  resetCatalogCache,
  type ClubCatalog,
} from "./catalog.ts";
import type { ClubListItem, Team } from "./types.ts";

function team(id: number, patch: Partial<Team> & { note?: string } = {}): Team & { note?: string } {
  return {
    id,
    name: patch.name ?? `Team ${id}`,
    age_group: patch.age_group ?? "U13",
    conference: patch.conference ?? "Florida",
    city: patch.city ?? "Jacksonville",
    state: patch.state ?? "FL",
    tier: patch.tier ?? "ECNL",
    gender: patch.gender ?? "boys",
    league: patch.league ?? "ecnl",
    logo_url: patch.logo_url ?? null,
    club_id: patch.club_id,
    club_key: patch.club_key,
    note: patch.note,
  };
}

function club(id: number | string, name: string, teamCount = 1, note?: string): ClubListItem & { note?: string } {
  return { id, name, team_count: teamCount, logo_url: null, note };
}

test("one in-flight team download is shared and then kept", async () => {
  resetCatalogCache();
  let calls = 0;
  let release: (rows: Team[]) => void = () => undefined;
  const gate = new Promise<Team[]>((resolve) => {
    release = resolve;
  });
  const download = () => {
    calls += 1;
    return gate;
  };
  const first = loadTeamCatalog(download);
  const second = loadTeamCatalog(download);
  assert.equal(first, second);
  assert.equal(calls, 1);
  const rows = [team(4, { note: "keep" })];
  release(rows);
  assert.equal(await first, rows);
  assert.equal(
    await loadTeamCatalog(async () => {
      calls += 1;
      return [];
    }),
    rows,
  );
  assert.equal(calls, 1);
  assert.equal((await first)[0]?.note, "keep");
});

test("a failed catalog download does not start another while it is in flight", async () => {
  resetCatalogCache();
  let calls = 0;
  let rejectDownload: (error: Error) => void = () => undefined;
  const gate = new Promise<Team[]>((_, reject) => {
    rejectDownload = reject;
  });
  const download = () => {
    calls += 1;
    return gate;
  };
  const first = loadTeamCatalog(download);
  const second = loadTeamCatalog(download);
  assert.equal(first, second);
  assert.equal(calls, 1);
  rejectDownload(new Error("down"));
  const settled = await Promise.allSettled([first, second]);
  assert.equal(settled[0]?.status, "rejected");
  assert.equal(settled[1]?.status, "rejected");
  assert.equal(calls, 1);
  const rows = [team(8)];
  assert.deepEqual(
    await loadTeamCatalog(() => {
      calls += 1;
      return Promise.resolve(rows);
    }),
    rows,
  );
  assert.equal(calls, 2);
});

test("a loaded club catalog stays after the first download", async () => {
  resetCatalogCache();
  let calls = 0;
  const catalog: ClubCatalog = { ecnl: [club(1, "Sporting")], mls: [club(2, "Inter")] };
  const first = await loadClubCatalog(async () => {
    calls += 1;
    return catalog;
  });
  const second = await loadClubCatalog(async () => {
    calls += 1;
    return { ecnl: [], mls: [] };
  });
  assert.equal(calls, 1);
  assert.equal(first, second);
  assert.equal(second, catalog);
});

test("merged team lists keep every field and the first id", () => {
  const kept = team(1, { name: "First", note: "stay", logo_url: "https://example.test/a.png", club_key: "1-first" });
  const dropped = team(1, { name: "Second", note: "drop" });
  const other = team(2, { name: "Other", gender: "girls", league: "mls-next", tier: "MLS-NEXT" });
  const merged = mergeTeamLists([[kept], [dropped, other]]);
  assert.equal(merged.length, 2);
  assert.equal(merged[0], kept);
  assert.equal(merged[0]?.note, "stay");
  assert.equal(merged[1], other);
});

test("team search filters the local list and keeps row objects", () => {
  const boys = team(1, { name: "Sporting SA JAX", age_group: "U13", tier: "ECNL", league: "ecnl", note: "row" });
  const rl = team(2, { name: "Sporting RL", age_group: "U14", tier: "ECNL-RL", league: "ecnl" });
  const girls = team(3, { name: "Sporting Girls", age_group: "U13", gender: "girls", tier: "ECNL", league: "ecnl" });
  const mls = team(4, { name: "Sporting MLS", age_group: "U13", tier: "MLS-NEXT", league: "mls-next" });
  const rows = [boys, rl, girls, mls];
  assert.deepEqual(
    filterTeamCatalog(rows, { q: "sporting", gender: "boys", ageGroup: "U13" }).map((item) => item.id),
    [1],
  );
  assert.equal(filterTeamCatalog(rows, { q: "SPORTING", gender: "boys", ageGroup: "U13" })[0], boys);
  assert.equal(filterTeamCatalog(rows, { q: "sporting", gender: "boys", ageGroup: "U13" })[0]?.note, "row");
  assert.deepEqual(filterTeamCatalog(rows, { gender: "girls" }).map((item) => item.id), [3]);
  assert.deepEqual(filterTeamCatalog(rows, { league: "mls-next" }).map((item) => item.id), [4]);
  assert.deepEqual(filterTeamCatalog(rows, { tier: "ECNL-RL" }).map((item) => item.id), [2]);
  assert.deepEqual(filterTeamCatalog(rows).map((item) => item.id), [1, 2]);
  assert.deepEqual(filterTeamCatalog(rows, { ids: [4, 1, 4, 9] }).map((item) => item.id), [4, 1]);
  assert.equal(rows.length, 4);
});

test("club search filters the local lists", () => {
  const sporting = club(2, "Sporting SA JAX", 9, "keep");
  const alpha = club("a", "Alpha United", 1);
  const beta = club("b", "Beta FC", 3);
  const ordered = filterClubs([beta, sporting, alpha]);
  assert.deepEqual(
    ordered.map((item) => item.id),
    ["b", 2, "a"],
  );
  const found = filterClubs([beta, sporting, alpha], "sporting jax");
  assert.equal(found.length, 1);
  assert.equal(found[0], sporting);
  assert.equal(found[0]?.note, "keep");
  assert.equal(filterClubs([sporting], "jax sporting").length, 0);
  assert.deepEqual(
    filterClubs([beta, alpha], "a").map((item) => item.id),
    ["a", "b"],
  );
  const choices = clubChoices({ ecnl: [sporting], mls: [club(5, "Sporting MLS")] }, "sporting");
  assert.equal(choices.length, 2);
  assert.equal(choices.find((item) => item.league === "ECNL")?.note, "keep");
  assert.equal(choices.find((item) => item.league === "MLS NEXT")?.id, 5);
  assert.equal(clubChoices({ ecnl: [sporting, alpha], mls: [club(5, "Other")] })[1]?.id, "a");
  assert.equal(clubChoices({ ecnl: [sporting], mls: [club(5, "Other")] }).every((item) => item.league === "ECNL"), true);
  assert.deepEqual(clubChoices(null, "sporting"), []);
});

test("the phone starts the catalog without holding the home screen on it", () => {
  const layout = readFileSync(new URL("../app/_layout.tsx", import.meta.url), "utf8");
  const finish = layout.slice(layout.indexOf("const finish"), layout.indexOf("if (useFavorites.persist.hasHydrated())"));
  assert.match(layout, /warmCatalogs\(\)/);
  assert.doesNotMatch(finish, /warmCatalogs|ensureTeamCatalog|ensureClubCatalog/);
  assert.match(layout, /shouldPersistQuery/);
  const client = readFileSync(new URL("./queryClient.ts", import.meta.url), "utf8");
  assert.match(client, /TEAM_CATALOG_KEY/);
  assert.match(client, /CLUB_CATALOG_KEY/);
  const index = readFileSync(new URL("../app/(tabs)/index.tsx", import.meta.url), "utf8");
  assert.match(index, /invalidateQueries\(\{ queryKey: \["weekend"\] \}\)/);
  assert.match(index, /invalidateQueries\(\{ queryKey: \["dashboard"\] \}\)/);
  assert.doesNotMatch(index, /team-catalog|club-catalog/);
  const api = readFileSync(new URL("./api.ts", import.meta.url), "utf8");
  const fetchTeams = api.slice(api.indexOf("export function fetchTeams"), api.indexOf("export function fetchSchedule"));
  assert.match(fetchTeams, /options\?\.ids\?\.length/);
  assert.match(fetchTeams, /request<Team\[\]>\(`\/teams/);
  assert.match(fetchTeams, /ensureTeamCatalog\(\)/);
  const editor = readFileSync(new URL("../components/FavoritesEditor.tsx", import.meta.url), "utf8");
  assert.match(editor, /useClubCatalog\(/);
  assert.match(editor, /useTeamCatalog\(/);
  assert.match(editor, /clubChoices\(/);
  assert.match(editor, /filterTeamCatalog\(/);
  assert.doesNotMatch(editor, /fetchClubChoices|fetchTeams|useDebounced|\["clubs",|\["teams", "ids"/);
  const schedules = readFileSync(new URL("../app/(tabs)/schedules.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(schedules, /\["browse"/);
  assert.match(schedules, /useTeamCatalog\(visible\)/);
  const matchup = readFileSync(new URL("../app/(tabs)/matchup.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(matchup, /\["matchup-roster"/);
  assert.match(matchup, /useTeamCatalog\(visible\)/);
  const tables = readFileSync(new URL("../app/(tabs)/tables.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(tables, /\["teams", "mls-roster"/);
  assert.match(tables, /useTeamCatalog\(visible && league === "MLS NEXT"\)/);
  const clubScreen = readFileSync(new URL("../app/(tabs)/club.tsx", import.meta.url), "utf8");
  const places = readFileSync(new URL("../app/(tabs)/places.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(clubScreen, /fetchClubChoices/);
  assert.doesNotMatch(places, /fetchClubChoices/);
  assert.match(clubScreen, /useClubCatalog\(/);
  assert.match(places, /useClubCatalog\(/);
});
