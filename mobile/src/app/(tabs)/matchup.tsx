import FontAwesome from "@expo/vector-icons/FontAwesome";
import { useQuery } from "@tanstack/react-query";
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { useMemo, useRef, useState, type ReactNode } from "react";
import { Modal, RefreshControl, ScrollView, Text, TextInput, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { KindBadge } from "@/components/KindBadge";
import { Card, Chip, Crest, EdgeMeter, GoldButton, Hit, Loading, Notice, PreferencesButton, ResultBadge, SavedDataNote, Segmented } from "@/components/ui";
import { fetchDashboard, fetchHeadToHead, fetchTeams, requestErrorText, websiteOrigin } from "@/lib/api";
import { filterTeamCatalog } from "@/lib/catalog";
import { useTeamCatalog } from "@/lib/useCatalog";
import { commonPlace, eventKind, kindWord } from "@/lib/competitionKind";
import { teamDisplayLabel } from "@/lib/format";
import { matchupSearch } from "@/lib/formatShareText";
import { CONFERENCES, ageGroupsFor, leagueOfTier, leagueQuery, tableLeagueLabel, tierLabel, tiersFor, type CompetitionLeague, type LeagueGender } from "@/lib/leagues";
import { filterMatchupTeams, pickerConferences } from "@/lib/matchupPicker";
import { shareText } from "@/lib/maps";
import { verdictSentence } from "@/lib/present";
import { useFavorites } from "@/store/favorites";
import { useSession } from "@/store/session";
import { colors, resultColor } from "@/theme";
import type { CommonGame, CommonOpponent, CountRecord, DirectMatch, FormGame, SplitRecord, TeamTape } from "@/lib/types";

function namedTeam(
  team: { name: string; age_group: string; tier?: string | null } | null | undefined,
  gender: LeagueGender | null | undefined,
  fallback = "",
): string {
  if (!team?.name) return fallback;
  return teamDisplayLabel({ name: team.name, age_group: team.age_group, gender, tier: team.tier });
}

function isPng(bytes: Uint8Array): boolean {
  return bytes.length >= 8 && bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47;
}

async function presentMatchupImage(teamA: number, teamB: number, gender?: LeagueGender): Promise<void> {
  const url = `${websiteOrigin()}/api/og/away-day?${matchupSearch(teamA, teamB, false, gender)}`;
  const file = await File.downloadFileAsync(url, new File(Paths.cache, `away-day-${teamA}-${teamB}`), { idempotent: true });
  if (!isPng(await file.bytes())) throw new Error("Matchup image was not a PNG");
  if (!(await Sharing.isAvailableAsync())) throw new Error("Sharing is unavailable");
  try {
    await Sharing.shareAsync(file.uri, { mimeType: "image/png", UTI: "public.png", dialogTitle: "Share matchup" });
  } catch {
    // The sheet closed without a second text share.
  }
}

function useSideTeam(teamId: number | null) {
  return useQuery({
    queryKey: ["teams", "one", teamId],
    queryFn: () => fetchTeams({ ids: teamId == null ? [] : [teamId] }).then((rows) => rows[0] ?? null),
    enabled: teamId != null,
  });
}

export default function MatchupScreen() {
  const insets = useSafeAreaInsets();
  const favorites = useFavorites((state) => state.favoriteTeamIds);
  const clubId = useFavorites((state) => state.favoriteClubId);
  const matchupA = useSession((state) => state.matchupA);
  const matchupB = useSession((state) => state.matchupB);
  const setMatchup = useSession((state) => state.setMatchup);
  const [slot, setSlot] = useState<"a" | "b" | null>(null);
  const [view, setView] = useState<"stats" | "direct" | "common">("stats");
  const sharing = useRef(false);
  const dashboard = useQuery({
    queryKey: ["dashboard", favorites, clubId],
    queryFn: () => fetchDashboard(favorites, clubId),
  });
  const teamA = matchupA ?? favorites[0] ?? null;
  const suggestedB = dashboard.data?.teams.find((team) => team.id === teamA)?.next_game?.opponent.id ?? null;
  const teamB = matchupB ?? suggestedB;
  const sideA = useSideTeam(teamA);
  const sideB = useSideTeam(teamB);
  const report = useQuery({
    queryKey: ["h2h", teamA, teamB],
    queryFn: () => fetchHeadToHead(teamA!, teamB!),
    enabled: teamA != null && teamB != null && teamA !== teamB,
  });
  const left = report.data?.team_a_stats;
  const right = report.data?.team_b_stats;
  const cardA = dashboard.data?.teams.find((team) => team.id === teamA);
  const cardB = dashboard.data?.teams.find((team) => team.id === teamB);
  const genderA = sideA.data?.gender ?? cardA?.gender ?? sideB.data?.gender ?? cardB?.gender;
  const genderB = sideB.data?.gender ?? cardB?.gender ?? sideA.data?.gender ?? cardA?.gender;
  const leftLabel = namedTeam(left, genderA);
  const rightLabel = namedTeam(right, genderB, "Opponent");
  const lockedGender: LeagueGender | undefined = slot === "b" ? (sideA.data?.gender ?? cardA?.gender) : undefined;
  const lockedLeague: CompetitionLeague | undefined = slot === "b" ? leagueOfTier(sideA.data?.tier ?? cardA?.tier) : undefined;

  async function share() {
    if (!report.data || !left || !right || teamA == null || teamB == null || teamA === teamB || sharing.current) return;
    sharing.current = true;
    const sentence = verdictSentence(report.data.scouting_report, leftLabel, rightLabel);
    const message = `Premier Gameday HQ\n${leftLabel} vs ${rightLabel}\n${sentence}\n${report.data.scouting_report.projected_tempo}\nNot affiliated with ECNL.`;
    const gender = cardA?.gender ?? cardB?.gender;
    try {
      await presentMatchupImage(teamA, teamB, gender);
    } catch {
      await shareText(message);
    } finally {
      sharing.current = false;
    }
  }

  return (
    <ScrollView
      style={{ flex: 1, backgroundColor: colors.bone }}
      contentContainerStyle={{ paddingBottom: 32 }}
      contentInsetAdjustmentBehavior="never"
      refreshControl={<RefreshControl refreshing={report.isRefetching} tintColor={colors.white} onRefresh={() => void report.refetch()} />}
    >
      <View style={{ backgroundColor: colors.navy, paddingTop: insets.top + 16, paddingHorizontal: 20, paddingBottom: 18, gap: 12 }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <Hit label="Share matchup" onPress={() => void share()} style={{ width: 44, alignItems: "center" }}>
            <FontAwesome name="share-alt" size={22} color={colors.white} />
          </Hit>
          <Slot name={left ? leftLabel : "Your team"} logo={left?.logo_url} onPress={() => setSlot("a")} />
          <Text style={{ color: colors.white, fontWeight: "800" }}>vs</Text>
          <Slot name={right ? rightLabel : "Opponent"} logo={right?.logo_url} onPress={() => setSlot("b")} />
          <View style={{ width: 44, alignItems: "center" }}>
            <PreferencesButton />
          </View>
        </View>
        {report.data && left && right ? <EdgeMeter value={report.data.scouting_report.edge_meter} favored={report.data.scouting_report.favored_team} /> : null}
      </View>
      <View style={{ padding: 16, gap: 12 }}>
        <SavedDataNote query={report} />
        {teamA == null || teamB == null || teamA === teamB ? <Notice title="Choose two teams" body="The matchup opens on your default team and its next opponent." /> : null}
        {report.isPending && teamA != null && teamB != null && teamA !== teamB ? <Loading /> : null}
        {report.isError && !report.data ? <Notice title="Matchup unavailable" body="Those teams need to share a gender and a league." action="Try again" onAction={() => void report.refetch()} /> : null}
        {report.data ? (
          <>
            <Segmented
              value={view}
              onChange={setView}
              options={[
                { value: "stats", label: "Stats" },
                { value: "direct", label: "Direct" },
                { value: "common", label: "Common" },
              ]}
            />
            {view === "stats" && left && right ? <StatsTable left={left} right={right} leftLabel={leftLabel} rightLabel={rightLabel} /> : null}
            {view === "direct" && left ? (
              <DirectMeetings
                games={report.data.direct_matches.games}
                summary={report.data.direct_matches.summary}
                leftId={left.team_id}
                leftName={leftLabel}
                rightName={right ? rightLabel : "Opponent"}
              />
            ) : null}
            {view === "common" && left && right ? (
              <CommonOpponents rows={report.data.common_opponents} leftName={leftLabel} rightName={rightLabel} />
            ) : null}
          </>
        ) : null}
      </View>
      <TeamSheet
        visible={slot != null}
        gender={lockedGender}
        league={lockedLeague}
        onClose={() => setSlot(null)}
        onPick={(id) => {
          if (slot) setMatchup(slot, id);
          if (slot === "a") setMatchup("b", null);
          setSlot(null);
        }}
      />
    </ScrollView>
  );
}

function Slot({ name, logo, onPress }: { name: string; logo?: string | null; onPress: () => void }) {
  return (
    <View style={{ flex: 1, alignItems: "center" }}>
      <Hit label={`Change ${name}`} onPress={onPress} style={{ alignSelf: "stretch", alignItems: "center", gap: 6 }}>
        <Crest uri={logo} name={name} size={56} />
        <Text style={{ color: colors.white, fontWeight: "800", textAlign: "center" }}>{name}</Text>
      </Hit>
    </View>
  );
}

type Side = "a" | "b" | null;

function better(left: number | null | undefined, right: number | null | undefined, higher: boolean): Side {
  if (left == null && right == null) return null;
  if (left == null) return "b";
  if (right == null) return "a";
  if (left === right) return null;
  return (higher ? left > right : left < right) ? "a" : "b";
}

function recordLead(left: CountRecord, right: CountRecord): Side {
  if (left.pts !== right.pts) return left.pts > right.pts ? "a" : "b";
  if (left.gd !== right.gd) return left.gd > right.gd ? "a" : "b";
  if (left.ppg !== right.ppg) return left.ppg > right.ppg ? "a" : "b";
  return null;
}

function splitLead(left: SplitRecord, right: SplitRecord): Side {
  if (left.ppg !== right.ppg) return left.ppg > right.ppg ? "a" : "b";
  if (left.w !== right.w) return left.w > right.w ? "a" : "b";
  return null;
}

function formPoints(team: TeamTape): number {
  return team.last_5_form.reduce((sum, game) => sum + (game.result === "W" ? 3 : game.result === "D" ? 1 : 0), 0);
}

function wdlLabel(row: { w: number; d: number; l: number }): string {
  return `${row.w}-${row.d}-${row.l} W-D-L`;
}

function meetingDate(iso: string): string {
  const [year, month, day] = iso.split("-").map(Number);
  if (!year || !month || !day) return iso;
  return new Date(year, month - 1, day).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

function meetingPlace(game: DirectMatch): string {
  const field = game.field_number ? `Field ${game.field_number}` : null;
  const city = [game.city, game.state].filter(Boolean).join(", ");
  return [game.complex_name, field, city].filter(Boolean).join(" · ");
}

function leftScore(game: DirectMatch, leftId: number): string | null {
  if (game.home_score == null || game.away_score == null) return null;
  const home = game.home_team_id === leftId;
  const goalsFor = home ? game.home_score : game.away_score;
  const goalsAgainst = home ? game.away_score : game.home_score;
  return `${goalsFor}\u2013${goalsAgainst}`;
}

function sideResults(games: CommonGame[]): string {
  const played = games
    .filter((game): game is CommonGame & { result: "W" | "L" | "D" } => game.result === "W" || game.result === "L" || game.result === "D")
    .sort((a, b) => b.date.localeCompare(a.date) || b.game_id - a.game_id);
  if (played.length === 0) return "No result";
  return played
    .map((game) => {
      const score = game.team_score != null && game.opponent_score != null ? ` ${game.team_score}\u2013${game.opponent_score}` : "";
      return `${game.result}${score} ${commonPlace(game)}`;
    })
    .join(", ");
}

function FormMarks({ games, align }: { games: FormGame[]; align: "left" | "right" }) {
  if (games.length === 0) return <Text style={{ color: colors.secondary, fontSize: 13, textAlign: align }}>No results yet</Text>;
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: align === "left" ? "flex-start" : "flex-end", gap: 4 }}>
      {games.map((game) => (
        <View
          key={game.game_id}
          accessibilityLabel={`${game.result} ${game.score} versus ${game.opponent_name}`}
          style={{ width: 22, height: 22, borderRadius: 11, backgroundColor: resultColor(game.result), alignItems: "center", justifyContent: "center" }}
        >
          <Text style={{ color: colors.white, fontSize: 11, fontWeight: "800" }}>{game.result}</Text>
        </View>
      ))}
    </View>
  );
}

