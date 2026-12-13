import { useEffect, useMemo, useRef, useState } from "react";
import { Keyboard, ScrollView, Text, TextInput, View } from "react-native";
import { useQuery } from "@tanstack/react-query";

import { Chip, Crest, Hit, OutlineButton } from "@/components/ui";
import { useAccount } from "@/store/account";
import { CLUB_SEARCH_LIMIT, fetchClub, requestErrorText } from "@/lib/api";
import { clubChoices, filterTeamCatalog } from "@/lib/catalog";
import { favoriteSlotLabel, tableLeagueLabel } from "@/lib/leagues";
import { useClubCatalog, useTeamCatalog } from "@/lib/useCatalog";
import { MAX_FAVORITE_TEAMS, useFavorites } from "@/store/favorites";
import { colors } from "@/theme";

/** Club squad button. Sex, age, and the league name, for example "B U14 · ECNL RL". */
function squadButtonLabel(squad: { gender?: "boys" | "girls"; age_group: string; tier?: string | null }): string {
  const mark = squad.gender === "girls" ? "G" : squad.gender === "boys" ? "B" : "";
  const age = squad.age_group.trim();
  const level = tableLeagueLabel(squad.tier);
  const who = [mark, age].filter(Boolean).join(" ");
  return who ? `${who} · ${level}` : level;
}

function teamCountLabel(count: number): string {
  return `${count} ${count === 1 ? "team" : "teams"}`;
}

