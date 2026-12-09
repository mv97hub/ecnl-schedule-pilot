import { useQueries, useQuery } from "@tanstack/react-query";
import { useRouter, type Href } from "expo-router";
import { useEffect, useMemo, useRef, useState } from "react";
import { RefreshControl, ScrollView, Text, useWindowDimensions, View } from "react-native";

import { FieldMap } from "@/components/FieldMap";
import type { MapPoint } from "@/components/fieldMap";
import { WindowSlider } from "@/components/WindowSlider";
import { GameLinks } from "@/components/GameLinks";
import { VenueLine } from "@/components/VenueLine";
import { Card, Crest, Hit, Loading, NavyHeader, Notice, ResultBadge } from "@/components/ui";
import { fetchClub, fetchDashboard, fetchSchedule, fetchTeams, fetchWeekend } from "@/lib/api";
import { loadDeviceWeekend } from "@/lib/deviceWeekend";
import { placePath } from "@/lib/finishSignIn";
import { formatKickoff, teamDisplayLabel } from "@/lib/format";
import type { MobileGame, MobileTeamCard, Team, WeekendTeam } from "@/lib/types";
import { countdown, ppg, teamScoreline } from "@/lib/present";
import {
  easternDay,
  homeEnabledIds,
  homeFavoriteChips,
  homeShowsAddFavorites,
  homeWindowEnd,
  rememberedHomeTeams,
  sliderRangeEnd,
  visibleHomeClub,
} from "@/lib/homeScreen";
import { lastPlayedChips, type RecentChip } from "@/lib/recentGames";
import {
  buildPins,
  buildStops,
  dayLabel,
  eachDay,
  pinNumbers,
  statusLabel,
  teamFilterLabel,
  toggleTeamSelection,
  visibleGames,
} from "@/lib/weekend";
import { useFavorites } from "@/store/favorites";
import { colors, resultColor } from "@/theme";