function StatsTable({ left, right, leftLabel, rightLabel }: { left: TeamTape; right: TeamTape; leftLabel: string; rightLabel: string }) {
  const rows: { label: string; left: ReactNode; right: ReactNode; lead: Side }[] = [
    {
      label: "Conference rank",
      left: left.conference_rank == null ? "—" : `#${left.conference_rank}`,
      right: right.conference_rank == null ? "—" : `#${right.conference_rank}`,
      lead: better(left.conference_rank, right.conference_rank, false),
    },
    {
      label: "Points per game",
      left: left.official_ppg == null ? "—" : left.official_ppg.toFixed(2),
      right: right.official_ppg == null ? "—" : right.official_ppg.toFixed(2),
      lead: better(left.official_ppg, right.official_ppg, true),
    },
    {
      label: "Overall record",
      left: wdlLabel(left.overall_record),
      right: wdlLabel(right.overall_record),
      lead: recordLead(left.overall_record, right.overall_record),
    },
    {
      label: "Goals for",
      left: `${left.overall_record.gf} · ${left.avg_gf.toFixed(2)} avg`,
      right: `${right.overall_record.gf} · ${right.avg_gf.toFixed(2)} avg`,
      lead: better(left.overall_record.gf, right.overall_record.gf, true),
    },
    {
      label: "Goals against",
      left: `${left.overall_record.ga} · ${left.avg_ga.toFixed(2)} avg`,
      right: `${right.overall_record.ga} · ${right.avg_ga.toFixed(2)} avg`,
      lead: better(left.overall_record.ga, right.overall_record.ga, false),
    },
    {
      label: "Home",
      left: `${wdlLabel(left.home_record)} · ${left.home_record.ppg.toFixed(2)} PPG`,
      right: `${wdlLabel(right.home_record)} · ${right.home_record.ppg.toFixed(2)} PPG`,
      lead: splitLead(left.home_record, right.home_record),
    },
    {
      label: "Away",
      left: `${wdlLabel(left.away_record)} · ${left.away_record.ppg.toFixed(2)} PPG`,
      right: `${wdlLabel(right.away_record)} · ${right.away_record.ppg.toFixed(2)} PPG`,
      lead: splitLead(left.away_record, right.away_record),
    },
    {
      label: "Last five",
      left: <FormMarks games={left.last_5_form} align="left" />,
      right: <FormMarks games={right.last_5_form} align="right" />,
      lead: better(formPoints(left), formPoints(right), true),
    },
  ];
  return (
    <Card>
      <View accessibilityLabel={`${leftLabel} on the left, ${rightLabel} on the right`} style={{ gap: 2 }}>
        <View style={{ flexDirection: "row", alignItems: "flex-start", gap: 8, paddingBottom: 6 }}>
          <Text style={{ color: colors.navy, fontWeight: "800", textAlign: "left", flex: 1 }}>{leftLabel}</Text>
          <View style={{ width: 92 }} />
          <Text style={{ color: colors.navy, fontWeight: "800", textAlign: "right", flex: 1 }}>{rightLabel}</Text>
        </View>
        {rows.map((row) => (
          <View key={row.label} style={{ flexDirection: "row", alignItems: "center", gap: 8, borderTopWidth: 1, borderTopColor: colors.line, paddingVertical: 6 }}>
            <StatCell lead={row.lead === "a"} align="left">{row.left}</StatCell>
            <Text style={{ width: 92, color: colors.secondary, fontSize: 11, fontWeight: "700", textAlign: "center" }}>{row.label}</Text>
            <StatCell lead={row.lead === "b"} align="right">{row.right}</StatCell>
          </View>
        ))}
      </View>
    </Card>
  );
}