export function FavoritesEditor() {
  const syncNote = useAccount((state) => state.favoritesSyncNote);
  const clubId = useFavorites((state) => state.favoriteClubId);
  const teamIds = useFavorites((state) => state.favoriteTeamIds);
  const setClub = useFavorites((state) => state.setClub);
  const addTeam = useFavorites((state) => state.addTeam);
  const removeTeam = useFavorites((state) => state.removeTeam);
  const moveTeam = useFavorites((state) => state.moveTeam);
  const [clubDraft, setClubDraft] = useState("");
  const clubPressHeld = useRef(false);
  const clubListDragged = useRef(false);
  const clubTouch = useRef({ x: 0, y: 0 });
  const clubQueryText = clubDraft.trim();
  const clubCatalog = useClubCatalog();
  const teamCatalog = useTeamCatalog();
  const clubRows = useMemo(() => clubChoices(clubCatalog.data, clubQueryText), [clubCatalog.data, clubQueryText]);
  const club = useQuery({
    queryKey: ["club", clubId],
    queryFn: () => fetchClub(clubId!),
    enabled: !!clubId,
  });
  const byId = useMemo(() => {
    const rows = filterTeamCatalog(teamCatalog.data ?? [], { ids: teamIds });
    return new Map(rows.map((team) => [team.id, team]));
  }, [teamCatalog.data, teamIds]);
  const full = teamIds.length >= MAX_FAVORITE_TEAMS;
  const clubResultsOpen = !clubId || clubDraft.trim().length > 0;

  function releaseClubSearch() {
    clubPressHeld.current = false;
  }

  // A row press blocks search edits so the open list does not move under the finger.
  // Choosing a club unmounts that row before finger-up, which left the lock on and swallowed later keystrokes.
  function changeClubDraft(value: string) {
    if (clubPressHeld.current && clubResultsOpen) return;
    releaseClubSearch();
    setClubDraft(value);
  }

  useEffect(() => {
    if (!clubResultsOpen) releaseClubSearch();
  }, [clubResultsOpen]);

  return (
    <View style={{ gap: 16 }}>
      {syncNote ? <Text style={{ color: colors.ink, lineHeight: 20 }}>{syncNote}</Text> : null}

      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
        <Text style={{ color: colors.ink, fontSize: 18, fontWeight: "800" }}>Teams</Text>
        <Text style={{ color: colors.secondary, fontVariant: ["tabular-nums"], fontWeight: "700" }}>
          {teamIds.length} / {MAX_FAVORITE_TEAMS}
        </Text>
      </View>
      {teamCatalog.isError ? <Text style={{ color: colors.loss, fontWeight: "700" }}>{requestErrorText(teamCatalog.error)}</Text> : null}
      {teamIds.length === 0 ? <Text style={{ color: colors.secondary }}>No teams yet.</Text> : null}
      {teamIds.map((id, index) => {
        const team = byId.get(id);
        return (
          <View key={id} style={{ backgroundColor: colors.white, borderRadius: 14, borderWidth: 1, borderColor: colors.line, padding: 12, gap: 8 }}>
            <Text style={{ color: colors.ink, fontWeight: "800" }}>{team ? favoriteSlotLabel(team) : `Team ${id}`}</Text>
            <Text style={{ color: colors.secondary }}>{index === 0 ? "Default" : `Slot ${index + 1}`}</Text>
            <View style={{ flexDirection: "row", gap: 8 }}>
              <View style={{ flex: 1 }}>
                <OutlineButton label="Move up" onPress={() => moveTeam(index, -1)} />
              </View>
              <View style={{ flex: 1 }}>
                <OutlineButton label="Move down" onPress={() => moveTeam(index, 1)} />
              </View>
              <View style={{ flex: 1 }}>
                <OutlineButton label="Remove" onPress={() => removeTeam(id)} />
              </View>
            </View>
          </View>
        );
      })}
      {full ? <Text style={{ color: colors.ink, fontWeight: "700" }}>4 of 4</Text> : null}

      <Text style={{ color: colors.secondary }}>1. Choose your club.</Text>
      <View style={{ backgroundColor: colors.navy, borderRadius: 16, padding: 16, gap: 10 }}>
        <Text style={{ color: colors.gold, fontWeight: "800", letterSpacing: 0.4 }}>CLUB</Text>
        {club.data ? (
          <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
            <Crest uri={club.data.logo_url} name={club.data.name} size={48} />
            <View style={{ flex: 1 }}>
              <Text style={{ color: colors.white, fontSize: 20, fontWeight: "800" }}>{club.data.name}</Text>
              <Text style={{ color: "rgba(255,255,255,0.75)" }}>{club.data.summary}</Text>
            </View>
          </View>
        ) : null}
        <View style={{ flexDirection: "row", gap: 8 }}>
          <View style={{ flex: 1 }}>
            <OutlineButton label="Clear club" onPress={() => setClub(null)} />
          </View>
        </View>
        <TextInput
          value={clubDraft}
          onChangeText={changeClubDraft}
          onFocus={releaseClubSearch}
          placeholder="Search clubs"
          placeholderTextColor={colors.secondary}
          autoCapitalize="none"
          autoCorrect={false}
          spellCheck={false}
          style={inputStyle}
        />
        {clubResultsOpen ? (
          clubCatalog.isError ? (
            <Text style={{ color: colors.gold, fontWeight: "700" }}>{requestErrorText(clubCatalog.error)}</Text>
          ) : clubQueryText.length > 0 && clubCatalog.isSuccess && clubRows.length === 0 ? (
            <Text style={{ color: colors.white, fontWeight: "700" }}>No clubs found</Text>
          ) : (
            <ScrollView
              style={{ maxHeight: 8 * 44 + 7 * 10 }}
              keyboardShouldPersistTaps="always"
              keyboardDismissMode="none"
              nestedScrollEnabled
            >
              <View style={{ gap: 10 }}>
                {clubRows.slice(0, CLUB_SEARCH_LIMIT).map((item) => {
                  function chooseThisClub() {
                    Keyboard.dismiss();
                    setClub(String(item.id));
                    setClubDraft("");
                  }
                  return (
                    <Hit
                      key={String(item.id)}
                      label={`Choose ${item.name}`}
                      pressRetentionOffset={48}
                      onTouchStart={(event) => {
                        clubPressHeld.current = true;
                        clubListDragged.current = false;
                        clubTouch.current = { x: event.nativeEvent.pageX, y: event.nativeEvent.pageY };
                      }}
                      onTouchMove={(event) => {
                        const dx = Math.abs(event.nativeEvent.pageX - clubTouch.current.x);
                        const dy = Math.abs(event.nativeEvent.pageY - clubTouch.current.y);
                        if (dx > 8 || dy > 8) clubListDragged.current = true;
                      }}
                      onPressIn={() => {
                        clubPressHeld.current = true;
                      }}
                      onPressOut={() => {
                        clubPressHeld.current = false;
                        const dragged = clubListDragged.current;
                        // A nested scroller or a search refresh can cancel finger-up.
                        // If the finger never dragged, still choose this club.
                        requestAnimationFrame(() => {
                          if (dragged || clubListDragged.current) return;
                          chooseThisClub();
                        });
                      }}
                      onPress={chooseThisClub}
                      style={{ flexDirection: "row", alignItems: "center", gap: 10 }}
                    >
                      <Crest uri={item.logo_url} name={item.name} size={32} />
                      <View style={{ flex: 1 }}>
                        <Text style={{ color: colors.white, fontWeight: "700" }}>{item.name}</Text>
                        {clubQueryText.length > 0 ? <Text style={{ color: colors.gold }}>{item.league}</Text> : null}
                      </View>
                      <Text style={{ color: colors.gold }}>{teamCountLabel(item.team_count)}</Text>
                    </Hit>
                  );
                })}
              </View>
            </ScrollView>
          )
        ) : null}
      </View>

      {club.data ? (
        <View style={{ gap: 8 }}>
          <Text style={{ color: colors.ink, fontWeight: "800" }}>Teams in this club</Text>
          <Text style={{ color: colors.secondary }}>2. Select your favorite teams.</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
            {club.data.squads.map((squad) => {
              const selected = teamIds.includes(squad.id);
              return (
                <Chip
                  key={squad.id}
                  selected={selected}
                  label={squadButtonLabel(squad)}
                  onPress={() => (selected ? removeTeam(squad.id) : addTeam(squad.id))}
                />
              );
            })}
          </View>
        </View>
      ) : null}
    </View>
  );
}

const inputStyle = {
  minHeight: 44,
  borderRadius: 12,
  backgroundColor: colors.bone,
  paddingHorizontal: 12,
  color: colors.ink,
  fontSize: 16,
} as const;
