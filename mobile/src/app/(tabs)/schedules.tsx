import { useQuery } from "@tanstack/react-query";
import FontAwesome from "@expo/vector-icons/FontAwesome";
import { useRouter, type Href } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { Modal, RefreshControl, ScrollView, Text, TextInput, View } from "react-native";

import { KindBadge } from "@/components/KindBadge";
import { Chip, Crest, GoldButton, Hit, Loading, NavyHeader, Notice, OutlineButton, ResultBadge, SavedDataNote, Segmented } from "@/components/ui";
import { fetchSchedule, fetchTeams, requestErrorText } from "@/lib/api";
import { filterTeamCatalog } from "@/lib/catalog";
import { useTeamCatalog } from "@/lib/useCatalog";
import { EVENT_FILTERS, eventKind, kindWord } from "@/lib/competitionKind";
import { clubPlacesPath } from "@/lib/finishSignIn";
import { formatKickoff, scheduleChipLabel, teamDisplayLabel } from "@/lib/format";
import { CONFERENCES, TIERS, ageGroupsFor, leagueQuery, tierLabel, tiersFor, type CompetitionLeague, type LeagueGender } from "@/lib/leagues";
import { conferenceNames, countdown, kickoffStillAhead, placeLabel, shortConference, teamScoreline, wdlFromSummary } from "@/lib/present";
import { useFavorites } from "@/store/favorites";
import { useSession } from "@/store/session";
import { colors } from "@/theme";
import type { EventFilter, Game, ScheduleFilter, Team } from "@/lib/types";

