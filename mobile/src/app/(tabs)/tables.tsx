import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Modal, RefreshControl, ScrollView, Text, View, type ViewStyle } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Chip, Crest, GoldButton, Hit, Loading, Notice, PreferencesButton, ProjectionBar, ResultBadge, SavedDataNote, Segmented } from "@/components/ui";
import { fetchPredicted, fetchStandings, fetchTeams, requestErrorText } from "@/lib/api";
import { AGE_GROUPS, CONFERENCES, TIERS, ageGroupsFor, divisionChipLabel, tableLeagueLabel, tiersFor, type CompetitionLeague, type LeagueGender } from "@/lib/leagues";
import { shareText } from "@/lib/maps";
import { conferenceNames, ordinal, ppg, shortConference, signed } from "@/lib/present";
import { useFavorites } from "@/store/favorites";
import { useSession, type Division } from "@/store/session";
import { colors } from "@/theme";
import type { PredictedRow, StandingRow, Team } from "@/lib/types";

function divisionKey(division: Division): string {
  return `${division.gender}|${division.tier}|${division.conference}|${division.age_group}`;
}

function divisionOf(team: Team): Division | null {
  const conference = shortConference(team.conference);
  if (!conference) return null;
  return {
    conference,
    tier: team.tier ?? "ECNL",
    age_group: team.age_group,
    gender: team.gender === "girls" ? "girls" : "boys",
  };
}