function StatCell({ lead, align, children }: { lead: boolean; align: "left" | "right"; children: ReactNode }) {
  return (
    <View style={{ flex: 1, alignItems: align === "left" ? "flex-start" : "flex-end", borderRadius: 8, backgroundColor: lead ? "#FFF6D8" : "transparent", paddingHorizontal: 4, paddingVertical: 2 }}>
      {typeof children === "string" ? (
        <Text style={{ color: lead ? colors.navy : colors.ink, fontWeight: lead ? "800" : "600", fontSize: 13, textAlign: align, fontVariant: ["tabular-nums"] }}>{children}</Text>
      ) : (
        children
      )}
    </View>
  );
}

function DirectMeetings({
  games,
  summary,
  leftId,
  leftName,
  rightName,
}: {
  games: DirectMatch[];
  summary: { team_a_wins: number; team_b_wins: number; draws: number };
  leftId: number;
  leftName: string;
  rightName: string;
}) {
  const past = games
    .filter((game) => game.status === "COMPLETED" && game.home_score != null && game.away_score != null)
    .sort((a, b) => b.date.localeCompare(a.date) || (b.kickoff_time ?? "").localeCompare(a.kickoff_time ?? "") || b.game_id - a.game_id);
  if (past.length === 0) {
    return (
      <Card>
        <Text style={{ color: colors.ink, fontWeight: "800" }}>These teams have not played.</Text>
      </Card>
    );
  }
  return (
    <View style={{ gap: 8 }}>
      <Text style={{ color: colors.secondary }}>
        {leftName} {summary.team_a_wins} wins · {rightName} {summary.team_b_wins} wins · {summary.draws} draws
      </Text>
      {past.map((game) => (
        <Card key={game.game_id}>
          <Text style={{ color: colors.secondary }}>{meetingDate(game.date)}</Text>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 6 }}>
            {game.team_a_result ? <ResultBadge result={game.team_a_result} score={leftScore(game, leftId)} /> : null}
            {kindWord(eventKind(game)) ? <KindBadge kind={eventKind(game)} /> : <Text style={{ color: colors.ink, fontWeight: "700" }}>{game.venue_type}</Text>}
          </View>
          <Text style={{ color: colors.secondary, marginTop: 4 }}>{meetingPlace(game)}</Text>
        </Card>
      ))}
    </View>
  );
}