export default function SchedulesScreen() {
  const router = useRouter();
  const favorites = useFavorites((state) => state.favoriteTeamIds);
  const active = useSession((state) => state.activeTeamId);
  const setActive = useSession((state) => state.setActiveTeamId);
  const setMatchup = useSession((state) => state.setMatchup);
  const teamId = active ?? favorites[0] ?? null;
  const [filter, setFilter] = useState<ScheduleFilter>("all");
  const [eventFilter, setEventFilter] = useState<EventFilter>("all");
  const [showAll, setShowAll] = useState(false);
  const [browsing, setBrowsing] = useState(false);
  const [now, setNow] = useState(Date.now());

  const saved = useQuery({
    queryKey: ["teams", "ids", favorites],
    queryFn: () => fetchTeams({ ids: favorites }),
    enabled: favorites.length > 0,
  });
  const selected = useQuery({
    queryKey: ["teams", "one", teamId],
    queryFn: () => fetchTeams({ ids: teamId == null ? [] : [teamId] }).then((rows) => rows[0] ?? null),
    enabled: teamId != null,
  });
  const schedule = useQuery({
    queryKey: ["schedule", teamId, filter],
    queryFn: () => fetchSchedule(teamId!, filter),
    enabled: teamId != null,
  });

  const games = useMemo(() => {
    const rows = schedule.data?.games ?? [];
    if (eventFilter === "all") return rows;
    return rows.filter((game) => eventKind(game) === eventFilter);
  }, [schedule.data?.games, eventFilter]);
  const upcoming = useMemo(
    () =>
      games
        .filter((game) => (game.status === "SCHEDULED" || game.status === "POSTPONED") && kickoffStillAhead(game.starts_at, now))
        .slice()
        .sort((a, b) => a.starts_at.localeCompare(b.starts_at)),
    [games, now],
  );
  const awaitingScore = useMemo(
    () =>
      games
        .filter((game) => (game.status === "SCHEDULED" || game.status === "POSTPONED") && !kickoffStillAhead(game.starts_at, now))
        .slice()
        .sort((a, b) => b.starts_at.localeCompare(a.starts_at)),
    [games, now],
  );
  const results = useMemo(
    () =>
      games
        .filter((game) => game.status === "COMPLETED" && (game.team_result === "W" || game.team_result === "D" || game.team_result === "L"))
        .slice()
        .sort((a, b) => b.starts_at.localeCompare(a.starts_at) || b.id - a.id),
    [games],
  );
  const visibleResults = showAll ? results : results.slice(0, 10);
  const next = upcoming[0];
  const summary = schedule.data?.team_record_summary;
  const team = selected.data;
  const chips = saved.data ?? [];
  const chipIds = new Set(chips.map((item) => item.id));

  function openMatchup(game: Game) {
    if (teamId == null) return;
    setMatchup("a", teamId);
    setMatchup("b", game.opponent.id);
    router.push("/matchup");
  }

  function openFieldClub(game: Game) {
    const ownerId = game.side === "away" ? game.opponent.id : teamId;
    if (ownerId == null) return;
    void clubKeyFor(ownerId, team).then((club) => {
      if (!club) return;
      router.push(clubPlacesPath(club) as Href);
    });
  }

  return (
    <View style={{ flex: 1, backgroundColor: colors.bone }}>
      <ScrollView
        contentInsetAdjustmentBehavior="never"
        refreshControl={
          <RefreshControl
            refreshing={schedule.isRefetching}
            tintColor={colors.white}
            onRefresh={() => {
              setNow(Date.now());
              void schedule.refetch();
            }}
          />
        }
      >
        <NavyHeader
          title={team ? teamDisplayLabel(team) : "Schedules"}
          subtitle={team ? (summary?.conference ?? shortConference(team.conference)) : "Pick a team"}
          logoName={team?.name}
          logoUri={schedule.data?.logo_url ?? team?.logo_url}
        >
          {summary ? (
            <Text style={{ color: colors.white, fontSize: 18, fontWeight: "800", fontVariant: ["tabular-nums"] }}>
              {wdlFromSummary(summary.overall_record)} W-D-L · {summary.conference_rank ? `#${summary.conference_rank}` : "Unranked"}
            </Text>
          ) : null}
        </NavyHeader>

        <SavedDataNote query={schedule} style={{ paddingHorizontal: 16, paddingTop: 12 }} />
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8, padding: 16 }}>
          {chips.map((item) => (
            <Chip key={item.id} label={scheduleChipLabel(item)} selected={item.id === teamId} onPress={() => { setActive(item.id); setShowAll(false); }} />
          ))}
          {team && !chipIds.has(team.id) ? <Chip label={scheduleChipLabel(team)} selected onPress={() => undefined} /> : null}
          <Chip label="Browse" onPress={() => setBrowsing(true)} />
        </ScrollView>

        <View style={{ paddingHorizontal: 16, gap: 16, paddingBottom: 32 }}>
          <Segmented
            value={filter}
            onChange={(value) => {
              setFilter(value);
              setShowAll(false);
            }}
            options={[
              { value: "all", label: "All" },
              { value: "home", label: "Home" },
              { value: "away", label: "Away" },
            ]}
          />
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            {EVENT_FILTERS.map((item) => (
              <Chip
                key={item.id}
                label={item.label}
                selected={eventFilter === item.id}
                onPress={() => {
                  setEventFilter(item.id);
                  setShowAll(false);
                }}
              />
            ))}
          </ScrollView>
          {teamId == null ? <Notice title="No team yet" body="Add a favorite, or browse the league." action="Browse" onAction={() => setBrowsing(true)} /> : null}
          {schedule.isPending && teamId != null ? <Loading /> : null}
          {schedule.isError && !schedule.data ? <Notice title="Could not load the schedule" body="Pull to refresh." action="Try again" onAction={() => void schedule.refetch()} /> : null}

          {next ? (
            <View style={{ backgroundColor: colors.white, borderRadius: 16, borderWidth: 1, borderColor: colors.line, padding: 16, gap: 4 }}>
              <Text style={{ color: colors.secondary, fontWeight: "700" }}>Next game · {countdown(next.starts_at, now)}</Text>
              <Text style={{ color: colors.navy, fontSize: 32, fontWeight: "800", fontVariant: ["tabular-nums"] }}>{formatKickoff(next.starts_at, next.timezone).clock}</Text>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <Text style={{ color: colors.ink, fontWeight: "700", flex: 1 }}>
                  {next.side === "home" ? "vs" : "at"} {next.opponent.name}
                </Text>
                <KindBadge kind={eventKind(next)} />
              </View>
            </View>
          ) : null}

          <Text style={{ color: colors.ink, fontSize: 22, fontWeight: "800" }}>Upcoming</Text>
          {upcoming.length === 0 && !schedule.isPending ? <Text style={{ color: colors.secondary }}>No upcoming games in this filter.</Text> : null}
          {upcoming.map((game, index) => (
            <View key={game.id} style={{ flexDirection: "row", gap: 12 }}>
              <View style={{ width: 16, alignItems: "center" }}>
                <View style={{ width: 10, height: 10, borderRadius: 5, backgroundColor: colors.navy, marginTop: 6 }} />
                {index < upcoming.length - 1 ? <View style={{ width: 2, flex: 1, backgroundColor: colors.line }} /> : null}
              </View>
              <View style={{ flex: 1, paddingBottom: 12, gap: 4 }}>
                <Hit label={`Open matchup against ${game.opponent.name}`} onPress={() => openMatchup(game)}>
                  <Text style={{ color: colors.secondary }}>{formatKickoff(game.starts_at, game.timezone).day} · {formatKickoff(game.starts_at, game.timezone).clock}</Text>
                  <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                    <Crest uri={game.opponent.logo_url} name={game.opponent.name} size={28} />
                    <PlaceLine game={game} detail={game.opponent.name} />
                    <FontAwesome name="exchange" size={14} color={colors.navy} />
                  </View>
                </Hit>
                <Hit label={`Open ${game.venue_name} on Places`} onPress={() => openFieldClub(game)}>
                  <Text style={{ color: colors.navy, fontWeight: "700" }}>{placeLabel(game.venue_name, game.city, game.state, game.field_name)}</Text>
                </Hit>
                {game.status === "POSTPONED" ? <Text style={{ color: colors.draw, fontWeight: "800" }}>Postponed</Text> : null}
              </View>
            </View>
          ))}

          {awaitingScore.length > 0 ? (
            <>
              <Text style={{ color: colors.ink, fontSize: 22, fontWeight: "800" }}>Awaiting a score</Text>
              <Text style={{ color: colors.secondary }}>These kickoffs have passed, and the published schedule still has no result.</Text>
              {awaitingScore.map((game) => (
                <Hit key={game.id} label={`Open matchup against ${game.opponent.name}`} onPress={() => openMatchup(game)} style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
                  <Crest uri={game.opponent.logo_url} name={game.opponent.name} size={28} />
                  <View style={{ flex: 1 }}>
                    <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                      <PlaceLine game={game} detail={game.opponent.name} />
                      <FontAwesome name="exchange" size={14} color={colors.navy} />
                    </View>
                    <Text style={{ color: colors.secondary }}>{formatKickoff(game.starts_at, game.timezone).day}</Text>
                  </View>
                </Hit>
              ))}
            </>
          ) : null}

          <Text style={{ color: colors.ink, fontSize: 22, fontWeight: "800" }}>Results</Text>
          <Text style={{ color: colors.secondary }}>Most recent first. {summary ? `Season ${wdlFromSummary(summary.overall_record)} W-D-L.` : ""}</Text>
          {results.length === 0 && !schedule.isPending ? <Text style={{ color: colors.secondary }}>No results in this filter.</Text> : null}
          {visibleResults.map((game) => {
            const mark = game.team_result;
            if (mark !== "W" && mark !== "D" && mark !== "L") return null;
            return (
              <Hit key={game.id} label={`Result against ${game.opponent.name}`} onPress={() => openMatchup(game)} style={{ flexDirection: "row", alignItems: "center", gap: 10, backgroundColor: colors.white, borderRadius: 14, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 12 }}>
                <ResultBadge result={mark} score={teamScoreline(game)} />
                <Crest uri={game.opponent.logo_url} name={game.opponent.name} size={32} />
                <View style={{ flex: 1 }}>
                  <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                    <Text style={{ color: colors.ink, fontWeight: "800", flex: 1 }}>{game.opponent.name}</Text>
                    <FontAwesome name="exchange" size={14} color={colors.navy} />
                  </View>
                  <PlaceLine game={game} detail={formatKickoff(game.starts_at, game.timezone).day} quiet />
                </View>
              </Hit>
            );
          })}
          {!showAll && results.length > 10 ? <OutlineButton label="Show all" onPress={() => setShowAll(true)} /> : null}
        </View>
      </ScrollView>
      <BrowseSheet
        visible={browsing}
        onClose={() => setBrowsing(false)}
        onPick={(id) => {
          setActive(id);
          setShowAll(false);
          setBrowsing(false);
        }}
      />
    </View>
  );
}

