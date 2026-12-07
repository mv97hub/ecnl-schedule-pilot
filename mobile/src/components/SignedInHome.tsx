import { useQueries, useQuery } from "@tanstack/react-query";
import { useRouter, type Href } from "expo-router";
import { useEffect, useMemo, useRef, useState } from "react";
import { Image, RefreshControl, ScrollView, Text, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { FieldMap } from "@/components/FieldMap";
import type { MapPoint } from "@/components/fieldMap";
import { WindowSlider } from "@/components/WindowSlider";
import { GameLinks } from "@/components/GameLinks";
import { Card, Crest, Hit, Loading, Notice, PreferencesButton } from "@/components/ui";
import { fetchSchedule, fetchWeekend } from "@/lib/api";
import { loadDeviceWeekend } from "@/lib/deviceWeekend";
import { placePath } from "@/lib/finishSignIn";
import { easternDay, homeWindowEnd, sliderRangeEnd } from "@/lib/homeScreen";
import { lastPlayedChips, type RecentChip } from "@/lib/recentGames";
import {
  buildOpponents,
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
import { useSession } from "@/store/session";
import { colors, resultColor } from "@/theme";

export function SignedInHome({ token }: { token: string | null }) {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const height = useWindowDimensions().height;
  const teamIds = useFavorites((state) => state.favoriteTeamIds);
  const clubId = useFavorites((state) => state.favoriteClubId);
  const setMatchup = useSession((state) => state.setMatchup);
  const scrollRef = useRef<{ scrollTo: (options: { y: number; animated?: boolean }) => void } | null>(null);
  const rowY = useRef<Record<string, number>>({});
  const bodyY = useRef(0);
  const listY = useRef(0);
  const appliedToken = useRef<string | null | undefined>(undefined);
  const weekend = useQuery({
    queryKey: token ? ["weekend", token] : ["weekend", "device", clubId, teamIds],
    queryFn: () => (token ? fetchWeekend(token) : loadDeviceWeekend(clubId, teamIds)),
  });
  const payload = weekend.data ?? null;
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [enabledTeams, setEnabledTeams] = useState<number[]>([]);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    if (!payload) return;
    if (appliedToken.current === token && start) return;
    appliedToken.current = token;
    const origin = payload.range_start || payload.window_start;
    setStart(origin);
    setEnd(homeWindowEnd(origin));
    setEnabledTeams(payload.teams.map((team) => team.id));
    setSelected(null);
  }, [payload, start, token]);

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
  const opponents = useMemo(() => buildOpponents(games), [games]);
  const pins = useMemo(() => buildPins(stops), [stops]);
  const numbers = useMemo(() => pinNumbers(stops, pins), [stops, pins]);
  const focusId = selected
    ? (pins.find((pin) => pin.id === selected)?.id ?? pins.find((pin) => numbers.get(selected) === pin.number)?.id ?? null)
    : null;
  const recentTeams = payload?.teams ?? [];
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
      const squadLabel = `${team.age_group} ${team.gender === "girls" ? "Girls" : "Boys"}`;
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
    setEnabledTeams((current) => toggleTeamSelection(current, id));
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
          refreshing={weekend.isRefetching}
          tintColor={colors.navy}
          onRefresh={() => {
            void weekend.refetch();
            for (const query of scheduleQueries) void query.refetch();
          }}
        />
      }
    >
      <View>
        <View style={{ backgroundColor: colors.navy, paddingTop: insets.top + 16, paddingHorizontal: 20, paddingBottom: 16 }}>
          <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 10, flex: 1 }}>
              <Image
                source={require("../../assets/icon.png")}
                accessibilityElementsHidden
                importantForAccessibility="no"
                style={{ width: 40, height: 40, borderRadius: 8 }}
              />
              <Text style={{ color: colors.gold, fontWeight: "800", fontSize: 22, flexShrink: 1 }}>Premier Gameday HQ</Text>
            </View>
            <PreferencesButton />
          </View>
        </View>

        <View
          style={{ padding: 20, gap: 20 }}
          onLayout={(event) => {
            bodyY.current = event.nativeEvent.layout.y;
          }}
        >
          {weekend.isPending ? <Loading label="Loading your next three months." /> : null}
          {weekend.isError && !payload ? (
            <Notice
              title="Schedule unavailable"
              body={token ? "Pull to refresh. The home screen reads GET /me/weekend." : "Pull to refresh. The home screen reads the club and teams saved on this phone."}
              action="Try again"
              onAction={() => void weekend.refetch()}
            />
          ) : null}
          {payload && !payload.has_favorites ? (
            <Notice
              title="Pick your club and teams"
              body="Add one club and up to four teams under Favorites."
              action="Edit club and teams"
              onAction={() => router.push("/profile-favorites" as Href)}
            />
          ) : null}

          {payload?.has_favorites ? (
            <>
              {recentTeams.length > 0 ? (
                <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
                  {recentTeams.map((team) => {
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
                            clubName: payload?.club_name,
                            logoUrl: payload?.club_logo_url,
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

              <View style={{ gap: 10 }}>
                <Text style={sectionTitle}>Upcoming opponents</Text>
                {opponents.length === 0 ? <Text style={{ color: colors.secondary }}>No opponents in this window.</Text> : null}
                <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 16 }}>
                  {opponents.map((opponent) => (
                    <View key={opponent.key} style={{ width: 140, alignItems: "center", gap: 6 }}>
                      <Crest uri={opponent.logo} name={opponent.name} size={48} />
                      <Text style={{ color: colors.navy, fontWeight: "800", textAlign: "center" }}>{opponent.name}</Text>
                      <Text style={{ color: colors.secondary }}>{dayLabel(opponent.day)}</Text>
                      {opponent.squads.map((squad) => (
                        <Hit
                          key={`${squad.teamId}-${squad.opponentId}`}
                          label={`${squad.label} Match Up`}
                          onPress={() => {
                            setMatchup("a", squad.teamId);
                            setMatchup("b", squad.opponentId);
                            router.push("/matchup");
                          }}
                        >
                          <Text style={{ color: colors.navy, fontWeight: "700", textAlign: "center", textDecorationLine: "underline" }}>
                            {squad.label} · {squad.side === "home" ? "vs" : "at"} · Match Up
                          </Text>
                        </Hit>
                      ))}
                    </View>
                  ))}
                </ScrollView>
              </View>
            </>
          ) : null}
        </View>
      </View>
    </ScrollView>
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