function CommonOpponents({ rows, leftName, rightName }: { rows: CommonOpponent[]; leftName: string; rightName: string }) {
  return (
    <View style={{ gap: 8 }}>
      <Text accessibilityRole="header" style={{ color: colors.ink, fontSize: 20, fontWeight: "800" }}>Common Opponents</Text>
      {rows.length === 0 ? <Text style={{ color: colors.secondary }}>No shared opponents yet.</Text> : null}
      {rows.map((opponent) => (
        <Card key={opponent.id}>
          <Text style={{ color: colors.ink, fontWeight: "800" }}>{opponent.name}</Text>
          <View style={{ flexDirection: "row", gap: 12, marginTop: 8 }}>
            <View style={{ flex: 1, gap: 2 }}>
              <Text style={{ color: colors.secondary, fontSize: 12 }}>{leftName}</Text>
              <Text style={{ color: colors.ink, fontWeight: "700" }}>{sideResults(opponent.team_a_games)}</Text>
            </View>
            <View style={{ flex: 1, gap: 2 }}>
              <Text style={{ color: colors.secondary, fontSize: 12 }}>{rightName}</Text>
              <Text style={{ color: colors.ink, fontWeight: "700" }}>{sideResults(opponent.team_b_games)}</Text>
            </View>
          </View>
        </Card>
      ))}
    </View>
  );
}

