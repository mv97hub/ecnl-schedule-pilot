import { useQueries, useQuery } from "@tanstack/react-query";
import { useRouter, type Href } from "expo-router";
import { useEffect, useMemo, useRef, useState } from "react";
import { Modal, RefreshControl, ScrollView, Text, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { FieldFamilySummary } from "@/components/FieldFamilySummary";
import { FieldMap } from "@/components/FieldMap";
import type { MapPoint } from "@/components/fieldMap";
import { WindowSlider } from "@/components/WindowSlider";
import { GameLinks } from "@/components/GameLinks";
import { Card, Crest, GoldButton, Hit, Loading, Notice, OutlineButton, PreferencesButton } from "@/components/ui";
import { fetchLocationDetail, fetchSchedule, fetchWeekend } from "@/lib/api";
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
  sharedClubLogo,
  statusLabel,
  tablePlace,
  teamSheetLabel,
  visibleGames,
  type Stop,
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
  const [teamsOpen, setTeamsOpen] = useState(false);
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
  const lookups = useMemo(() => fieldLookups(stops), [stops]);
  const sessionToken = token && token !== "preview" ? token : null;
  const detailQueries = useQueries({
    queries: lookups.map((venue) => ({
      queryKey: ["locations", "detail", "home-tile", venue.id, Boolean(sessionToken)],
      queryFn: () =>
        fetchLocationDetail(
          {
            venueKey: venue.venueKey || undefined,
            venueName: venue.venueName,
            city: venue.city,
            state: venue.state,
          },
          sessionToken,
        ),
      retry: false,
      staleTime: 60_000,
    })),
  });
  const details = new Map(lookups.map((venue, index) => [venue.id, detailQueries[index]]));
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
  const roster = recentTeams.map((team, index) => {
    const schedule = scheduleQueries[index]?.data;
    return {
      id: team.id,
      team,
      rank: schedule?.team_record_summary.conference_rank ?? null,
      logoUrl: schedule?.logo_url ?? null,
      clubId: schedule?.club_id ?? null,
    };
  });
  const selectedCount = roster.filter((row) => enabledTeams.includes(row.id)).length;
  const filterLogo = sharedClubLogo(roster, enabledTeams);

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
    setEnabledTeams((current) => (current.includes(id) ? current.filter((teamId) => teamId !== id) : [...current, id]));
    setSelected(null);
  }

  function selectAllTeams() {
    setEnabledTeams(roster.map((row) => row.id));
    setSelected(null);
  }

  function clearTeams() {
    setEnabledTeams([]);
    setSelected(null);
  }

  function showStop(id: string) {
    if (id === "home") return;
    setSelected(id);
    const y = rowY.current[id];
    if (y == null) return;
    scrollRef.current?.scrollTo({ y: Math.max(0, y - 12), animated: true });
  }

  return (
    <>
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
          <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
            <Text style={{ color: colors.gold, fontWeight: "800", letterSpacing: 0.6 }}>PREMIER GAMEDAY HQ</Text>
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
              {roster.length > 0 ? (
                <Hit
                  label={`Teams, ${selectedCount} selected`}
                  onPress={() => setTeamsOpen(true)}
                  style={{ alignSelf: "flex-start", flexDirection: "row", alignItems: "center", gap: 8, backgroundColor: colors.white, borderRadius: 999, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 12 }}
                >
                  {filterLogo ? <Crest uri={filterLogo} name={payload.club_name ?? "Club"} size={28} /> : null}
                  <Text style={{ color: colors.navy, fontWeight: "800" }}>Teams · {selectedCount}</Text>
                </Hit>
              ) : null}

              {recentChips.length > 0 ? (
                <View style={{ gap: 8 }}>
                  <Text style={{ color: colors.navy, fontWeight: "800", letterSpacing: 0.6, fontSize: 12 }}>RECENT GAMES</Text>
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

              <View style={{ gap: 10 }}>
                <Text style={{ color: colors.navy, fontSize: 20, fontWeight: "800" }}>Upcoming opponents</Text>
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

              <WindowSlider days={rangeDays} start={windowStart} end={windowEnd} onStart={chooseStart} onEnd={chooseEnd} />

              <FieldMap points={points} focusId={focusId} onSelect={showStop} height={Math.max(280, Math.round(height * 0.5))} />
              <Text style={{ color: colors.secondary, lineHeight: 20 }}>Pins are stored field locations. They are not confirmed on the ground.</Text>

              <View
                style={{ gap: 10 }}
                onLayout={(event) => {
                  listY.current = bodyY.current + event.nativeEvent.layout.y;
                }}
              >
                <Text style={{ color: colors.navy, fontSize: 20, fontWeight: "800" }}>Upcoming locations</Text>
                {stops.length === 0 ? <Text style={{ color: colors.secondary }}>No games in this window.</Text> : null}
                {stops.map((stop) => {
                  const number = numbers.get(stop.id);
                  const lookup = details.get(fieldId(stop) ?? "");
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
                        <FieldFamilySummary
                          detail={lookup?.data ?? null}
                          pending={Boolean(lookup?.isPending)}
                        />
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
    <TeamSheet
      visible={teamsOpen}
      rows={roster}
      enabled={enabledTeams}
      onClose={() => setTeamsOpen(false)}
      onToggle={toggleTeam}
      onAll={selectAllTeams}
      onClear={clearTeams}
    />
    </>
  );
}

function TeamSheet({
  visible,
  rows,
  enabled,
  onClose,
  onToggle,
  onAll,
  onClear,
}: {
  visible: boolean;
  rows: { id: number; team: Parameters<typeof teamSheetLabel>[0]; rank: number | null; logoUrl: string | null }[];
  enabled: number[];
  onClose: () => void;
  onToggle: (id: number) => void;
  onAll: () => void;
  onClear: () => void;
}) {
  return (
    <Modal visible={visible} animationType="slide" onRequestClose={onClose}>
      <ScrollView style={{ flex: 1, backgroundColor: colors.bone }} contentContainerStyle={{ padding: 20, gap: 12 }}>
        <Text style={{ color: colors.navy, fontSize: 28, fontWeight: "800" }}>Teams</Text>
        <View style={{ flexDirection: "row", gap: 8 }}>
          <View style={{ flex: 1 }}>
            <OutlineButton label="All" onPress={onAll} />
          </View>
          <View style={{ flex: 1 }}>
            <OutlineButton label="Clear" onPress={onClear} />
          </View>
        </View>
        {rows.map((row) => {
          const on = enabled.includes(row.id);
          const place = tablePlace(row.rank);
          return (
            <Hit
              key={row.id}
              label={teamSheetLabel(row.team)}
              pressed={on}
              onPress={() => onToggle(row.id)}
              style={{ flexDirection: "row", alignItems: "center", gap: 10, backgroundColor: colors.white, borderRadius: 14, borderWidth: 1, borderColor: on ? colors.navy : colors.line, paddingHorizontal: 12 }}
            >
              <Crest uri={row.logoUrl} name={row.team.name} size={36} />
              <Text style={{ color: colors.navy, fontWeight: "800", flex: 1 }}>{teamSheetLabel(row.team)}</Text>
              {place ? <Text style={{ color: colors.navy, fontWeight: "800", fontVariant: ["tabular-nums"] }}>{place}</Text> : null}
            </Hit>
          );
        })}
        <GoldButton label="Close" onPress={onClose} />
      </ScrollView>
    </Modal>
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

function fieldId(stop: Stop): string | null {
  const name = stop.complex.trim();
  if (!name || name.toLowerCase() === "tbd") return null;
  if (stop.venueKey.trim()) return `key:${stop.venueKey}`;
  return `place:${name}|${stop.city}|${stop.state}`;
}

function fieldLookups(stops: Stop[]): { id: string; venueKey: string; venueName: string; city: string; state: string }[] {
  const seen = new Map<string, { id: string; venueKey: string; venueName: string; city: string; state: string }>();
  for (const stop of stops) {
    const id = fieldId(stop);
    if (!id || seen.has(id)) continue;
    seen.set(id, { id, venueKey: stop.venueKey, venueName: stop.complex, city: stop.city, state: stop.state });
  }
  return [...seen.values()];
}
