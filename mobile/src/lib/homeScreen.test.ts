import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  assembleDeviceWeekend,
  devicePinPlaces,
  easternDay,
  homeEnabledIds,
  homeFavoriteChips,
  homeShowsAddFavorites,
  homeWindowEnd,
  rememberedHomeTeams,
  sliderRangeEnd,
  visibleHomeClub,
} from "./homeScreen.ts";
import type { WeekendTeam } from "./types.ts";

const boys: WeekendTeam = { id: 1, name: "Surf", age_group: "U15", gender: "boys", tier: "ECNL" };

test("signed-out home with favorites renders the same home screen", () => {
  const index = readFileSync(new URL("../app/(tabs)/index.tsx", import.meta.url), "utf8");
  const home = readFileSync(new URL("../components/SignedInHome.tsx", import.meta.url), "utf8");
  const androidMap = readFileSync(new URL("../components/FieldMap.android.tsx", import.meta.url), "utf8");
  assert.match(index, /return <SignedInHome token=\{token\} \/>/);
  assert.doesNotMatch(index, /UnsignedHome|homeKind\(|Platform\.OS/);
  assert.equal(home.split("<NavyHeader").length - 1, 1);
  assert.equal(home.split(">My Teams<").length - 1, 0);
  assert.equal(home.split(">Next 10 days<").length - 1, 0);
  assert.equal(home.split(">Recent games<").length - 1, 1);
  assert.equal(home.split(">Upcoming locations<").length - 1, 1);
  assert.equal(home.split("<FieldMap").length - 1, 1);
  assert.equal(home.split("<WindowSlider").length - 1, 1);
  assert.match(home, /token \? fetchWeekend\(token\) : loadDeviceWeekend\(clubId, teamIds\)/);
  assert.doesNotMatch(home, /fetchDashboard|TeamMatchCard|next_10_days/);
  assert.match(home, /Add favorite teams/);
  assert.match(home, /homeShowsAddFavorites\(teamIds\)/);
  assert.doesNotMatch(home, /Sign in|\/sign-in/);
  assert.match(androidMap, /osmMapHtml/);
  assert.doesNotMatch(`${index}\n${home}\n${androidMap}`, /react-native-maps|PROVIDER_GOOGLE|googleapis/);
});

test("a stored field pin is drawn and a schedule coordinate cannot be", () => {
  const map = assembleDeviceWeekend({
    today: "2026-11-28",
    clubName: "Surf",
    clubLogo: null,
    record: { wins: 4, draws: 1, losses: 2 },
    clubGames: false,
    teams: [boys],
    games: [
      {
        id: 7,
        starts_at: "2026-11-28T18:00:00Z",
        timezone: "America/New_York",
        status: "SCHEDULED",
        side: "away",
        venue_name: "Bartram",
        city: "Jacksonville",
        state: "FL",
        field_name: "Field 1",
        squad: boys,
        opponent_id: 9,
        opponent_name: "U15",
        opponent_logo_url: null,
        opponent_club_name: "Parkland",
      },
      {
        id: 8,
        starts_at: "2026-11-29T18:00:00Z",
        timezone: "America/New_York",
        status: "POSTPONED",
        side: "home",
        venue_name: "Bartram",
        city: "Jacksonville",
        state: "FL",
        field_name: null,
        squad: boys,
        opponent_id: 10,
        opponent_name: "U16",
        opponent_logo_url: null,
        opponent_club_name: "Other",
      },
      {
        id: 9,
        starts_at: "2026-11-30T18:00:00Z",
        timezone: "America/New_York",
        status: "SCHEDULED",
        side: "away",
        venue_name: "TBD",
        city: "Jacksonville",
        state: "FL",
        field_name: null,
        squad: boys,
        opponent_id: 11,
        opponent_name: "U15",
        opponent_logo_url: null,
        opponent_club_name: "Away",
      },
      {
        id: 10,
        starts_at: "2026-12-01T18:00:00Z",
        timezone: "America/New_York",
        status: "SCHEDULED",
        side: "away",
        venue_name: "Other Complex",
        city: "Savannah",
        state: "GA",
        field_name: null,
        squad: boys,
        opponent_id: 12,
        opponent_name: "U15",
        opponent_logo_url: null,
        opponent_club_name: "Guess",
      },
    ],
    fields: [
      {
        venue_key: "bartram",
        venue_name: "Bartram",
        city: "Jacksonville",
        state: "FL",
        status: "found",
        latitude: 30.2,
        longitude: -81.6,
      },
      {
        venue_key: "guess",
        venue_name: "Other Complex",
        city: "Savannah",
        state: "GA",
        status: "miss",
        latitude: 32.1,
        longitude: -81.1,
      },
    ],
  });
  const scheduled = map.games.find((game) => game.id === 7);
  const postponed = map.games.find((game) => game.id === 8);
  const tbd = map.games.find((game) => game.id === 9);
  assert.deepEqual(scheduled?.pin, { latitude: 30.2, longitude: -81.6 });
  assert.equal(scheduled?.pin_missing, false);
  assert.equal(scheduled?.venue_key, "bartram");
  assert.equal(postponed?.pin, null);
  assert.equal(postponed?.pin_missing, false);
  assert.equal(tbd?.pin, null);
  assert.equal(tbd?.pin_missing, true);
  assert.equal(map.home, null);
  assert.equal(map.window_start, "2026-11-28");
  assert.equal(map.window_end, "2027-02-28");
  assert.equal(map.games.some((game) => game.pin?.latitude === 32.1), false);
});

test("a signed-out national game keeps its competition kind", () => {
  const map = assembleDeviceWeekend({
    today: "2026-12-11",
    clubName: "Surf",
    clubLogo: null,
    record: null,
    clubGames: false,
    teams: [boys],
    games: [
      {
        id: 4,
        starts_at: "2026-12-12T18:00:00Z",
        timezone: "America/New_York",
        status: "SCHEDULED",
        side: "away",
        venue_name: "Reach 11",
        city: "Phoenix",
        state: "AZ",
        field_name: "Field 4",
        squad: boys,
        opponent_id: 9,
        opponent_name: "Houstonians",
        opponent_logo_url: null,
        opponent_club_name: "Houstonians",
        event: "ECNL Phoenix · West Coast Super Cup",
        competition_kind: "tournament",
      },
    ],
    fields: [],
  });
  const game = map.games.find((item) => item.id === 4);
  assert.equal(game?.competition_kind, "tournament");
  assert.equal(game?.event, "ECNL Phoenix · West Coast Super Cup");
  const device = readFileSync(new URL("./deviceWeekend.ts", import.meta.url), "utf8");
  assert.match(device, /competition_kind: game\.competition_kind/);
  assert.match(device, /event: game\.event/);
});

test("a stored away pin is plotted with the home pin", () => {
  const map = assembleDeviceWeekend({
    today: "2026-11-28",
    clubName: "Surf",
    clubLogo: null,
    record: null,
    clubGames: false,
    teams: [boys],
    games: [
      {
        id: 1,
        starts_at: "2026-11-28T18:00:00Z",
        timezone: "America/New_York",
        status: "SCHEDULED",
        side: "home",
        venue_name: "Bartram",
        city: "Jacksonville",
        state: "FL",
        field_name: "Field 1",
        squad: boys,
        opponent_id: 9,
        opponent_name: "U15",
        opponent_logo_url: null,
        opponent_club_name: "Parkland",
      },
      {
        id: 2,
        starts_at: "2026-11-29T18:00:00Z",
        timezone: "America/New_York",
        status: "SCHEDULED",
        side: "away",
        venue_name: "Rival Stadium - Field 2",
        city: "Rivalton",
        state: "GA",
        field_name: "Field 2",
        squad: boys,
        opponent_id: 12,
        opponent_name: "U15",
        opponent_logo_url: null,
        opponent_club_name: "Rival",
      },
    ],
    fields: [
      {
        venue_key: "bartram|jacksonville|fl",
        venue_name: "Bartram",
        city: "Jacksonville",
        state: "FL",
        status: "found",
        latitude: 30.2,
        longitude: -81.6,
      },
      {
        venue_key: "rival stadium|rivalton|ga",
        venue_name: "Rival Stadium - Field 2",
        city: "Rivalton",
        state: "GA",
        status: "found",
        latitude: 32.1,
        longitude: -81.1,
      },
    ],
  });
  const home = map.games.find((game) => game.id === 1);
  const away = map.games.find((game) => game.id === 2);
  assert.deepEqual(home?.pin, { latitude: 30.2, longitude: -81.6 });
  assert.equal(home?.pin_missing, false);
  assert.deepEqual(away?.pin, { latitude: 32.1, longitude: -81.1 });
  assert.equal(away?.pin_missing, false);
  assert.equal(away?.side, "away");
});

test("the signed-out pin lookup asks for every place, including away", () => {
  assert.deepEqual(
    devicePinPlaces([
      { venue_name: "Bartram", city: "Jacksonville", state: "FL" },
      { venue_name: "Bartram", city: "Jacksonville", state: "fl" },
      { venue_name: "TBD", city: "Jacksonville", state: "FL" },
      { venue_name: "Rival Stadium", city: "Rivalton", state: "GA" },
    ]),
    [
      { venue_name: "Bartram", city: "Jacksonville", state: "FL" },
      { venue_name: "Rival Stadium", city: "Rivalton", state: "GA" },
    ],
  );
  const device = readFileSync(new URL("./deviceWeekend.ts", import.meta.url), "utf8");
  assert.match(device, /fetchClubMap/);
  assert.match(device, /fetchStoredFieldPins\(devicePinPlaces\(games\)\)/);
  assert.match(device, /fields: \[\.\.\.fields, \.\.\.storedPins\]/);
  const home = readFileSync(new URL("../components/SignedInHome.tsx", import.meta.url), "utf8");
  assert.match(home, /buildPins\(stops\)/);
  assert.match(home, /pinNumbers\(stops, pins\)/);
});

test("games before today are left out and the slider range reaches the last game", () => {
  const map = assembleDeviceWeekend({
    today: "2026-11-28",
    clubName: null,
    clubLogo: null,
    record: null,
    clubGames: false,
    teams: [boys],
    games: [
      {
        id: 1,
        starts_at: "2026-11-20T18:00:00Z",
        timezone: "America/New_York",
        status: "COMPLETED",
        side: "home",
        venue_name: "Old",
        city: "Jacksonville",
        state: "FL",
        field_name: null,
        squad: boys,
        opponent_id: 2,
        opponent_name: "Old",
        opponent_logo_url: null,
        opponent_club_name: null,
      },
      {
        id: 3,
        starts_at: "2027-04-02T16:00:00Z",
        timezone: "America/New_York",
        status: "SCHEDULED",
        side: "away",
        venue_name: "Spring",
        city: "Orlando",
        state: "FL",
        field_name: null,
        squad: boys,
        opponent_id: 4,
        opponent_name: "Spring",
        opponent_logo_url: null,
        opponent_club_name: null,
      },
    ],
    fields: [],
  });
  assert.deepEqual(map.games.map((game) => game.id), [3]);
  assert.equal(map.range_end, "2027-04-02");
  assert.equal(map.games[0]?.pin_missing, true);
});

test("the home slider defaults to three months and still reaches a later game", () => {
  assert.equal(homeWindowEnd("2026-11-28"), "2027-02-28");
  assert.equal(homeWindowEnd("2026-01-31"), "2026-04-30");
  assert.equal(homeWindowEnd("2024-11-30"), "2025-02-28");
  assert.equal(sliderRangeEnd("2026-11-28", "2026-12-15"), "2027-02-28");
  assert.equal(sliderRangeEnd("2026-11-28", "2027-04-02"), "2027-04-02");
  const home = readFileSync(new URL("../components/SignedInHome.tsx", import.meta.url), "utf8");
  const summary = readFileSync(new URL("../components/FieldFamilySummary.tsx", import.meta.url), "utf8");
  assert.match(home, /three months/);
  assert.doesNotMatch(home, /six weeks/);
  assert.doesNotMatch(home, /FieldFamilySummary/);
  assert.match(home, /<GameLinks/);
  assert.match(summary, /<TipCounts/);
  assert.doesNotMatch(summary, /No Family Tips Yet/);
});

test("empty favorites clear the home chips and the add button is available", () => {
  const jacksonville = { id: 11, name: "Jacksonville FC" };
  const sporting = { id: 17, name: "Sporting SA JAX" };
  assert.deepEqual(homeFavoriteChips([jacksonville, sporting], []), []);
  assert.deepEqual(homeEnabledIds([], [11, 17]), []);
  assert.deepEqual(
    homeFavoriteChips([jacksonville, sporting], [17, 11]).map((team) => team.id),
    [17, 11],
  );
  assert.deepEqual(homeFavoriteChips([jacksonville, sporting], [], true).map((team) => team.id), [11, 17]);
  const home = readFileSync(new URL("../components/SignedInHome.tsx", import.meta.url), "utf8");
  const index = readFileSync(new URL("../app/(tabs)/index.tsx", import.meta.url), "utf8");
  const editor = readFileSync(new URL("../components/FavoritesEditor.tsx", import.meta.url), "utf8");
  assert.match(home, /homeFavoriteChips/);
  assert.match(home, /Add favorite teams/);
  assert.match(home, /router\.push\("\/profile-favorites"/);
  assert.match(index, /<SignedInHome token=\{token\} \/>/);
  assert.doesNotMatch(index, /UnsignedHome/);
  assert.match(editor, /favoriteSlotLabel\(team\)/);
  assert.match(editor, /1\. Choose your club\./);
  assert.doesNotMatch(editor, /Select your favorite club and teams to populate your home page\./);
  assert.doesNotMatch(editor, /Slot 1 is the default team on Schedules, Tables, and Matchup\./);
  assert.doesNotMatch(editor, /Stored on this phone\. No account needed\./);
  assert.match(editor, /Move up/);
  assert.match(editor, /Move down/);
  assert.match(editor, /label="Remove"/);
  assert.match(editor, /index === 0 \? "Default" : `Slot \$\{index \+ 1\}`/);
});

test("home follows every favorite change and drops a cached club", () => {
  const jacksonville = { id: 11, name: "Jacksonville FC" };
  const sporting = { id: 17, name: "Sporting SA JAX" };
  const added = { id: 19, name: "Florida Premier" };
  const remembered = rememberedHomeTeams([jacksonville, sporting], []);
  assert.deepEqual(
    homeFavoriteChips(remembered, [17]).map((team) => team.id),
    [17],
  );
  assert.deepEqual(homeFavoriteChips(remembered, []), []);
  assert.equal(homeShowsAddFavorites([]), true);
  assert.equal(homeShowsAddFavorites([17]), false);
  assert.equal(homeFavoriteChips(remembered, [17, 11])[0]?.id, 17);
  const withNew = rememberedHomeTeams(remembered, [added]);
  assert.deepEqual(
    homeFavoriteChips(withNew, [17, 19]).map((team) => team.id),
    [17, 19],
  );
  assert.equal(visibleHomeClub("sporting", "sporting", "Sporting SA JAX"), "Sporting SA JAX");
  assert.equal(visibleHomeClub("jacksonville", "sporting", "Sporting SA JAX"), null);
  assert.equal(visibleHomeClub(null, "sporting", "Sporting SA JAX"), null);
  assert.equal(visibleHomeClub("sporting", null, "Sporting SA JAX"), null);
  assert.equal(visibleHomeClub("sporting", "sporting", "  "), null);
  assert.deepEqual(homeEnabledIds([], [11, 17]), []);
  const home = readFileSync(new URL("../components/SignedInHome.tsx", import.meta.url), "utf8");
  const index = readFileSync(new URL("../app/(tabs)/index.tsx", import.meta.url), "utf8");
  const sync = readFileSync(new URL("./accountFavorites.ts", import.meta.url), "utf8");
  assert.match(home, /\["weekend", "account", token, clubId \?\? "", teamIds\]/);
  assert.match(home, /visibleHomeClub/);
  assert.match(home, /rememberedHomeTeams/);
  assert.match(home, /homeShowsAddFavorites\(teamIds\)/);
  assert.match(home, /homeTitle\(headerClubName, chipTeams\[0\]\)/);
  assert.doesNotMatch(home, /club_games/);
  assert.doesNotMatch(home, /club_name/);
  assert.doesNotMatch(home, /lead_team_id/);
  assert.match(index, /<SignedInHome token=\{token\} \/>/);
  assert.match(index, /useFocusEffect/);
  assert.match(index, /invalidateQueries\(\{ queryKey: \["weekend"\] \}\)/);
  assert.match(index, /invalidateQueries\(\{ queryKey: \["dashboard"\] \}\)/);
  assert.match(sync, /invalidateQueries\(\{ queryKey: \["weekend"\] \}\)/);
  assert.match(sync, /invalidateQueries\(\{ queryKey: \["dashboard"\] \}\)/);
});

test("home teams scroll in one row and the season slider sits under them", () => {
  const home = readFileSync(new URL("../components/SignedInHome.tsx", import.meta.url), "utf8");
  assert.match(home, /teamFilterLabel/);
  assert.match(home, /toggleTeamSelection/);
  assert.match(home, /horizontal showsHorizontalScrollIndicator=\{false\}/);
  const filters = home.indexOf("teamFilterLabel");
  const slider = home.indexOf("<WindowSlider");
  assert.ok(filters > 0 && filters < slider);
  assert.doesNotMatch(home, /flexWrap: "wrap"/);
  assert.doesNotMatch(home, /Teams · \{selectedCount\}/);
});

test("an eastern kickoff keeps the New York calendar day", () => {
  assert.equal(easternDay(new Date("2026-11-28T04:30:00Z")), "2026-11-27");
  assert.equal(easternDay(new Date("2026-11-28T16:00:00Z")), "2026-11-28");
});