function TeamSheet({
  visible,
  gender,
  league,
  onClose,
  onPick,
}: {
  visible: boolean;
  gender?: LeagueGender;
  league?: CompetitionLeague;
  onClose: () => void;
  onPick: (id: number) => void;
}) {
  const [draft, setDraft] = useState("");
  const [picked, setPicked] = useState<LeagueGender>(gender ?? "boys");
  const [pickedLeague, setPickedLeague] = useState<CompetitionLeague>(league ?? "ECNL");
  const [tier, setTier] = useState(tiersFor(league ?? "ECNL")[0]);
  const [age, setAge] = useState(ageGroupsFor(gender ?? "boys", league ?? "ECNL")[0]?.value ?? "U13");
  const [conference, setConference] = useState<string>(CONFERENCES[0]);
  const who = gender ?? picked;
  const which = league ?? pickedLeague;
  const tierChoices = tiersFor(which);
  const activeTier = tierChoices.some((item) => item === tier) ? tier : tierChoices[0];
  const ages = ageGroupsFor(who, which);
  const activeAge = ages.some((item) => item.value === age) ? age : (ages[0]?.value ?? "U13");
  const roster = useTeamCatalog(visible);
  const rosterRows = useMemo(
    () => filterTeamCatalog(roster.data ?? [], { gender: who, league: leagueQuery(which) }),
    [roster.data, who, which],
  );
  const conferences = useMemo(
    () => pickerConferences(which, rosterRows, activeTier),
    [which, rosterRows, activeTier],
  );
  const activeConference = conferences.includes(conference) ? conference : (conferences[0] ?? "");
  const rows = useMemo(
    () =>
      filterMatchupTeams(rosterRows, {
        league: which,
        tier: activeTier,
        ageGroup: activeAge,
        conference: which === "ECNL" ? activeConference : undefined,
        query: draft,
      }),
    [rosterRows, which, activeTier, activeAge, activeConference, draft],
  );

  function chooseLeague(next: CompetitionLeague) {
    setPickedLeague(next);
    setTier(tiersFor(next)[0]);
    setAge(ageGroupsFor(who, next)[0]?.value ?? "U13");
    if (next === "ECNL") setConference(CONFERENCES[0]);
  }

  return (
    <Modal visible={visible} animationType="slide" onRequestClose={onClose}>
      <ScrollView style={{ flex: 1, backgroundColor: colors.bone }} contentContainerStyle={{ padding: 20, gap: 12 }}>
        <Text style={{ color: colors.navy, fontSize: 28, fontWeight: "800" }}>{gender && league ? "Same gender and league" : "Choose a team"}</Text>
        {gender && league ? (
          <Text style={{ color: colors.secondary }}>Showing {who === "girls" ? "girls" : "boys"} {which} teams, matching the other side.</Text>
        ) : (
          <>
            <View style={{ flexDirection: "row", gap: 8 }}>
              <Chip label="ECNL" selected={which === "ECNL"} onPress={() => chooseLeague("ECNL")} />
              <Chip label="MLS NEXT" selected={which === "MLS NEXT"} onPress={() => chooseLeague("MLS NEXT")} />
            </View>
            <View style={{ flexDirection: "row", gap: 8 }}>
              <Chip label="Boys" selected={who === "boys"} onPress={() => setPicked("boys")} />
              <Chip label="Girls" selected={who === "girls"} onPress={() => setPicked("girls")} />
            </View>
          </>
        )}
        <View style={{ flexDirection: "row", gap: 8 }}>
          {tierChoices.map((item) => (
            <Chip key={item} label={which === "MLS NEXT" ? tierLabel(item) : tableLeagueLabel(item)} selected={activeTier === item} onPress={() => setTier(item)} />
          ))}
        </View>
        {which === "ECNL" ? (
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
            {conferences.map((item) => (
              <Chip key={item} label={item} selected={activeConference === item} onPress={() => setConference(item)} />
            ))}
          </View>
        ) : null}
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
          {ages.map((item) => (
            <Chip key={item.value} label={item.label} selected={activeAge === item.value} onPress={() => setAge(item.value)} />
          ))}
        </ScrollView>
        <TextInput
          value={draft}
          onChangeText={setDraft}
          placeholder="Search teams"
          placeholderTextColor={colors.secondary}
          style={{ minHeight: 44, borderRadius: 12, backgroundColor: colors.white, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 12, color: colors.ink }}
        />
        {roster.isPending ? <Text style={{ color: colors.secondary }}>Loading teams.</Text> : null}
        {roster.isError ? <Text style={{ color: colors.loss, fontWeight: "700" }}>{requestErrorText(roster.error)}</Text> : null}
        {!roster.isPending && !roster.isError && rows.length === 0 ? <Text style={{ color: colors.secondary }}>No teams match.</Text> : null}
        {rows.map((team) => (
          <Hit key={team.id} label={teamDisplayLabel({ ...team, gender: who })} onPress={() => onPick(team.id)} style={{ flexDirection: "row", gap: 10, alignItems: "center" }}>
            <Crest uri={team.logo_url} name={team.name} size={32} />
            <Text style={{ color: colors.ink, fontWeight: "800", flex: 1 }}>{teamDisplayLabel({ ...team, gender: who })}</Text>
          </Hit>
        ))}
        <GoldButton label="Close" onPress={onClose} />
      </ScrollView>
    </Modal>
  );
}