/** One home for a session and for teams saved on the phone. Nothing on this screen requires an account. */
export function SignedInHome({ token }: { token: string | null }) {
  const router = useRouter();
  const { height, width } = useWindowDimensions();
  const teamIds = useFavorites((state) => state.favoriteTeamIds);
  const clubId = useFavorites((state) => state.favoriteClubId);
  const favoritesReady = useFavorites((state) => state.hydrated);
  const scrollRef = useRef<{ scrollTo: (options: { y: number; animated?: boolean }) => void } | null>(null);
  const rowY = useRef<Record<string, number>>({});
  const bodyY = useRef(0);
  const listY = useRef(0);
  const appliedToken = useRef<string | null | undefined>(undefined);
  const catalog = useRef<WeekendTeam[]>([]);
  const dashboardCatalog = useRef<MobileTeamCard[]>([]);
  const weekend = useQuery({
    queryKey: token ? ["weekend", "account", token, clubId ?? "", teamIds] : ["weekend", "device", clubId, teamIds],
    queryFn: () => (token ? fetchWeekend(token) : loadDeviceWeekend(clubId, teamIds)),
    enabled: favoritesReady,
  });
  const savedClub = useQuery({
    queryKey: ["club", clubId],
    queryFn: () => fetchClub(clubId!),
    enabled: favoritesReady && Boolean(clubId),
  });
  const knownTeams = useQuery({
    queryKey: ["teams", "ids", teamIds],
    queryFn: () => fetchTeams({ ids: teamIds }),
    enabled: favoritesReady && teamIds.length > 0,
  });
  const dashboard = useQuery({
    queryKey: ["dashboard", teamIds, clubId],
    queryFn: () => fetchDashboard(teamIds, clubId),
    enabled: favoritesReady && (teamIds.length > 0 || Boolean(clubId)),
  });
  const payload = weekend.data ?? null;
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [turnedOff, setTurnedOff] = useState<number[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now());
  const incomingTeams = [
    ...(payload?.teams ?? []),
    ...(knownTeams.data ?? []).flatMap((team) => {
      const row = asWeekendTeam(team);
      return row ? [row] : [];
    }),
  ];
  catalog.current = rememberedHomeTeams(catalog.current, incomingTeams);
  const favoriteIds = favoritesReady ? teamIds : [];
  const chipTeams = homeFavoriteChips(catalog.current, favoriteIds);
  const enabledTeams = homeEnabledIds(
    chipTeams.map((team) => team.id),
    turnedOff,
  );
  const headerClubName = visibleHomeClub(favoritesReady ? clubId : null, savedClub.data ? savedClub.data.id : null, savedClub.data?.name ?? null);
  const headerLogo = headerClubName ? (savedClub.data?.logo_url ?? null) : null;
  const showAddFavorites = favoritesReady && homeShowsAddFavorites(teamIds);
  const showWeekend = Boolean(payload) && chipTeams.length > 0;
  dashboardCatalog.current = rememberedHomeTeams(dashboardCatalog.current, dashboard.data?.teams ?? []);
  const myTeams = homeFavoriteChips(dashboardCatalog.current, favoriteIds);
  const dashboardClub = dashboard.data?.club ?? null;
  const nextTenClub = visibleHomeClub(favoritesReady ? clubId : null, dashboardClub ? dashboardClub.id : null, dashboardClub?.name ?? null);
  const nextTen = nextTenClub ? (dashboardClub?.next_10_days ?? null) : null;
  const cardWidth = Math.min(width - 72, 420);

  useEffect(() => {
    if (!favoritesReady) return;
    setSelected(null);
    setTurnedOff((current) => {
      if (teamIds.length === 0) return current.length === 0 ? current : [];
      const allowed = new Set(teamIds);
      const next = current.filter((id) => allowed.has(id));
      return next.length === current.length ? current : next;
    });
  }, [favoritesReady, clubId, teamIds]);

  useEffect(() => {
    if (!payload) return;
    const key = `${token ?? ""}:${clubId ?? ""}:${teamIds.join(",")}`;
    if (appliedToken.current === key && start) return;
    appliedToken.current = key;
    const origin = payload.range_start || payload.window_start;
    setStart(origin);
    setEnd(homeWindowEnd(origin));
    setSelected(null);
  }, [payload, start, token, clubId, teamIds]);

  const rangeStart = payload?.range_start || payload?.window_start || "";
  const rangeEnd = payload ? sliderRangeEnd(rangeStart, payload.range_end) : "";
  const rangeDays = useMemo(() => (rangeStart && rangeEnd ? eachDay(rangeStart, rangeEnd) : []), [rangeStart, rangeEnd]);
  const windowStart = start || rangeStart;
  const windowEnd = end || (rangeStart ? homeWindowEnd(rangeStart) : "");
  const games = useMemo(
    () => (payload ? visibleGames(payload.games, windowStart, windowEnd, enabledTeams) : []),
    [payload, windowStart, windowEnd, enabledTeams],
  );
  const stops = useMemo(() => buildStops(games), [games]);
  const pins = useMemo(() => buildPins(stops), [stops]);
  const numbers = useMemo(() => pinNumbers(stops, pins), [stops, pins]);
  const focusId = selected
    ? (pins.find((pin) => pin.id === selected)?.id ?? pins.find((pin) => numbers.get(selected) === pin.number)?.id ?? null)
    : null;
  const recentTeams = chipTeams;
  const scheduleQueries = useQueries({
    queries: recentTeams.map((team) => ({
      queryKey: ["schedule", "recent", team.id],
      queryFn: () => fetchSchedule(team.id, "all"),
      staleTime: 60_000,
    })),
  });
  const recentChips = lastPlayedChips(
    recentTeams.flatMap((team, index) => {
      if (!enabledTeams.includes(team.id)) return [];
      const squadLabel = teamDisplayLabel(team);
      return (scheduleQueries[index]?.data?.games ?? []).map((game) => ({
        id: game.id,
        startsAt: game.starts_at,
        status: game.status,
        side: game.side,
        homeScore: game.home_score,
        awayScore: game.away_score,
        result: game.team_result,
        venueName: game.venue_name,
        city: game.city,
        state: game.state,
        fieldName: game.field_name,
        opponentName: game.opponent.name,
        squadLabel,
      }));
    }),
  );
  const points = useMemo<MapPoint[]>(() => {
    const markers: MapPoint[] = pins.map((pin) => ({
      id: pin.id,
      latitude: pin.latitude,
      longitude: pin.longitude,
      label: pin.label,
      number: pin.number,
      kind: "field",
    }));
    if (payload?.home) {
      markers.push({
        id: "home",
        latitude: payload.home.latitude,
        longitude: payload.home.longitude,
        label: "Home",
        kind: "star",
      });
    }
    return markers;
  }, [pins, payload?.home]);

  function chooseStart(value: string) {
    if (!payload || !value || value < rangeStart || value > rangeEnd) return;
    setStart(value > windowEnd ? windowEnd : value);
    setSelected(null);
  }

  function chooseEnd(value: string) {
    if (!payload || !value || value < rangeStart || value > rangeEnd) return;
    setEnd(value < windowStart ? windowStart : value);
    setSelected(null);
  }

  function toggleTeam(id: number) {
    const ids = chipTeams.map((team) => team.id);
    setTurnedOff(() => {
      const next = toggleTeamSelection(enabledTeams, id);
      return ids.filter((item) => !next.includes(item));
    });
    setSelected(null);
  }

  function showStop(id: string) {
    if (id === "home") return;
    setSelected(id);
    const y = rowY.current[id];
    if (y == null) return;
    scrollRef.current?.scrollTo({ y: Math.max(0, y - 12), animated: true });
  }

  const sectionTitle = { color: colors.navy, fontSize: 20, fontWeight: "800" as const };

  return (
    <ScrollView
      ref={(node) => {
        scrollRef.current = node;
      }}
      style={{ flex: 1, backgroundColor: colors.bone }}
      refreshControl={
        <RefreshControl
          refreshing={weekend.isRefetching || dashboard.isRefetching}
          tintColor={colors.white}
          onRefresh={() => {
            setNow(Date.now());
            void weekend.refetch();
            void dashboard.refetch();
            for (const query of scheduleQueries) void query.refetch();
          }}
        />
      }
    >
      <View>
        <NavyHeader
          paddingBottom={16}
          title={homeTitle(headerClubName, chipTeams[0])}
          logoName={headerClubName ?? chipTeams[0]?.name ?? null}
          logoUri={headerLogo}
        />

        <View
          style={{ padding: 20, gap: 20 }}
          onLayout={(event) => {
            bodyY.current = event.nativeEvent.layout.y;
          }}
        >
          {weekend.isPending && !payload && !showAddFavorites ? <Loading label="Loading your next three months." /> : null}
          {weekend.isError && !payload ? (
            <Notice
              title="Schedule unavailable"
              body={token ? "Pull to refresh. The home screen reads GET /me/weekend." : "Pull to refresh. The home screen reads the club and teams saved on this phone."}
              action="Try again"
              onAction={() => void weekend.refetch()}
            />
          ) : null}
          {showAddFavorites ? (
            <Hit
              label="Add favorite teams"
              onPress={() => router.push("/profile-favorites" as Href)}
              style={{ alignSelf: "flex-start", backgroundColor: colors.white, borderRadius: 999, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 14 }}
            >
              <Text style={{ color: colors.navy, fontWeight: "800" }}>Add favorite teams</Text>
            </Hit>
          ) : null}
          {chipTeams.length > 0 ? (
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
              {chipTeams.map((team) => {
                const on = enabledTeams.includes(team.id);
                const label = teamFilterLabel(team);
                return (
                  <Hit
                    key={team.id}
                    label={label}
                    pressed={on}
                    onPress={() => toggleTeam(team.id)}
                    style={{ backgroundColor: on ? colors.navy : colors.white, borderRadius: 999, borderWidth: 1, borderColor: on ? colors.navy : colors.line, paddingHorizontal: 14 }}
                  >
                    <Text style={{ color: on ? colors.white : colors.navy, fontWeight: "800" }}>{label}</Text>
                  </Hit>
                );
              })}
            </ScrollView>
          ) : null}
          {payload && !payload.has_favorites && chipTeams.length === 0 ? (
            <Notice
              title="Pick your club and teams"
              body="Add one club and up to four teams under Favorites."
              action="Edit club and teams"
              onAction={() => router.push("/profile-favorites" as Href)}
            />
          ) : null}
          {dashboard.isError && !dashboard.data && teamIds.length > 0 && !(weekend.isError && !payload) ? (
            <Notice
              title="Teams unavailable"
              body="Pull to refresh. Team cards read GET /mobile/dashboard."
              action="Try again"
              onAction={() => void dashboard.refetch()}
            />
          ) : null}

          {myTeams.length > 0 ? (
            <View style={{ gap: 10 }}>
              <Text style={sectionTitle}>My Teams</Text>
              <ScrollView horizontal decelerationRate="fast" snapToInterval={cardWidth + 12} showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 12 }}>
                {myTeams.map((team) => (
                  <TeamMatchCard key={team.id} team={team} width={cardWidth} now={now} />
                ))}
              </ScrollView>
            </View>
          ) : null}

          {nextTen && nextTen.opponents.length > 0 ? (
            <Card>
              <Text style={sectionTitle}>Next 10 days</Text>
              <Text style={{ color: colors.secondary, marginBottom: 10 }}>{nextTen.label}</Text>
              <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 12 }}>
                {nextTen.opponents.map((opponent) => (
                  <View key={String(opponent.opponent_club_id)} style={{ alignItems: "center", width: 84, gap: 6 }}>
                    <Crest uri={opponent.opponent_logo_url} name={opponent.opponent_name} size={48} />
                    <Text style={{ color: colors.ink, textAlign: "center", fontWeight: "700" }} numberOfLines={2}>
                      {opponent.opponent_name}
                    </Text>
                  </View>
                ))}
              </ScrollView>
            </Card>
          ) : null}

          {showWeekend ? (
            <>
              <WindowSlider days={rangeDays} start={windowStart} end={windowEnd} onStart={chooseStart} onEnd={chooseEnd} />

              {recentChips.length > 0 ? (
                <View style={{ gap: 8 }}>
                  <Text style={sectionTitle}>Recent games</Text>
                  {recentChips.map((chip) => (
                    <RecentGameChip
                      key={chip.id}
                      chip={chip}
                      onOpen={() =>
                        router.push(
                          placePath({
                            venueName: chip.venueName,
                            city: chip.city,
                            state: chip.state,
                            clubName: headerClubName,
                            logoUrl: headerLogo,
                          }) as Href,
                        )
                      }
                    />
                  ))}
                </View>
              ) : null}

              <FieldMap points={points} focusId={focusId} onSelect={showStop} height={Math.max(280, Math.round(height * 0.5))} />
              <Text style={{ color: colors.secondary, lineHeight: 20 }}>Pins are stored field locations. They are not confirmed on the ground.</Text>

              <View
                style={{ gap: 10 }}
                onLayout={(event) => {
                  listY.current = bodyY.current + event.nativeEvent.layout.y;
                }}
              >
                <Text style={sectionTitle}>Upcoming locations</Text>
                {stops.length === 0 ? <Text style={{ color: colors.secondary }}>No games in this window.</Text> : null}
                {stops.map((stop) => {
                  const number = numbers.get(stop.id);
                  return (
                    <View
                      key={stop.id}
                      onLayout={(event) => {
                        rowY.current[stop.id] = listY.current + event.nativeEvent.layout.y;
                      }}
                    >
                      <Card style={{ borderColor: selected === stop.id ? colors.gold : colors.line, borderWidth: selected === stop.id ? 2 : 1 }}>
                        <Hit label={`${dayLabel(stop.day)} ${stop.complex}`} onPress={() => setSelected(stop.id)}>
                          <View style={{ flexDirection: "row", justifyContent: "space-between", gap: 8, alignItems: "center" }}>
                            <View style={{ flexDirection: "row", alignItems: "center", gap: 8, flex: 1 }}>
                              {number ? (
                                <View style={{ width: 24, height: 24, borderRadius: 12, backgroundColor: colors.navy, alignItems: "center", justifyContent: "center" }}>
                                  <Text style={{ color: colors.white, fontWeight: "800", fontSize: 12 }}>{number}</Text>
                                </View>
                              ) : null}
                              <Text style={{ color: colors.navy, fontSize: 18, fontWeight: "800" }}>{dayLabel(stop.day)}</Text>
                            </View>
                            <Text style={{ color: colors.secondary }}>{stop.city}, {stop.state}</Text>
                          </View>
                          <Text style={{ color: colors.ink, fontWeight: "700", marginTop: 6 }}>{stop.complex}</Text>
                        </Hit>
                        {stop.kickoffs.map((kick) => {
                          const label = statusLabel(kick.status);
                          return (
                            <View key={`${kick.gameId}-${kick.teamId}`} style={{ marginTop: 8, gap: 2 }}>
                              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                                <Crest uri={kick.logo} name={kick.opponent} size={28} />
                                <Text style={{ color: colors.ink, flex: 1 }}>
                                  <Text style={{ fontWeight: "800", color: colors.navy }}>{kick.clock}</Text>
                                  {kick.field ? ` · ${kick.field}` : ""} · {kick.squad} · {kick.side === "home" ? "vs" : "at"} {kick.opponent}
                                  {label ? <Text style={{ color: colors.secondary, fontWeight: "700" }}>{` ${label}`}</Text> : null}
                                </Text>
                              </View>
                              <GameLinks
                                place={{ venueKey: stop.venueKey, venueName: stop.complex, city: stop.city, state: stop.state }}
                                teamId={kick.teamId}
                                opponentId={kick.opponentId}
                                side={kick.side}
                              />
                            </View>
                          );
                        })}
                        {!stop.pin && stop.pinMissing ? <Text style={{ color: colors.secondary, marginTop: 8 }}>Map pin not stored</Text> : null}
                      </Card>
                    </View>
                  );
                })}
              </View>
            </>
          ) : null}
        </View>
      </View>
    </ScrollView>
  );
}

