import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import FontAwesome from "@expo/vector-icons/FontAwesome";
import { useLocalSearchParams, useRouter, type Href } from "expo-router";
import { useEffect, useMemo, useRef, useState } from "react";
import { RefreshControl, ScrollView, Text, TextInput, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { FieldMap } from "@/components/FieldMap";
import type { MapPoint } from "@/components/fieldMap";
import { TipVotes } from "@/components/TipVotes";
import { Card, Chip, Crest, GoldButton, Hit, Loading, Notice, PreferencesButton, Segmented } from "@/components/ui";
import { ApiError, fetchClubChoices, fetchClubLocations, fetchClubMap, fetchLocationDetail, postVote } from "@/lib/api";
import { placePath, signInPath } from "@/lib/finishSignIn";
import { formatKickoff } from "@/lib/format";
import { categoryLabel, countLabel, scoreText, sortTips } from "@/lib/placeCopy";
import { groupPlaceFields, nextGameForGroup } from "@/lib/placeFields";
import { useAccount } from "@/store/account";
import { useFavorites } from "@/store/favorites";
import { colors } from "@/theme";
import type { ClubLocationTip, ClubLocations, LocationAggregate, LocationGame, TipCategory, TipVote } from "@/lib/types";

const TIP_FILTERS: { id: "all" | TipCategory; label: string }[] = [
  { id: "all", label: "All" },
  { id: "HOTEL", label: "Hotel" },
  { id: "RESTAURANT", label: "Food" },
  { id: "COFFEE_GAP", label: "Hangout" },
  { id: "ACTIVITY", label: "Activity" },
  { id: "SIDELINE_TIP", label: "Parking" },
];

const CLUB_SCORES: { key: keyof LocationAggregate; label: string }[] = [
  { key: "field_quality", label: "Field quality" },
  { key: "referees", label: "Referees" },
  { key: "parent_vibe", label: "Parent vibe" },
  { key: "parking_access", label: "Parking" },
  { key: "amenities", label: "Amenities" },
];

const PLACE_TABS = [
  { value: "maps", label: "Maps" },
  { value: "fields", label: "Fields" },
  { value: "tips", label: "Tips" },
  { value: "ratings", label: "Ratings" },
] as const;

type PlaceTab = (typeof PLACE_TABS)[number]["value"];

function onTab(section: PlaceTab, tab: PlaceTab): boolean {
  return section === tab;
}

function one(value: string | string[] | undefined): string | undefined {
  const raw = Array.isArray(value) ? value[0] : value;
  const text = raw?.trim();
  return text || undefined;
}

export default function PlacesScreen() {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const favoriteClubId = useFavorites((state) => state.favoriteClubId);
  const token = useAccount((state) => state.token);
  const params = useLocalSearchParams<{ club?: string; open?: string }>();
  const requested = one(params.club);
  const opened = one(params.open);
  const [picked, setPicked] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [section, setSection] = useState<PlaceTab>("maps");
  const [addingTip, setAddingTip] = useState(false);
  const [bodyHeight, setBodyHeight] = useState(0);
  const tipSerial = useRef(0);
  useEffect(() => {
    if (!requested) return;
    setPicked(requested);
  }, [requested]);
  useEffect(() => {
    if (!opened) return;
    setSection("maps");
    setAddingTip(false);
  }, [opened]);
  const clubId = picked ?? favoriteClubId;
  const query = draft.trim();
  const search = useQuery({
    queryKey: ["clubs", "places", query],
    queryFn: () => fetchClubChoices(query),
    enabled: query.length >= 2,
  });
  const locations = useQuery({
    queryKey: ["locations", "club", clubId, Boolean(token)],
    queryFn: () => fetchClubLocations(clubId!, token),
    enabled: Boolean(clubId),
  });
  const clubMap = useQuery({
    queryKey: ["locations", "map", "club", clubId],
    queryFn: () => fetchClubMap(clubId!),
    enabled: Boolean(clubId),
  });
  const sessionToken = token && token !== "preview" ? token : null;
  const fields = useMemo(() => locations.data?.fields ?? [], [locations.data]);
  const groupedFields = useMemo(() => groupPlaceFields(fields), [fields]);
  const fieldDetails = useQueries({
    queries: fields.map((field) => ({
      queryKey: ["locations", "detail", field.venue_key, "", "", "", Boolean(token)] as const,
      queryFn: () => fetchLocationDetail({ venueKey: field.venue_key }, sessionToken),
      enabled: onTab(section, "fields") && field.upcoming_games > 0,
      staleTime: 60_000,
    })),
  });
  const client = useQueryClient();
  const mapHeight = Math.max(160, bodyHeight - 120);
  const pins: MapPoint[] = (clubMap.data?.fields ?? [])
    .filter((field) => field.latitude != null && field.longitude != null)
    .map((field) => ({
      id: field.venue_key,
      latitude: field.latitude as number,
      longitude: field.longitude as number,
      label: field.venue_name,
      kind: "field" as const,
    }));
  const refresh = (
    <RefreshControl
      refreshing={locations.isRefetching}
      tintColor={colors.navy}
      onRefresh={() => {
        void locations.refetch();
        void clubMap.refetch();
      }}
    />
  );

  function chooseClub(id: string) {
    setPicked(id);
    setDraft("");
    setSection("maps");
    setAddingTip(false);
  }

  function openField(field: { venue_key: string; venue_name: string; city: string; state: string }, extra?: { tip?: boolean; draft?: number }) {
    if (!locations.data) return;
    router.push(fieldPath(locations.data, field, extra) as Href);
  }

  return (
    <View style={{ flex: 1, backgroundColor: colors.bone }}>
      <View style={{ paddingTop: insets.top + 12, paddingHorizontal: 20, gap: 12 }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <Text style={{ color: colors.navy, fontSize: 28, fontWeight: "800", flex: 1 }}>Places</Text>
          <PreferencesButton color={colors.navy} />
        </View>
        <TextInput
          value={draft}
          onChangeText={setDraft}
          placeholder="Search clubs"
          placeholderTextColor={colors.secondary}
          autoCapitalize="words"
          autoCorrect={false}
          style={{ minHeight: 44, borderRadius: 12, backgroundColor: colors.white, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 12, color: colors.ink }}
        />
        {query.length >= 2 ? (
          <ScrollView style={{ maxHeight: 200 }} keyboardShouldPersistTaps="handled" nestedScrollEnabled>
            <View style={{ gap: 4 }}>
              {search.isPending ? <Text style={{ color: colors.secondary }}>Searching clubs…</Text> : null}
              {search.isError ? <Text style={{ color: colors.loss, fontWeight: "700" }}>Club search failed.</Text> : null}
              {!search.isPending && !search.isError && (search.data ?? []).length === 0 ? <Text style={{ color: colors.secondary }}>No clubs match.</Text> : null}
              {(search.data ?? []).slice(0, 8).map((item) => (
                <Hit
                  key={String(item.id)}
                  label={item.name}
                  onPress={() => chooseClub(String(item.id))}
                  style={{ flexDirection: "row", alignItems: "center", gap: 8 }}
                >
                  <Crest uri={item.logo_url} name={item.name} size={28} />
                  <View style={{ flex: 1 }}>
                    <Text style={{ color: colors.ink, fontWeight: "700" }}>{item.name}</Text>
                    <Text style={{ color: colors.secondary }}>{item.league}</Text>
                  </View>
                </Hit>
              ))}
            </View>
          </ScrollView>
        ) : null}
        {locations.data ? (
          <View style={{ gap: 12 }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
              <Crest uri={locations.data.logo_url} name={locations.data.club_name} size={36} />
              <Text style={{ color: colors.ink, fontSize: 20, fontWeight: "800", flex: 1 }}>{locations.data.club_name}</Text>
            </View>
            <Segmented value={section} onChange={setSection} idleColor={colors.secondary} options={[...PLACE_TABS]} />
          </View>
        ) : null}
      </View>

      <View style={{ flex: 1 }} onLayout={(event) => setBodyHeight(event.nativeEvent.layout.height)}>
        {!clubId ? (
          <View style={{ padding: 20 }}>
            <Notice title="Pick a club" body="Search for a club to see its fields. A favorite club opens here next time." />
          </View>
        ) : null}
        {clubId && locations.isPending ? <Loading label="Loading fields" /> : null}
        {locations.isError && !locations.data ? (
          <View style={{ padding: 20 }}>
            <Notice title="Fields unavailable" body="Could not load this club's fields." action="Try again" onAction={() => void locations.refetch()} />
          </View>
        ) : null}
        {locations.data && section === "maps" ? (
          <View style={{ flex: 1, paddingHorizontal: 20, paddingTop: 12, paddingBottom: 12 }}>
            <FieldMap
              points={pins}
              focusId={null}
              onSelect={(id) => {
                const field = locations.data?.fields.find((item) => item.venue_key === id);
                if (!field) return;
                openField(field);
              }}
              height={mapHeight}
            />
            <Text style={{ color: colors.secondary, lineHeight: 20, marginTop: 8 }}>Pins are saved lookups, not verified locations. Map data © OpenStreetMap.</Text>
            {locations.data.fields.length === 0 ? <Text style={{ color: colors.secondary, marginTop: 8 }}>No fields are stored for this club yet.</Text> : null}
          </View>
        ) : null}
        {locations.data && section === "fields" ? (
          <ScrollView style={{ flex: 1 }} contentContainerStyle={{ paddingHorizontal: 20, paddingTop: 12, paddingBottom: 32, gap: 10 }} refreshControl={refresh}>
            {locations.data.fields.length === 0 ? <Text style={{ color: colors.secondary }}>No fields are stored for this club yet.</Text> : null}
            {groupedFields.map((group) => {
              const next = nextGameForGroup(group, (key) => {
                const index = fields.findIndex((field) => field.venue_key === key);
                return index < 0 ? undefined : fieldDetails[index]?.data?.upcoming[0];
              });
              return (
                <Card key={group.key}>
                  <Hit label={group.label} onPress={() => openField(group.field)}>
                    <Text style={{ color: colors.navy, fontSize: 18, fontWeight: "800" }}>{group.label}</Text>
                    {next ? <Text style={{ color: colors.secondary, marginTop: 4 }}>{`Next game · ${nextGameLine(next)}`}</Text> : null}
                  </Hit>
                </Card>
              );
            })}
          </ScrollView>
        ) : null}
        {locations.data && section === "tips" ? (
          <ScrollView style={{ flex: 1 }} contentContainerStyle={{ paddingHorizontal: 20, paddingTop: 12, paddingBottom: 32, gap: 10 }} refreshControl={refresh}>
            <View style={{ flexDirection: "row", justifyContent: "flex-end" }}>
              <GoldButton
                label="Add a Family Tip"
                onPress={() => {
                  if (!token) {
                    router.push(signInPath(`/places?club=${encodeURIComponent(clubId!)}`) as Href);
                    return;
                  }
                  setAddingTip((current) => !current);
                }}
              />
            </View>
            {addingTip && token ? (
              <View style={{ gap: 6 }}>
                <Text style={{ color: colors.secondary }}>Choose a field for the tip.</Text>
                {locations.data.fields.map((field) => (
                  <Hit
                    key={`tip-${field.venue_key}`}
                    label={`Add a tip at ${field.venue_name}`}
                    onPress={() => {
                      setAddingTip(false);
                      tipSerial.current += 1;
                      openField(field, { tip: true, draft: tipSerial.current });
                    }}
                  >
                    <Text style={{ color: colors.navy, fontWeight: "700" }}>{field.venue_name}</Text>
                  </Hit>
                ))}
              </View>
            ) : null}
            <ClubThings
              key={String(clubId)}
              tips={locations.data.tips}
              onOpenField={(tip) => openField({ venue_key: tip.venue_key, venue_name: tip.venue_name, city: "", state: "" })}
              onVote={(tip, choice) => voteTip(client, token, clubId, locations.data, tip, choice, router)}
            />
          </ScrollView>
        ) : null}
        {locations.data && section === "ratings" ? (
          <ScrollView style={{ flex: 1 }} contentContainerStyle={{ paddingHorizontal: 20, paddingTop: 12, paddingBottom: 32 }} refreshControl={refresh}>
            <ClubRatings
              scores={locations.data.aggregate}
              onAdd={() => {
                if (!token || token === "preview" || !clubId) {
                  router.push(signInPath(`/places?club=${encodeURIComponent(clubId ?? "")}`) as Href);
                  return;
                }
                router.push(`/rating?club=${encodeURIComponent(clubId)}` as Href);
              }}
            />
          </ScrollView>
        ) : null}
      </View>
    </View>
  );
}

function nextGameLine(game: LocationGame): string {
  const when = formatKickoff(game.starts_at);
  const whenText = [when.day, when.clock].filter(Boolean).join(" · ");
  const match = `${game.home_team} vs ${game.away_team}`;
  const pitch = game.field_name ? ` · ${game.field_name}` : "";
  return whenText ? `${whenText} · ${match}${pitch}` : `${match}${pitch}`;
}

function fieldPath(
  directory: ClubLocations,
  field: { venue_key: string; venue_name: string; city: string; state: string },
  extra?: { tip?: boolean; draft?: number },
): string {
  return placePath({
    venueKey: field.venue_key,
    venueName: field.venue_name,
    city: field.city,
    state: field.state,
    tip: extra?.tip,
    draft: extra?.draft,
    clubName: directory.club_name,
    logoUrl: directory.logo_url,
  });
}

async function voteTip(
  client: ReturnType<typeof useQueryClient>,
  token: string | null,
  clubId: string | null,
  directory: ClubLocations | undefined,
  tip: ClubLocationTip,
  choice: TipVote,
  router: ReturnType<typeof useRouter>,
): Promise<string | null> {
  if (!token || token === "preview" || !clubId) {
    router.push(signInPath(`/places?club=${encodeURIComponent(clubId ?? "")}`) as Href);
    return null;
  }
  try {
    const updated = await postVote(token, tip.id, choice);
    client.setQueryData<ClubLocations>(["locations", "club", clubId, true], (current) => {
      const source = current ?? directory;
      if (!source) return current;
      return {
        ...source,
        tips: source.tips.map((item) => (item.id === tip.id ? { ...item, ...updated, venue_name: item.venue_name } : item)),
      };
    });
    return null;
  } catch (error) {
    return error instanceof ApiError ? error.message : "Could not save that vote.";
  }
}

function ClubRatings({ scores, onAdd }: { scores: LocationAggregate; onAdd: () => void }) {
  const line = scores.ratings_count === 0 || scores.overall == null
    ? "No ratings yet"
    : `${scoreText(scores.overall)} overall · ${countLabel(scores.ratings_count, "rating", "ratings")}`;
  return (
    <View accessibilityLabel="Club Ratings" style={{ alignItems: "center", gap: 8, paddingVertical: 4 }}>
      <Text style={{ color: colors.navy, fontSize: 16, fontWeight: "800" }}>Club Ratings</Text>
      <Text style={{ color: colors.secondary }}>{line}</Text>
      <View style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: "center", alignItems: "flex-start", gap: 16 }}>
        {CLUB_SCORES.map((item) => {
          const value = scores[item.key];
          const rated = typeof value === "number";
          return (
            <View key={item.key} style={{ minWidth: 104, flexShrink: 0, alignItems: "center" }}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 4 }}>
                <Text style={{ color: colors.navy, fontSize: 22, fontWeight: "800" }}>{scoreText(rated ? value : null)}</Text>
                <FontAwesome name="star" size={14} color={rated ? colors.gold : colors.line} />
              </View>
              <Text style={{ color: colors.ink, marginTop: 2, textAlign: "center" }}>{item.label}</Text>
            </View>
          );
        })}
      </View>
      <View style={{ alignSelf: "stretch", flexDirection: "row", justifyContent: "flex-end" }}>
        <GoldButton label="Add a rating" onPress={onAdd} />
      </View>
    </View>
  );
}