export default function TablesScreen() {
  const insets = useSafeAreaInsets();
  const favorites = useFavorites((state) => state.favoriteTeamIds);
  const activeTeamId = useSession((state) => state.activeTeamId);
  const activeDivision = useSession((state) => state.activeDivision);
  const setActiveTeamId = useSession((state) => state.setActiveTeamId);
  const setActiveDivision = useSession((state) => state.setActiveDivision);
  const teamId = activeTeamId ?? favorites[0] ?? null;
  const [mode, setMode] = useState<"current" | "projected">("current");
  const [openId, setOpenId] = useState<number | null>(null);
  const [changing, setChanging] = useState(false);
  const teams = useQuery({
    queryKey: ["teams", "ids", favorites],
    queryFn: () => fetchTeams({ ids: favorites }),
    enabled: favorites.length > 0,
  });
  const selected = useQuery({
    queryKey: ["teams", "one", teamId],
    queryFn: () => fetchTeams({ ids: teamId == null ? [] : [teamId] }).then((rows) => rows[0] ?? null),
    enabled: teamId != null,
  });

  const divisions: Division[] = [];
  const seen = new Set<string>();
  for (const team of teams.data ?? []) {
    const next = divisionOf(team);
    if (!next) continue;
    const key = divisionKey(next);
    if (!seen.has(key)) {
      seen.add(key);
      divisions.push(next);
    }
  }

  const teamDivision = selected.data ? divisionOf(selected.data) : null;
  const extraDivision = teamDivision && !seen.has(divisionKey(teamDivision)) ? teamDivision : null;
  // While the active team is still loading, wait for its division instead of flashing the first favorite's table.
  const waitingForTeam = teamId != null && selected.isLoading;
  const chosen = activeDivision ?? teamDivision ?? (waitingForTeam ? null : (divisions[0] ?? null));
  const chosenKey = chosen ? divisionKey(chosen) : null;
  const resolving = chosen == null && (waitingForTeam || teams.isLoading);
  const divisionsFailed = teams.isError && !teams.data;

  const current = useQuery({
    queryKey: ["standings", chosen],
    queryFn: () => fetchStandings(chosen!.conference, chosen!.tier, chosen!.age_group, chosen!.gender),
    enabled: mode === "current" && chosen != null,
  });
  const projected = useQuery({
    queryKey: ["predicted", chosen],
    queryFn: () => fetchPredicted(chosen!.conference, chosen!.tier, chosen!.age_group, chosen!.gender),
    enabled: mode === "projected" && chosen != null,
  });
  const active = mode === "current" ? current : projected;
  // Standings omit crests. `/teams?ids=` already returns the same logo_url Home, Club, and Places use.
  const tableTeamIds = useMemo(() => {
    const ids = new Set<number>();
    for (const row of current.data ?? []) {
      if (row.team_id != null) ids.add(row.team_id);
    }
    for (const row of projected.data?.rows ?? []) {
      if (!row.logo_url?.trim()) ids.add(row.team_id);
    }
    return [...ids].sort((left, right) => left - right);
  }, [current.data, projected.data]);
  const logoTeams = useQuery({
    queryKey: ["teams", "table-logos", tableTeamIds],
    queryFn: async () => {
      const chunks: number[][] = [];
      for (let index = 0; index < tableTeamIds.length; index += 100) chunks.push(tableTeamIds.slice(index, index + 100));
      const groups = await Promise.all(chunks.map((ids) => fetchTeams({ ids })));
      return groups.flat();
    },
    enabled: tableTeamIds.length > 0,
  });
  const logoById = useMemo(() => {
    const logos = new Map<number, string>();
    const known = [...(teams.data ?? []), ...(selected.data ? [selected.data] : []), ...(logoTeams.data ?? [])];
    for (const team of known) {
      const logo = team.logo_url?.trim();
      if (logo) logos.set(team.id, logo);
    }
    return logos;
  }, [teams.data, selected.data, logoTeams.data]);

  function pickTeam(id: number) {
    setActiveTeamId(id);
    // The tapped row belongs to the division on screen. Keeping it avoids a reload while the team is looked up.
    if (chosen) setActiveDivision(chosen);
  }

  async function shareProjected() {
    const rows = projected.data?.rows ?? [];
    if (!chosen || rows.length === 0) return;
    const lines = [
      "Premier Gameday HQ",
      `Projected ${tableLeagueLabel(chosen.tier)} ${chosen.gender} ${chosen.age_group} ${chosen.conference}`,
      ...rows.map((row) => `${row.rank}. ${row.team_name} — ${ppg(row.predicted_points)} projected, ${row.points} now`),
      "Expected points are max(0, 3 − opponent PPG) for each remaining game.",
      "Not affiliated with ECNL.",
    ];
    await shareText(lines.join("\n"));
  }

  return (
    <ScrollView
      style={{ flex: 1, backgroundColor: colors.bone }}
      contentContainerStyle={{ paddingBottom: 32 }}
      contentInsetAdjustmentBehavior="never"
      refreshControl={<RefreshControl refreshing={active.isRefetching} tintColor={colors.navy} onRefresh={() => void active.refetch()} />}
    >
      <View style={{ backgroundColor: colors.navy, paddingTop: insets.top + 16, paddingHorizontal: 20, paddingBottom: 18, gap: 6 }}>
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
          <Text style={{ color: colors.gold, fontWeight: "800" }}>TABLES</Text>
          <PreferencesButton />
        </View>
        <Text style={{ color: colors.white, fontSize: 26, fontWeight: "800" }}>{chosen ? `${chosen.conference} · ${chosen.age_group}` : "Pick a division"}</Text>
        <Text style={{ color: "rgba(255,255,255,0.75)" }}>{chosen ? `${tableLeagueLabel(chosen.tier)} · ${chosen.gender === "girls" ? "Girls" : "Boys"}` : ""}</Text>
      </View>
      <View style={{ padding: 16, gap: 14 }}>
        <SavedDataNote query={active} />
        <Segmented
          value={mode}
          onChange={setMode}
          options={[
            { value: "current", label: "Current" },
            { value: "projected", label: "Projected" },
          ]}
        />
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
          {divisions.map((item) => (
            <Chip key={divisionKey(item)} label={divisionChipLabel(item)} selected={divisionKey(item) === chosenKey} onPress={() => setActiveDivision(item)} />
          ))}
          {extraDivision ? (
            <Chip
              label={divisionChipLabel(extraDivision)}
              selected={divisionKey(extraDivision) === chosenKey}
              onPress={() => setActiveDivision(extraDivision)}
            />
          ) : null}
          <Chip label="Change division" onPress={() => setChanging(true)} />
        </ScrollView>
        {divisionsFailed ? (
          <Notice title="Could not load divisions" body={requestErrorText(teams.error)} action="Try again" onAction={() => void teams.refetch()} />
        ) : null}
        {resolving ? <Loading /> : null}
        {chosen == null && !resolving && !divisionsFailed ? <Notice title="No division yet" body="Add a favorite team, or choose a division." action="Change division" onAction={() => setChanging(true)} /> : null}
        {active.isPending && chosen ? <Loading /> : null}
        {active.isError && !active.data ? <Notice title="Table unavailable" body={requestErrorText(active.error)} action="Try again" onAction={() => void active.refetch()} /> : null}

        {mode === "current"
          ? (current.data ?? []).map((row) => {
              const id = row.team_id;
              return (
                <CurrentRow
                  key={`${row.rank}-${row.team_name}`}
                  row={row}
                  logo={id == null ? null : logoById.get(id)}
                  favorite={id != null && favorites.includes(id)}
                  active={id != null && id === teamId}
                  onPress={id == null ? undefined : () => pickTeam(id)}
                />
              );
            })
          : null}

        {mode === "projected" && projected.data ? (
          <View style={{ gap: 12 }}>
            <View style={{ flexDirection: "row", gap: 12 }}>
              <Text style={{ color: colors.navy, fontWeight: "800" }}>Navy · points now</Text>
              <Text style={{ color: colors.draw, fontWeight: "800" }}>Gold · expected</Text>
            </View>
            {projected.data.rows.map((row) => (
              <ProjectedRow
                key={row.team_id}
                row={row}
                logo={row.logo_url?.trim() || logoById.get(row.team_id)}
                open={openId === row.team_id}
                favorite={favorites.includes(row.team_id)}
                active={row.team_id === teamId}
                onPress={() => {
                  setOpenId(openId === row.team_id ? null : row.team_id);
                  pickTeam(row.team_id);
                }}
              />
            ))}
            <GoldButton label="Share" onPress={() => void shareProjected()} />
          </View>
        ) : null}
      </View>
      <DivisionSheet
        visible={changing}
        loadError={divisionsFailed ? requestErrorText(teams.error) : null}
        onClose={() => setChanging(false)}
        onPick={(next) => { setActiveDivision(next); setChanging(false); }}
      />
    </ScrollView>
  );
}