function homeTitle(clubName: string | null, lead: WeekendTeam | undefined): string {
  if (clubName) return clubName;
  return lead ? teamDisplayLabel(lead) : "Home";
}

function asWeekendTeam(team: Team): WeekendTeam | null {
  if (team.gender !== "boys" && team.gender !== "girls") return null;
  return {
    id: team.id,
    name: team.name,
    age_group: team.age_group,
    gender: team.gender,
    tier: team.tier ?? "",
  };
}

function TeamMatchCard({ team, width, now }: { team: MobileTeamCard; width: number; now: number }) {
  const game = team.next_game;
  const when = game ? formatKickoff(game.starts_at, game.timezone) : null;
  const score = team.last_result ? teamScoreline(team.last_result) : null;
  return (
    <View style={{ width, backgroundColor: colors.white, borderRadius: 18, borderWidth: 1, borderColor: colors.line, padding: 16, gap: 12 }}>
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <Text style={{ color: colors.ink, fontSize: 20, fontWeight: "800", flex: 1 }}>{teamDisplayLabel(team)}</Text>
        <Text style={{ color: colors.ink, fontVariant: ["tabular-nums"], fontWeight: "700" }}>
          {team.rank ? `#${team.rank}` : "—"} · {ppg(team.ppg)} PPG
        </Text>
      </View>
      {game && when ? (
        <View style={{ gap: 4 }}>
          <Text style={{ color: colors.secondary }}>{countdown(game.starts_at, now)} · {when.weekday} {when.day}</Text>
          <Text style={{ color: colors.navy, fontSize: 36, fontWeight: "800", fontVariant: ["tabular-nums"] }}>{when.clock}</Text>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <Crest uri={game.opponent.logo_url} name={game.opponent.name} size={36} />
            <Text style={{ color: colors.ink, fontWeight: "700", flex: 1 }}>
              {game.side === "home" ? "vs" : "at"} {game.opponent.name}
            </Text>
          </View>
          <FieldLink game={game} />
        </View>
      ) : (
        <Text style={{ color: colors.secondary, fontSize: 16 }}>No upcoming game.</Text>
      )}
      {team.last_result?.team_result ? (
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <ResultBadge result={team.last_result.team_result} score={score} />
          <View style={{ flex: 1 }}>
            <Text style={{ color: colors.ink, fontWeight: "700" }} numberOfLines={1}>
              Last · {team.last_result.opponent.name}
            </Text>
            <Text style={{ color: colors.secondary }}>{formatKickoff(team.last_result.starts_at, team.last_result.timezone).day}</Text>
          </View>
        </View>
      ) : null}
      {game ? (
        <GameLinks
          place={{ venueName: game.venue_name, city: game.city, state: game.state }}
          teamId={team.id}
          opponentId={game.opponent.id}
          side={game.side}
        />
      ) : null}
    </View>
  );
}