function ClubThings({
  tips,
  onOpenField,
  onVote,
}: {
  tips: ClubLocationTip[];
  onOpenField: (tip: ClubLocationTip) => void;
  onVote: (tip: ClubLocationTip, choice: TipVote) => Promise<string | null>;
}) {
  const [filter, setFilter] = useState<(typeof TIP_FILTERS)[number]["id"]>("all");
  const [pending, setPending] = useState<number | null>(null);
  const [voteError, setVoteError] = useState<string | null>(null);
  const rows = sortTips(filter === "all" ? tips : tips.filter((tip) => tip.category === filter));
  const filterLabel = TIP_FILTERS.find((item) => item.id === filter)?.label ?? "All";
  return (
    <View accessibilityLabel="Family tips" style={{ gap: 10, marginTop: 8 }}>
      <Text style={{ color: colors.navy, fontSize: 18, fontWeight: "800" }}>Family tips</Text>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
        {TIP_FILTERS.map((item) => (
          <Chip key={item.id} label={item.label} selected={filter === item.id} onPress={() => setFilter(item.id)} />
        ))}
      </View>
      <Text style={{ color: colors.secondary, lineHeight: 20 }}>
        Tips from all of these fields, since the fields are near each other. Highest score first.
      </Text>
      {rows.length === 0 ? (
        <Text style={{ color: colors.secondary }}>
          {filter === "all" ? "No family tips for these fields yet." : `No ${filterLabel.toLowerCase()} tips for these fields yet.`}
        </Text>
      ) : (
        rows.map((tip) => (
          <ClubTip
            key={tip.id}
            tip={tip}
            pending={pending === tip.id}
            onOpen={() => onOpenField(tip)}
            onVote={async (choice) => {
              setVoteError(null);
              setPending(tip.id);
              const message = await onVote(tip, choice);
              setPending((current) => (current === tip.id ? null : current));
              if (message) setVoteError(message);
            }}
          />
        ))
      )}
      {voteError ? <Text style={{ color: colors.ink }}>{voteError}</Text> : null}
    </View>
  );
}