/** Favorites keep the gold tint. The active team gets a navy outline; the padding shrinks so the row does not shift. */
function rowCard(favorite: boolean, active: boolean): ViewStyle {
  return {
    backgroundColor: favorite ? "#FFF6D8" : colors.white,
    borderRadius: 14,
    borderWidth: active ? 2 : 1,
    borderColor: active ? colors.navy : colors.line,
    padding: active ? 11 : 12,
  };
}

function CurrentRow({ row, logo, favorite, active, onPress }: { row: StandingRow; logo?: string | null; favorite: boolean; active: boolean; onPress?: () => void }) {
  const style = [rowCard(favorite, active), { gap: 6 }];
  const body = (
    <>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <Text style={{ width: 28, fontWeight: "800", color: colors.navy, fontVariant: ["tabular-nums"] }}>{row.rank}</Text>
        <Crest uri={logo} name={row.team_name} size={28} />
        <Text style={{ flex: 1, color: colors.ink, fontWeight: "800" }}>{row.team_name}</Text>
        <Text style={{ color: colors.ink, fontWeight: "800", fontVariant: ["tabular-nums"] }}>{row.points} pts</Text>
      </View>
      <Text style={{ color: colors.secondary, fontVariant: ["tabular-nums"] }}>
        GP {row.games_played} · {row.wins}-{row.draws}-{row.losses} W-D-L · GD {signed(row.goal_diff)} · {ppg(row.points_per_game)} PPG
      </Text>
      <View style={{ flexDirection: "row", gap: 4 }}>
        {(row.form ?? []).map((mark, index) => (
          <ResultBadge key={`${mark}-${index}`} result={mark} />
        ))}
      </View>
    </>
  );
  if (!onPress) return <View style={style}>{body}</View>;
  return (
    <Hit label={`Select ${row.team_name}`} onPress={onPress} style={style}>
      {body}
    </Hit>
  );
}

function ProjectedRow({ row, logo, open, favorite, active, onPress }: { row: PredictedRow; logo?: string | null; open: boolean; favorite: boolean; active: boolean; onPress: () => void }) {
  const remaining = row.cells.flatMap((cell) => cell.fixtures.filter((fixture) => fixture.status === "scheduled"));
  return (
    <View style={[rowCard(favorite, active), { gap: 8 }]}>
      <Hit label={`${row.team_name}, projected ${ordinal(row.rank)}`} onPress={onPress}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <Text style={{ color: colors.navy, fontSize: 28, fontWeight: "800", fontVariant: ["tabular-nums"] }}>{ppg(row.predicted_points)}</Text>
          <Crest uri={logo} name={row.team_name} size={28} />
          <View style={{ flex: 1 }}>
            <Text style={{ color: colors.ink, fontWeight: "800" }}>{row.rank}. {row.team_name}</Text>
            <Text style={{ color: colors.secondary }}>{row.team_name} is projected to finish {ordinal(row.rank)}.</Text>
          </View>
        </View>
      </Hit>
      <ProjectionBar points={row.points} expected={row.predicted_points} />
      <Text style={{ color: colors.secondary, fontVariant: ["tabular-nums"] }}>{row.points} now · {ppg(Math.max(row.predicted_points - row.points, 0))} expected · {row.remaining} left</Text>
      {open ? (
        <View style={{ gap: 6 }}>
          {remaining.length === 0 ? <Text style={{ color: colors.secondary }}>No remaining fixtures.</Text> : null}
          {remaining.map((fixture) => (
            <Text key={fixture.game_id} style={{ color: colors.ink }}>
              {fixture.starts_on} · {fixture.side === "home" ? "Home" : "Away"} · {fixture.expected_points == null ? "" : `${ppg(fixture.expected_points)} exp`}
            </Text>
          ))}
        </View>
      ) : null}
    </View>
  );
}