function FieldLink({ game }: { game: MobileGame }) {
  return (
    <VenueLine
      name={game.venue_name}
      city={game.city}
      state={game.state}
      field={game.field_name}
      latitude={game.latitude}
      longitude={game.longitude}
    />
  );
}

function RecentGameChip({ chip, onOpen }: { chip: RecentChip; onOpen: () => void }) {
  const day = easternDay(new Date(chip.startsAt));
  return (
    <Hit
      label={`Open ${chip.venueName || chip.fieldLine}`}
      onPress={onOpen}
      style={{ backgroundColor: colors.bone, borderLeftWidth: 3, borderLeftColor: colors.gold, borderRadius: 12, padding: 12, flexDirection: "row", alignItems: "center", gap: 10 }}
    >
      <View style={{ width: 56, alignItems: "center", gap: 4 }}>
        <Text style={{ color: colors.navy, fontSize: 20, fontWeight: "800", fontVariant: ["tabular-nums"] }}>{chip.score}</Text>
        <View style={{ minWidth: 28, minHeight: 28, borderRadius: 8, backgroundColor: resultColor(chip.result), alignItems: "center", justifyContent: "center", paddingHorizontal: 6 }}>
          <Text style={{ color: colors.white, fontWeight: "800" }}>{chip.result}</Text>
        </View>
      </View>
      <View style={{ flex: 1, gap: 2 }}>
        {day ? <Text style={{ color: colors.navy, fontWeight: "700", fontSize: 13 }}>{dayLabel(day)}</Text> : null}
        <Text style={{ color: colors.navy, fontWeight: "800" }}>{chip.matchup}</Text>
        <Text style={{ color: colors.secondary, fontSize: 13 }}>{chip.fieldLine}</Text>
      </View>
    </Hit>
  );
}