function PlaceLine({ game, detail, quiet = false }: { game: Game; detail: string; quiet?: boolean }) {
  const kind = eventKind(game);
  const word = kindWord(kind);
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flex: 1 }}>
      {word ? <KindBadge kind={kind} /> : <Text style={{ color: quiet ? colors.secondary : colors.ink, fontWeight: quiet ? "400" : "800" }}>{game.side === "home" ? "Home" : "Away"}</Text>}
      <Text style={{ color: quiet ? colors.secondary : colors.ink, fontWeight: quiet ? "400" : "800", flex: 1 }} numberOfLines={2}>
        · {detail}
      </Text>
    </View>
  );
}

async function clubKeyFor(id: number, known: Team | null | undefined): Promise<string | null> {
  if (known && known.id === id) {
    if (known.club_key) return known.club_key;
    if (known.club_id != null) return String(known.club_id);
  }
  const rows = await fetchTeams({ ids: [id] });
  const row = rows[0];
  if (!row) return null;
  return row.club_key ?? (row.club_id != null ? String(row.club_id) : null);
}

function BrowseSheet({ visible, onClose, onPick }: { visible: boolean; onClose: () => void; onPick: (id: number) => void }) {
  const [league, setLeague] = useState<CompetitionLeague>("ECNL");
  const [gender, setGender] = useState<LeagueGender>("boys");
  const [tier, setTier] = useState<string>(TIERS[0]);
  const [age, setAge] = useState("U13");
  const [conference, setConference] = useState<string>(CONFERENCES[0]);
  const [draft, setDraft] = useState("");
  const catalog = useTeamCatalog(visible);
  const matched = useMemo(
    () =>
      filterTeamCatalog(catalog.data ?? [], {
        q: draft.trim().length >= 2 ? draft : undefined,
        gender,
        ageGroup: age,
        tier,
        league: leagueQuery(league),
      }),
    [catalog.data, draft, gender, age, tier, league],
  );
  const conferences = useMemo(
    () => (league === "MLS NEXT" ? conferenceNames(matched.map((team) => team.conference)) : [...CONFERENCES]),
    [league, matched],
  );
  useEffect(() => {
    if (league !== "MLS NEXT") return;
    if (conferences.length === 0) return;
    if (!conferences.includes(conference)) setConference(conferences[0]);
  }, [league, conference, conferences]);
  const rows = matched.filter((team) => shortConference(team.conference) === conference);

  function chooseLeague(next: CompetitionLeague) {
    setLeague(next);
    setTier(tiersFor(next)[0]);
    setAge(ageGroupsFor(gender, next)[0]?.value ?? "U13");
    setConference(next === "ECNL" ? CONFERENCES[0] : "");
  }

  return (
    <Modal visible={visible} animationType="slide" onRequestClose={onClose}>
      <ScrollView style={{ flex: 1, backgroundColor: colors.bone }} contentContainerStyle={{ padding: 20, gap: 12 }}>
        <Text style={{ color: colors.navy, fontSize: 28, fontWeight: "800" }}>Browse</Text>
        <View style={{ flexDirection: "row", gap: 8 }}>
          <Chip label="ECNL" selected={league === "ECNL"} onPress={() => chooseLeague("ECNL")} />
          <Chip label="MLS NEXT" selected={league === "MLS NEXT"} onPress={() => chooseLeague("MLS NEXT")} />
        </View>
        <View style={{ flexDirection: "row", gap: 8 }}>
          <Chip label="Boys" selected={gender === "boys"} onPress={() => setGender("boys")} />
          <Chip label="Girls" selected={gender === "girls"} onPress={() => setGender("girls")} />
        </View>
        <View style={{ flexDirection: "row", gap: 8 }}>
          {tiersFor(league).map((item) => (
            <Chip key={item} label={tierLabel(item)} selected={tier === item} onPress={() => setTier(item)} />
          ))}
        </View>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
          {ageGroupsFor(gender, league).map((item) => (
            <Chip key={item.value} label={item.label} selected={age === item.value} onPress={() => setAge(item.value)} />
          ))}
        </ScrollView>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
          {conferences.map((item) => (
            <Chip key={item} label={item} selected={conference === item} onPress={() => setConference(item)} />
          ))}
        </ScrollView>
        <TextInput
          value={draft}
          onChangeText={setDraft}
          placeholder="Search teams"
          placeholderTextColor={colors.secondary}
          style={{ minHeight: 44, borderRadius: 12, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.white, paddingHorizontal: 12, color: colors.ink }}
        />
        {catalog.isPending ? <Text style={{ color: colors.secondary }}>Loading teams.</Text> : null}
        {catalog.isError ? <Text style={{ color: colors.loss, fontWeight: "700" }}>{requestErrorText(catalog.error)}</Text> : null}
        {rows.slice(0, 20).map((team) => (
          <Hit key={team.id} label={teamDisplayLabel(team)} onPress={() => onPick(team.id)} style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
            <Crest uri={team.logo_url} name={team.name} size={32} />
            <Text style={{ color: colors.ink, fontWeight: "800", flex: 1 }}>{teamDisplayLabel(team)}</Text>
          </Hit>
        ))}
        <GoldButton label="Close" onPress={onClose} />
      </ScrollView>
    </Modal>
  );
}