function DivisionSheet({
  visible,
  onClose,
  onPick,
  loadError,
}: {
  visible: boolean;
  onClose: () => void;
  onPick: (division: Division) => void;
  loadError?: string | null;
}) {
  const [league, setLeague] = useState<CompetitionLeague>("ECNL");
  const [gender, setGender] = useState<LeagueGender>("boys");
  const [tier, setTier] = useState<string>(TIERS[0]);
  const [age, setAge] = useState(AGE_GROUPS[0]?.value ?? "U13");
  const [conference, setConference] = useState<string>(CONFERENCES[0]);
  const ages = ageGroupsFor(gender, league);
  const roster = useQuery({
    queryKey: ["teams", "mls-roster", gender],
    queryFn: () => fetchTeams({ gender, league: "mls-next" }),
    enabled: visible && league === "MLS NEXT",
  });
  const conferences = useMemo(
    () =>
      league === "MLS NEXT"
        ? conferenceNames((roster.data ?? []).filter((team) => team.tier === tier).map((team) => team.conference))
        : [...CONFERENCES],
    [league, roster.data, tier],
  );
  useEffect(() => {
    if (league !== "MLS NEXT") return;
    if (conferences.length === 0) return;
    if (!conferences.includes(conference)) setConference(conferences[0]);
  }, [league, conference, conferences]);

  function chooseLeague(next: CompetitionLeague) {
    setLeague(next);
    setTier(tiersFor(next)[0]);
    setAge(ageGroupsFor(gender, next)[0]?.value ?? "U13");
    setConference(next === "ECNL" ? CONFERENCES[0] : "");
  }

  return (
    <Modal visible={visible} animationType="slide" onRequestClose={onClose}>
      <ScrollView style={{ flex: 1, backgroundColor: colors.bone }} contentContainerStyle={{ padding: 20, gap: 12 }}>
        <Text style={{ color: colors.navy, fontSize: 28, fontWeight: "800" }}>Change division</Text>
        {loadError ? <Notice title="Could not load divisions" body={loadError} /> : null}
        <View style={{ flexDirection: "row", gap: 8 }}>
          <Chip label="ECNL" selected={league === "ECNL"} onPress={() => chooseLeague("ECNL")} />
          <Chip label="MLS NEXT" selected={league === "MLS NEXT"} onPress={() => chooseLeague("MLS NEXT")} />
        </View>
        <View style={{ flexDirection: "row", gap: 8 }}>
          <Chip label="Boys" selected={gender === "boys"} onPress={() => setGender("boys")} />
          <Chip label="Girls" selected={gender === "girls"} onPress={() => setGender("girls")} />
        </View>
        <View style={{ flexDirection: "row", gap: 8 }}>
          {tiersFor(league).map((item) => <Chip key={item} label={tableLeagueLabel(item)} selected={tier === item} onPress={() => setTier(item)} />)}
        </View>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
          {ages.map((item) => <Chip key={item.value} label={item.label} selected={age === item.value} onPress={() => setAge(item.value)} />)}
        </ScrollView>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          {conferences.map((item) => <Chip key={item} label={item} selected={conference === item} onPress={() => setConference(item)} />)}
        </View>
        {league === "MLS NEXT" && roster.isPending ? <Text style={{ color: colors.secondary }}>Loading conferences.</Text> : null}
        {league === "MLS NEXT" && roster.isError ? <Text style={{ color: colors.loss, fontWeight: "700" }}>{requestErrorText(roster.error)}</Text> : null}
        <GoldButton
          label="Use this division"
          onPress={() => {
            if (!conference) return;
            onPick({ conference, tier, age_group: age, gender });
          }}
        />
        <GoldButton label="Close" onPress={onClose} />
      </ScrollView>
    </Modal>
  );
}
