import { useQuery, useQueryClient } from "@tanstack/react-query";
import FontAwesome from "@expo/vector-icons/FontAwesome";
import { useLocalSearchParams, useRouter, type Href } from "expo-router";
import { useEffect, useRef, useState, type ComponentProps } from "react";
import { RefreshControl, ScrollView, Text, TextInput, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { FieldMap } from "@/components/FieldMap";
import type { MapPoint } from "@/components/fieldMap";
import { TipVotes } from "@/components/TipVotes";
import { Card, Chip, Crest, GoldButton, Hit, Loading, Notice, PreferencesButton } from "@/components/ui";
import { ApiError, fetchClubLocations, fetchClubMap, fetchClubs, postVote } from "@/lib/api";
import { placePath, signInPath } from "@/lib/finishSignIn";
import { formatKickoff } from "@/lib/format";
import { openMaps } from "@/lib/maps";
import { categoryLabel, countLabel, scoreText, sortTips } from "@/lib/placeCopy";
import { useAccount } from "@/store/account";
import { useFavorites } from "@/store/favorites";
import { colors } from "@/theme";
import type { ClubLocationTip, ClubLocations, LocationAggregate, TipCategory, TipVote } from "@/lib/types";

const TIP_COUNTS: { category: TipCategory; label: string; icon: ComponentProps<typeof FontAwesome>["name"] }[] = [
  { category: "HOTEL", label: "Hotels", icon: "bed" },
  { category: "RESTAURANT", label: "Restaurants", icon: "cutlery" },
  { category: "COFFEE_GAP", label: "Hangouts", icon: "coffee" },
  { category: "ACTIVITY", label: "Activities", icon: "ticket" },
  { category: "SIDELINE_TIP", label: "Parking", icon: "car" },
];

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

export default function PlacesScreen() {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const favoriteClubId = useFavorites((state) => state.favoriteClubId);
  const token = useAccount((state) => state.token);
  const params = useLocalSearchParams<{ club?: string }>();
  const requested = Array.isArray(params.club) ? params.club[0] : params.club;
  const [picked, setPicked] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  useEffect(() => {
    if (requested?.trim()) setPicked(requested.trim());
  }, [requested]);
  const clubId = picked ?? favoriteClubId;
  const query = draft.trim();
  const search = useQuery({
    queryKey: ["clubs", "places", query],
    queryFn: () => fetchClubs(query),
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
  const [addingTip, setAddingTip] = useState(false);
  const tipSerial = useRef(0);
  const client = useQueryClient();
  const mapHeight = Math.max(240, Math.round(useWindowDimensions().height * 0.4));
  const pins: MapPoint[] = (clubMap.data?.fields ?? [])
    .filter((field) => field.latitude != null && field.longitude != null)
    .map((field) => ({
      id: field.venue_key,
      latitude: field.latitude as number,
      longitude: field.longitude as number,
      label: field.venue_name,
      kind: "field" as const,
    }));

  return (
    <ScrollView
      style={{ flex: 1, backgroundColor: colors.bone }}
      contentContainerStyle={{ paddingBottom: 32 }}
      refreshControl={<RefreshControl refreshing={locations.isRefetching} tintColor={colors.navy} onRefresh={() => void locations.refetch()} />}
    >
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
          <View style={{ gap: 4 }}>
            {search.isPending ? <Text style={{ color: colors.secondary }}>Searching clubs…</Text> : null}
            {search.isError ? <Text style={{ color: colors.loss, fontWeight: "700" }}>Club search failed.</Text> : null}
            {!search.isPending && !search.isError && (search.data ?? []).length === 0 ? <Text style={{ color: colors.secondary }}>No clubs match.</Text> : null}
            {(search.data ?? []).slice(0, 8).map((item) => (
              <Hit
                key={String(item.id)}
                label={item.name}
                onPress={() => {
                  setPicked(String(item.id));
                  setDraft("");
                }}
                style={{ flexDirection: "row", alignItems: "center", gap: 8 }}
              >
                <Crest uri={item.logo_url} name={item.name} size={28} />
                <Text style={{ color: colors.ink, fontWeight: "700", flex: 1 }}>{item.name}</Text>
              </Hit>
            ))}
          </View>
        ) : null}

        {!clubId ? <Notice title="Pick a club" body="Search for a club to see its fields. A favorite club opens here next time." /> : null}
        {clubId && locations.isPending ? <Loading label="Loading fields" /> : null}
        {locations.isError && !locations.data ? <Notice title="Fields unavailable" body="Could not load this club's fields." action="Try again" onAction={() => void locations.refetch()} /> : null}
        {locations.data ? (
          <View style={{ gap: 10 }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
              <Crest uri={locations.data.logo_url} name={locations.data.club_name} size={36} />
              <Text style={{ color: colors.ink, fontSize: 20, fontWeight: "800", flex: 1 }}>{locations.data.club_name}</Text>
            </View>
            <ClubRatings scores={locations.data.aggregate} tips={locations.data.tips} />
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
                      router.push(fieldPath(locations.data!, field, { tip: true, draft: tipSerial.current }) as Href);
                    }}
                  >
                    <Text style={{ color: colors.navy, fontWeight: "700" }}>{field.venue_name}</Text>
                  </Hit>
                ))}
              </View>
            ) : null}
            <FieldMap
              points={pins}
              focusId={null}
              onSelect={(id) => {
                const field = locations.data?.fields.find((item) => item.venue_key === id);
                if (!field || !locations.data) return;
                router.push(fieldPath(locations.data, field) as Href);
              }}
              height={mapHeight}
            />
            <Text style={{ color: colors.secondary, lineHeight: 20 }}>Pins are saved lookups, not verified locations. Map data © OpenStreetMap.</Text>
            {locations.data.fields.length === 0 ? <Text style={{ color: colors.secondary }}>No fields are stored for this club yet.</Text> : null}
            {locations.data.fields.map((field) => (
              <Card key={field.venue_key}>
                <View style={{ flexDirection: "row", alignItems: "flex-start", gap: 8 }}>
                  <Hit
                    label={field.venue_name}
                    onPress={() => router.push(fieldPath(locations.data!, field) as Href)}
                    style={{ flex: 1 }}
                  >
                    <Text style={{ color: colors.navy, fontSize: 18, fontWeight: "800" }}>{field.venue_name}</Text>
                    <Text style={{ color: colors.secondary, marginTop: 4 }}>{field.city}, {field.state}</Text>
                    <Text style={{ color: colors.ink, marginTop: 6, fontWeight: "700" }}>
                      {field.overall == null ? "No ratings yet" : `${scoreText(field.overall)} overall`}
                      {` · ${countLabel(field.ratings_count, "rating", "ratings")}`}
                    </Text>
                    <Text style={{ color: colors.secondary, marginTop: 2 }}>{tipCountLine(locations.data.tips, field.venue_key)}</Text>
                    {tipLines(locations.data.tips, field.venue_key).map((line) => (
                      <Text key={line} style={{ color: colors.ink, marginTop: 4 }} numberOfLines={1}>{line}</Text>
                    ))}
                  </Hit>
                  <Hit
                    label={`Directions to ${field.venue_name}`}
                    onPress={() => openMaps({ name: field.venue_name, city: field.city, state: field.state })}
                  >
                    <FontAwesome name="map-marker" size={22} color={colors.navy} />
                  </Hit>
                </View>
              </Card>
            ))}
            {locations.data.fields.length > 0 ? (
              <ClubThings
                key={String(clubId)}
                tips={locations.data.tips}
                onOpenField={(tip) => router.push(fieldPath(locations.data!, { venue_key: tip.venue_key, venue_name: tip.venue_name, city: "", state: "" }) as Href)}
                onVote={(tip, choice) => voteTip(client, token, clubId, locations.data, tip, choice, router)}
              />
            ) : null}
          </View>
        ) : null}
      </View>
    </ScrollView>
  );
}