function ClubTip({
  tip,
  pending,
  onOpen,
  onVote,
}: {
  tip: ClubLocationTip;
  pending: boolean;
  onOpen: () => void;
  onVote: (choice: TipVote) => void;
}) {
  const posted = formatKickoff(tip.created_at).day;
  return (
    <Card>
      <View style={{ flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
        <View style={{ flex: 1, gap: 4 }}>
          <Text style={{ color: colors.navy, fontSize: 16, fontWeight: "800" }}>{tip.title}</Text>
          <Stars value={tip.rating} />
        </View>
        <Hit label={tip.venue_name} onPress={onOpen}>
          <Text style={{ color: colors.navy, fontWeight: "700" }}>{tip.venue_name}</Text>
        </Hit>
      </View>
      <Text style={{ color: colors.secondary, marginTop: 8, fontSize: 11, fontWeight: "700", letterSpacing: 0.4 }}>{categoryLabel(tip.category).toUpperCase()}</Text>
      {tip.tags.length > 0 ? <Text style={{ color: colors.secondary, marginTop: 6 }}>{tip.tags.join(" · ")}</Text> : null}
      {tip.review_text.trim() || tip.edited ? (
        <Text style={{ color: colors.ink, marginTop: 8, lineHeight: 20 }}>
          {tip.review_text.trim()}
          {tip.edited ? `${tip.review_text.trim() ? " · " : ""}Edited` : ""}
        </Text>
      ) : null}
      <Text style={{ color: colors.secondary, marginTop: 8 }}>{posted}</Text>
      <View style={{ marginTop: 8 }}>
        <TipVotes upvotes={tip.upvotes} downvotes={tip.downvotes} mine={tip.my_vote} pending={pending} onVote={onVote} />
      </View>
    </Card>
  );
}

function Stars({ value }: { value: number }) {
  return (
    <View accessibilityLabel={`${value} out of 5`} style={{ flexDirection: "row", gap: 2 }}>
      {[0, 1, 2, 3, 4].map((index) => (
        <FontAwesome key={index} name="star" size={14} color={index < value ? colors.gold : colors.line} />
      ))}
    </View>
  );
}
