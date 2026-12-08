import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useFocusEffect, useRouter } from "expo-router";
import { useCallback, useRef, useState } from "react";
import { FlatList, Platform, RefreshControl, ScrollView, Text, useWindowDimensions, View } from "react-native";

import { SignedInHome } from "@/components/SignedInHome";
import { VenueLine } from "@/components/VenueLine";
import { GameLinks } from "@/components/GameLinks";
import { Card, Crest, Hit, Loading, NavyHeader, Notice, ResultBadge, SavedDataNote } from "@/components/ui";
import { fetchDashboard } from "@/lib/api";
import { homeFavoriteChips, homeKind, rememberedHomeTeams, visibleHomeClub } from "@/lib/homeScreen";
import { formatKickoff } from "@/lib/format";
import { teamDisplayLabel } from "@/lib/format";
import { countdown, ppg, teamScoreline, wdl } from "@/lib/present";
import { useAccount } from "@/store/account";
import { useFavorites } from "@/store/favorites";
import { colors } from "@/theme";
import type { MobileGame, MobileTeamCard } from "@/lib/types";

export default function HomeScreen() {
  const token = useAccount((state) => state.token);
  const ready = useAccount((state) => state.ready);
  const queryClient = useQueryClient();
  useFocusEffect(
    useCallback(() => {
      if (!useFavorites.getState().hydrated) return;
      void queryClient.invalidateQueries({ queryKey: ["weekend"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    }, [queryClient]),
  );
  if (!ready) {
    return (
      <View style={{ flex: 1, backgroundColor: colors.bone, justifyContent: "center" }}>
        <Loading />
      </View>
    );
  }
  if (homeKind(Platform.OS, token) === "weekend") return <SignedInHome token={token} />;
  return <UnsignedHome />;
}

function UnsignedHome() {
  const router = useRouter();
  const width = useWindowDimensions().width;
  const teamIds = useFavorites((state) => state.favoriteTeamIds);
  const clubId = useFavorites((state) => state.favoriteClubId);
  const favoritesReady = useFavorites((state) => state.hydrated);
  const [now, setNow] = useState(Date.now());
  const dashboard = useQuery({
    queryKey: ["dashboard", teamIds, clubId],
    queryFn: () => fetchDashboard(teamIds, clubId),
    enabled: favoritesReady,
  });

  const loadedClub = dashboard.data?.club ?? null;
  const clubName = visibleHomeClub(favoritesReady ? clubId : null, loadedClub ? loadedClub.id : null, loadedClub?.name ?? null);
  const club = clubName ? loadedClub : null;
  const catalog = useRef<MobileTeamCard[]>([]);
  catalog.current = rememberedHomeTeams(catalog.current, dashboard.data?.teams ?? []);
  const savedTeams = favoritesReady ? homeFavoriteChips(catalog.current, teamIds) : catalog.current;
  const showAddFavorites = favoritesReady && teamIds.length === 0;
  const noFavorites = teamIds.length === 0 && !clubId;
  const lead = savedTeams[0];
  const cardWidth = Math.min(width - 72, 420);
  const last = (club?.past_10_days ?? []).reduce(
    (sum, card) => ({ wins: sum.wins + card.wins, draws: sum.draws + card.draws, losses: sum.losses + card.losses }),
    { wins: 0, draws: 0, losses: 0 },
  );

  return (
    <ScrollView
      style={{ flex: 1, backgroundColor: colors.bone }}
      contentInsetAdjustmentBehavior="never"
      refreshControl={
        <RefreshControl
          refreshing={dashboard.isRefetching}
          tintColor={colors.white}
          onRefresh={() => {
            setNow(Date.now());
            void dashboard.refetch();
          }}
        />
      }
    >
      <NavyHeader
        paddingBottom={22}
        gap={14}
        title={club ? club.name : lead ? teamDisplayLabel(lead) : "Home"}
        subtitle={
          club
            ? `Last 10 days ${last.wins}-${last.draws}-${last.losses}`
            : lead
              ? `${wdl(lead.record)} W-D-L · ${lead.rank ? `#${lead.rank}` : "Unranked"} · ${ppg(lead.ppg)} PPG`
              : null
        }
        logoName={club?.name ?? (lead ? lead.name : null)}
        logoUri={club?.logo_url ?? lead?.logo_url}
      >
        {showAddFavorites ? (
          <Hit
            label="Add favorite teams"
            onPress={() => router.push("/profile-favorites")}
            style={{ alignSelf: "flex-start", backgroundColor: colors.gold, borderRadius: 14, paddingHorizontal: 10 }}
          >
            <Text style={{ color: colors.navy, fontWeight: "800" }}>Add favorite teams</Text>
          </Hit>
        ) : club && savedTeams.length > 0 ? (
          <View style={{ flexDirection: "row", gap: 8, flexWrap: "wrap" }}>
            {savedTeams.slice(0, 4).map((team) => (
              <View key={team.id} style={{ backgroundColor: colors.gold, borderRadius: 14, paddingHorizontal: 10, minHeight: 28, justifyContent: "center" }}>
                <Text style={{ color: colors.navy, fontWeight: "800" }}>{teamDisplayLabel(team)}</Text>
              </View>
            ))}
          </View>
        ) : null}
      </NavyHeader>

      <View style={{ padding: 20, gap: 16 }}>
        {noFavorites ? null : <SavedDataNote query={dashboard} />}
        {dashboard.isPending && !noFavorites ? <Loading /> : null}
        {dashboard.isError && !dashboard.data && !noFavorites ? (
          <Notice title="Schedule unavailable" body="Pull to refresh. The home screen reads GET /mobile/dashboard." action="Try again" onAction={() => void dashboard.refetch()} />
        ) : null}
        {noFavorites || (dashboard.data && savedTeams.length === 0 && !club) ? (
          <Notice title="Pick your club and teams" body="Add up to 4 teams and 1 club. They stay on this phone." action="Choose favorites" onAction={() => router.push("/favorites")} />
        ) : null}

        {savedTeams.length > 0 ? (
          <View style={{ gap: 10 }}>
            <Text style={{ color: colors.ink, fontSize: 20, fontWeight: "800" }}>My Teams</Text>
            <FlatList
              horizontal
              data={savedTeams}
              keyExtractor={(item) => String(item.id)}
              snapToInterval={cardWidth + 12}
              decelerationRate="fast"
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={{ gap: 12 }}
              renderItem={({ item }) => <TeamMatchCard team={item} width={cardWidth} now={now} />}
            />
          </View>
        ) : null}

        {club?.next_10_days && club.next_10_days.opponents.length > 0 ? (
          <Card>
            <Text style={{ color: colors.ink, fontSize: 18, fontWeight: "800" }}>Next 10 days</Text>
            <Text style={{ color: colors.secondary, marginBottom: 10 }}>{club.next_10_days.label}</Text>
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
              {club.next_10_days.opponents.map((opponent) => (
                <View key={String(opponent.opponent_club_id)} style={{ alignItems: "center", width: 84, gap: 6 }}>
                  <Crest uri={opponent.opponent_logo_url} name={opponent.opponent_name} size={48} />
                  <Text style={{ color: colors.ink, textAlign: "center", fontWeight: "700" }} numberOfLines={2}>
                    {opponent.opponent_name}
                  </Text>
                </View>
              ))}
            </View>
          </Card>
        ) : null}
      </View>
    </ScrollView>
  );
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