function tipCountLine(tips: ClubLocationTip[], venueKey: string): string {
  const rows = tips.filter((tip) => tip.venue_key === venueKey);
  const count = (category: TipCategory) => rows.filter((tip) => tip.category === category).length;
  return `Hotels ${count("HOTEL")} · Food ${count("RESTAURANT")} · Hangouts ${count("COFFEE_GAP")} · Parking ${count("SIDELINE_TIP")}`;
}

function tipLines(tips: ClubLocationTip[], venueKey: string): string[] {
  return sortTips(tips.filter((tip) => tip.venue_key === venueKey)).slice(0, 2).map((tip) => tip.title);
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

function ClubRatings({ scores, tips }: { scores: LocationAggregate; tips: ClubLocationTip[] }) {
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
        {TIP_COUNTS.map((item) => {
          const count = tips.filter((tip) => tip.category === item.category).length;
          return (
            <View key={item.category} accessibilityLabel={`${count} ${item.label}`} style={{ minWidth: 72, flexShrink: 0, alignItems: "center" }}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 4 }}>
                <FontAwesome name={item.icon} size={16} color={colors.navy} />
                <Text style={{ color: colors.navy, fontSize: 22, fontWeight: "800" }}>{count}</Text>
              </View>
              <Text style={{ color: colors.ink, marginTop: 2, textAlign: "center" }}>{item.label}</Text>
            </View>
          );
        })}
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
      <Text style={{ color: colors.secondary, marginTop: 8 }}>
        {tip.author_name} · {posted}
      </Text>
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
