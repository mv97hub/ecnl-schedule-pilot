import { useQuery, useQueryClient } from "@tanstack/react-query";
import FontAwesome from "@expo/vector-icons/FontAwesome";
import { StatusBar } from "expo-status-bar";
import { useRouter, type Href } from "expo-router";
import { Component, useEffect, useRef, useState, type ComponentProps, type ReactNode } from "react";
import { Modal, Pressable, ScrollView, Text, TextInput, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { CommentGuidance, TIP_PLACEHOLDER, TermsAgreement } from "@/components/CommentNotice";
import { FieldMap } from "@/components/FieldMap";
import type { MapPoint } from "@/components/fieldMap";
import { TipCounts } from "@/components/TipCounts";
import { TipVotes } from "@/components/TipVotes";
import { Card, Chip, GoldButton, Hit, Loading, NavyHeader, Notice, OutlineButton, Segmented } from "@/components/ui";
import { ApiError, acceptTerms, fetchAuthMe, fetchClubLocations, fetchFieldMap, fetchLocationDetail, fetchPlaceSuggestions, flagRecommendation, postRating, postRecommendation, postVote } from "@/lib/api";
import { FIELD_LOAD_LIMIT_MS, fieldLoadPhase, normalizeFieldDetail, withDeadline } from "@/lib/fieldDetail";
import { formatKickoff } from "@/lib/format";
import { placePath, signInPath } from "@/lib/finishSignIn";
import { openMaps } from "@/lib/maps";
import { SCORE_ROWS, TIP_CATEGORIES, TIP_TAGS, categoryLabel, countLabel, scoreText, sortTips, tipNoteOptional, type ScoreKey } from "@/lib/placeCopy";
import { tipCounts } from "@/lib/tipCounts";
import { useAccount } from "@/store/account";
import { useFavorites } from "@/store/favorites";
import { colors } from "@/theme";
import type { LocationDetail, LocationGame, LocationTip, PlaceSuggestion, TipCategory, TipVote } from "@/lib/types";

const SEARCHABLE = new Set<TipCategory>(["HOTEL", "RESTAURANT", "COFFEE_GAP"]);

function markerKind(category: string): MapPoint["kind"] {
  if (category === "HOTEL") return "stay";
  if (category === "RESTAURANT") return "eat";
  return "do";
}

const EMPTY: Record<ScoreKey, number> = {
  field_quality: 0,
  referees: 0,
  parent_vibe: 0,
  parking_access: 0,
  amenities: 0,
};

const FIELD_TABS = [
  { value: "map", label: "Map" },
  { value: "tips", label: "Tips" },
  { value: "ratings", label: "Ratings" },
] as const;

type FieldTab = (typeof FIELD_TABS)[number]["value"];

/** A map crash must not keep the last frame, which is the loading spinner. */
class FieldMapBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  render() {
    if (this.state.failed) return <Text style={{ color: colors.secondary }}>No map point for this field yet.</Text>;
    return this.props.children;
  }
}

function openedFieldTab(value: string | undefined): FieldTab {
  if (value === "tips" || value === "ratings") return value;
  return "map";
}

function FieldHeader({ club, logo }: { club?: string; logo?: string | null }) {
  const router = useRouter();
  return (
    <NavyHeader
      title={club ?? ""}
      logoName={club || null}
      logoUri={logo}
      leading={
        <Hit
          label="Back"
          onPress={() => {
            if (router.canGoBack()) router.back();
            else router.replace("/(tabs)/places" as Href);
          }}
          style={{ flexShrink: 0, flexDirection: "row", alignItems: "center", gap: 4 }}
        >
          <FontAwesome name="chevron-left" size={18} color={colors.white} />
          <Text style={{ color: colors.white, fontSize: 17, fontWeight: "600" }}>Back</Text>
        </Hit>
      }
    />
  );
}

export function PlaceDetail({
  venueKey,
  venueName,
  city,
  state,
  startTip = false,
  tipDraft,
  clubName,
  logoUrl,
  initialTab,
}: {
  venueKey?: string;
  venueName?: string;
  city?: string;
  state?: string;
  startTip?: boolean;
  tipDraft?: string;
  clubName?: string;
  logoUrl?: string;
  initialTab?: string;
}) {
  const token = useAccount((state) => state.token);
  const signedIn = Boolean(token);
  const sessionToken = token && token !== "preview" ? token : null;
  const router = useRouter();
  const client = useQueryClient();
  const queryKey = ["locations", "detail", venueKey ?? "", venueName ?? "", city ?? "", state ?? "", signedIn] as const;
  const canRequest = Boolean(venueKey || (venueName && city && state));
  const detail = useQuery({
    queryKey,
    queryFn: () => withDeadline(fetchLocationDetail({ venueKey, venueName, city, state }, sessionToken), FIELD_LOAD_LIMIT_MS),
    enabled: canRequest,
  });
  const [scores, setScores] = useState<Record<ScoreKey, number>>(EMPTY);
  const [ratingError, setRatingError] = useState<string | null>(null);
  const [ratingMessage, setRatingMessage] = useState<string | null>(null);
  const [savingRating, setSavingRating] = useState(false);
  const [tipError, setTipError] = useState<string | null>(null);
  const [savingTip, setSavingTip] = useState(false);
  const [tipOpen, setTipOpen] = useState(false);
  const [section, setSection] = useState<FieldTab>(openedFieldTab(initialTab));
  const [draftId, setDraftId] = useState(0);
  const [agreed, setAgreed] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState<boolean | null>(null);
  const [pendingVote, setPendingVote] = useState<number | null>(null);
  const seenRouteDraft = useRef<string | null>(null);
  const favoriteClubId = useFavorites((state) => state.favoriteClubId);
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingSave = useRef(false);
  const scoresRef = useRef(scores);
  scoresRef.current = scores;
  const mapHeight = Math.max(220, Math.round(useWindowDimensions().height * 0.34));
  const placeKey = detail.data?.venue_key ?? venueKey ?? "";
  const fieldMap = useQuery({
    queryKey: ["locations", "map", "field", placeKey],
    queryFn: () => fetchFieldMap(placeKey),
    enabled: Boolean(placeKey),
  });

  useEffect(() => {
    return () => {
      if (saveTimer.current) clearTimeout(saveTimer.current);
    };
  }, []);

  useEffect(() => {
    if (!sessionToken) {
      setTermsAccepted(token === "preview" ? false : null);
      return;
    }
    let active = true;
    setTermsAccepted(null);
    fetchAuthMe(sessionToken)
      .then((me) => {
        if (active) setTermsAccepted(me.terms_accepted === true);
      })
      .catch(() => {
        if (active) setTermsAccepted(false);
      });
    return () => {
      active = false;
    };
  }, [sessionToken, token]);

  const termsReady = !signedIn || termsAccepted !== null;
  const needsTerms = signedIn && termsAccepted === false;
  const ownedClub = useQuery({
    queryKey: ["locations", "club", favoriteClubId, "field-owner"],
    queryFn: () => fetchClubLocations(favoriteClubId!, null),
    enabled: !clubName && Boolean(favoriteClubId),
  });

  const savedRating = detail.data?.my_rating;
  const loadedRatingKey = detail.data
    ? [
        detail.data.venue_key,
        savedRating?.updated_at ?? "",
        savedRating?.field_quality ?? "",
        savedRating?.referees ?? "",
        savedRating?.parent_vibe ?? "",
        savedRating?.parking_access ?? "",
        savedRating?.amenities ?? "",
      ].join(":")
    : "";
  useEffect(() => {
    if (!detail.data || !loadedRatingKey) return;
    const mine = detail.data.my_rating;
    const next = mine
      ? {
          field_quality: mine.field_quality,
          referees: mine.referees,
          parent_vibe: mine.parent_vibe,
          parking_access: mine.parking_access,
          amenities: mine.amenities,
        }
      : EMPTY;
    scoresRef.current = next;
    setScores(next);
    // loadedRatingKey already includes the venue and the saved stars, so a later refetch does not wipe a tap.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadedRatingKey]);

  useEffect(() => {
    if (!startTip || !signedIn || !detail.data) return;
    const routeDraft = tipDraft ?? "open";
    if (seenRouteDraft.current === routeDraft) return;
    seenRouteDraft.current = routeDraft;
    setDraftId((current) => current + 1);
    setTipOpen(true);
  }, [startTip, signedIn, detail.data, tipDraft]);

  function chooseSection(next: FieldTab) {
    setSection(next);
    router.setParams({ tab: next });
  }

  function beginTip(place: LocationDetail) {
    if (!signedIn) {
      askSignIn(place);
      return;
    }
    setTipError(null);
    setDraftId((current) => current + 1);
    setTipOpen(true);
  }

  function askSignIn(place: LocationDetail) {
    const next = placePath({ venueKey: place.venue_key, venueName: place.venue_name, city: place.city, state: place.state, tip: tipOpen || startTip });
    router.push(signInPath(next) as Href);
  }

  function chooseScore(place: LocationDetail, key: ScoreKey, value: number) {
    const next = { ...scoresRef.current, [key]: value };
    scoresRef.current = next;
    setScores(next);
    setRatingError(null);
    setRatingMessage(null);
    if (SCORE_ROWS.some(([row]) => next[row] < 1)) {
      pendingSave.current = false;
      return;
    }
    if (needsTerms || termsAccepted !== true) {
      pendingSave.current = !needsTerms;
      return;
    }
    pendingSave.current = false;
    if (saveTimer.current) clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(() => {
      void saveRating(place, next);
    }, 350);
  }

  useEffect(() => {
    if (!pendingSave.current || termsAccepted !== true || !detail.data) return;
    const next = scoresRef.current;
    if (SCORE_ROWS.some(([row]) => next[row] < 1)) return;
    pendingSave.current = false;
    void saveRating(detail.data, next);
  }, [termsAccepted, detail.data]);

  async function saveRating(place: LocationDetail, next: Record<ScoreKey, number> = scoresRef.current) {
    if (!token) return askSignIn(place);
    if (SCORE_ROWS.some(([key]) => next[key] < 1)) {
      setRatingError("Tap 1 to 5 stars on each row.");
      return;
    }
    if (needsTerms && !agreed) {
      setRatingError("Agree to the Terms of Use.");
      return;
    }
    setSavingRating(true);
    setRatingError(null);
    setRatingMessage(null);
    try {
      if (needsTerms) {
        await acceptTerms(token);
        setTermsAccepted(true);
      }
      await postRating(token, {
        venue_name: place.venue_name,
        city: place.city,
        state: place.state,
        ...next,
        surface_vote: null,
        comment: null,
      });
      setRatingMessage("Rating saved.");
      await detail.refetch();
    } catch (error) {
      setRatingError(error instanceof ApiError ? error.message : "Could not save that rating.");
    } finally {
      setSavingRating(false);
    }
  }

  function closeTip() {
    setTipOpen(false);
    setTipError(null);
    // Opened from Places → Tips. Closing the form returns to that tab.
    if (startTip && router.canGoBack()) router.back();
  }

  async function saveTip(place: LocationDetail, draft: TipDraft): Promise<string | null> {
    if (!token) {
      askSignIn(place);
      return "Sign in to add a tip.";
    }
    const placeName = draft.title.trim();
    const noteText = draft.review.trim();
    const noteOptional = tipNoteOptional(draft.category) && placeName.length > 0;
    if (!placeName || draft.stars < 1 || (!noteOptional && !noteText)) {
      return tipNoteOptional(draft.category) ? "Add a place name and stars." : "Add a place name, stars, and a note.";
    }
    if (needsTerms && !agreed) return "Agree to the Terms of Use.";
    setSavingTip(true);
    setTipError(null);
    try {
      if (needsTerms) {
        await acceptTerms(token);
        setTermsAccepted(true);
      }
      const manualAddress = draft.address.trim();
      await postRecommendation(token, {
        venue_name: place.venue_name,
        city: place.city,
        state: place.state,
        category: draft.category,
        title: placeName,
        rating: draft.stars,
        review_text: noteText,
        tags: draft.tags,
        place_id: draft.picked?.place_id ?? null,
        formatted_address: draft.picked?.formatted_address ?? (SEARCHABLE.has(draft.category) && manualAddress ? manualAddress : null),
      });
      setTipOpen(false);
      void client.invalidateQueries({ queryKey: ["locations", "club"] });
      if (startTip && router.canGoBack()) {
        router.back();
        return null;
      }
      await detail.refetch();
      return null;
    } catch (error) {
      return error instanceof ApiError ? error.message : "Could not add that tip.";
    } finally {
      setSavingTip(false);
    }
  }

  function dropTip(id: number) {
    client.setQueryData<LocationDetail>(queryKey, (current) => {
      if (!current) return current;
      return { ...current, recommendations: current.recommendations.filter((item) => item.id !== id) };
    });
  }

  async function vote(place: LocationDetail, tip: LocationTip, choice: TipVote) {
    if (!token || token === "preview") return askSignIn(place);
    setTipError(null);
    setPendingVote(tip.id);
    try {
      const updated = await postVote(token, tip.id, choice);
      client.setQueryData<LocationDetail>(queryKey, (current) => {
        if (!current) return current;
        return {
          ...current,
          recommendations: current.recommendations.map((item) => (item.id === tip.id ? { ...item, ...updated } : item)),
        };
      });
    } catch (error) {
      setTipError(error instanceof ApiError ? error.message : "Could not save that vote.");
    } finally {
      setPendingVote((current) => (current === tip.id ? null : current));
    }
  }

  const ownsField = ownedClub.data?.fields.some((field) => field.venue_key === (detail.data?.venue_key ?? venueKey)) ?? false;
  const headerClub = (clubName || (ownsField ? ownedClub.data?.club_name : ""))?.trim() || undefined;
  const headerLogo = clubName ? logoUrl : ownsField ? ownedClub.data?.logo_url ?? undefined : undefined;

  function openAddRating(place: LocationDetail) {
    if (!token || token === "preview") {
      const next = `${placePath({
        venueKey: place.venue_key,
        venueName: place.venue_name,
        city: place.city,
        state: place.state,
        clubName: headerClub,
        logoUrl: headerLogo,
      })}&tab=ratings`;
      router.push(signInPath(next) as Href);
      return;
    }
    const params = new URLSearchParams({
      venue_key: place.venue_key,
      venue_name: place.venue_name,
      city: place.city,
      state: place.state,
    });
    if (headerClub) params.set("club_name", headerClub);
    if (headerLogo) params.set("logo_url", headerLogo);
    router.push(`/rating?${params.toString()}` as Href);
  }

  const place = normalizeFieldDetail(detail.data, { venueKey, venueName, city, state });
  const phase = fieldLoadPhase({ canRequest, fetching: detail.isFetching, paused: detail.isPaused, place });
  if (phase === "missing") {
    return (
      <View style={{ flex: 1, backgroundColor: colors.bone }}>
        <FieldHeader club={headerClub} logo={headerLogo} />
        <View style={{ padding: 20 }}>
          <Notice title="Field unavailable" body="That field link is missing a venue." />
        </View>
      </View>
    );
  }
  if (phase === "loading") {
    return (
      <View style={{ flex: 1, backgroundColor: colors.bone }}>
        <FieldHeader club={headerClub} logo={headerLogo} />
        <Loading label="Loading this field" />
      </View>
    );
  }
  if (phase !== "ready" || !place) {
    return (
      <View style={{ flex: 1, backgroundColor: colors.bone }}>
        <FieldHeader club={headerClub} logo={headerLogo} />
        <View style={{ padding: 20 }}>
          <Notice title="Field unavailable" body="That complex was not found." action="Try again" onAction={() => void detail.refetch()} />
        </View>
      </View>
    );
  }

  const rankedTips = sortTips(place.recommendations);
  const stayTips = rankedTips.filter((tip) => tip.category === "HOTEL");
  const eatTips = rankedTips.filter((tip) => tip.category === "RESTAURANT");
  const otherTips = rankedTips.filter((tip) => tip.category !== "HOTEL" && tip.category !== "RESTAURANT");
  const map = fieldMap.data;
  const mapTips = Array.isArray(map?.tips) ? map.tips : [];
  const distances = new Map(mapTips.map((tip) => [tip.id, tip.distance_miles]));
  const mapPoints: MapPoint[] = [];
  if (map && typeof map.latitude === "number" && typeof map.longitude === "number" && Number.isFinite(map.latitude) && Number.isFinite(map.longitude)) {
    mapPoints.push({
      id: map.venue_key,
      latitude: map.latitude,
      longitude: map.longitude,
      label: map.venue_name,
      kind: "field",
    });
  }
  for (const tip of mapTips) {
    if (tip.latitude == null || tip.longitude == null) continue;
    mapPoints.push({
      id: `tip-${tip.id}`,
      latitude: tip.latitude,
      longitude: tip.longitude,
      label: tip.title,
      kind: markerKind(tip.category),
    });
  }

  const tipList = (tips: LocationTip[]) =>
    tips.map((tip) => (
      <TipCard
        key={tip.id}
        tip={tip}
        signedIn={signedIn}
        token={sessionToken}
        pending={pendingVote === tip.id}
        distance={distances.get(tip.id) ?? null}
        onVote={(choice) => void vote(place, tip, choice)}
        onHidden={() => dropTip(tip.id)}
      />
    ));

  const scrollStyle = { paddingHorizontal: 20, paddingTop: 12, paddingBottom: 32, gap: 12 } as const;

  return (
    <View style={{ flex: 1, backgroundColor: colors.bone }}>
      <FieldHeader club={headerClub} logo={headerLogo} />
      <View style={{ paddingHorizontal: 20, paddingTop: 12, gap: 12 }}>
        <View style={{ gap: 2 }}>
          <Text style={{ color: colors.navy, fontSize: 26, fontWeight: "800" }}>{place.venue_name}</Text>
          <Text style={{ color: colors.secondary }}>
            {place.city}, {place.state}
            {` · ${countLabel(place.ratings_count, "rating", "ratings")}`}
          </Text>
          {fieldMap.data?.formatted_address ? <Text style={{ color: colors.ink }}>{fieldMap.data.formatted_address}</Text> : null}
        </View>
        <Segmented value={section} onChange={chooseSection} idleColor={colors.secondary} options={[...FIELD_TABS]} />
      </View>

      {section === "map" ? (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={scrollStyle} contentInsetAdjustmentBehavior="never" keyboardShouldPersistTaps="handled">
          {mapPoints.length > 0 ? (
            <FieldMapBoundary>
              <FieldMap points={mapPoints} focusId={null} onSelect={() => undefined} height={mapHeight} />
            </FieldMapBoundary>
          ) : null}
          {fieldMap.data && fieldMap.data.latitude == null ? <Text style={{ color: colors.secondary }}>No map point for this field yet.</Text> : null}
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
            <MapLegend swatch={colors.navy} label="Field" />
            <MapLegend icon="bed" label="Stay" />
            <MapLegend icon="cutlery" label="Restaurants" />
            <MapLegend icon="map-marker" label="Other saved places" />
          </View>
          <Text style={{ color: colors.secondary, lineHeight: 18 }}>Pins are saved lookups, not verified locations. Map data © OpenStreetMap.</Text>
          <Card style={{ paddingVertical: 12, paddingHorizontal: 16 }}>
            <TipCounts tips={tipCounts(place.recommendations)} spread size={20} countSize={18} />
          </Card>
          <OutlineButton
            label="Directions"
            onPress={() => openMaps({ name: place.venue_name, city: place.city, state: place.state })}
          />
          <GameList title="Upcoming games" games={place.upcoming} />
          <GameList title="Recent games" games={place.recent} />
        </ScrollView>
      ) : null}

      {section === "tips" ? (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={scrollStyle} contentInsetAdjustmentBehavior="never" keyboardShouldPersistTaps="handled">
          <View style={{ flexDirection: "row", justifyContent: "flex-end" }}>
            <GoldButton label="Add a family tip" onPress={() => beginTip(place)} />
          </View>
          {tipError && !tipOpen ? <Text style={{ color: colors.ink }}>{tipError}</Text> : null}
          <Text style={{ color: colors.navy, fontSize: 18, fontWeight: "800" }}>Family tips</Text>
          <View style={{ gap: 8 }}>
            <Text style={{ color: colors.navy, fontSize: 20, fontWeight: "800" }}>Stay</Text>
            {stayTips.length === 0 ? <Text style={{ color: colors.secondary }}>No hotels yet.</Text> : tipList(stayTips)}
          </View>
          <View style={{ gap: 8 }}>
            <Text style={{ color: colors.navy, fontSize: 20, fontWeight: "800" }}>Restaurants</Text>
            {eatTips.length === 0 ? <Text style={{ color: colors.secondary }}>No restaurants yet.</Text> : tipList(eatTips)}
          </View>
          <View style={{ gap: 8 }}>
            <Text style={{ color: colors.navy, fontSize: 20, fontWeight: "800" }}>Tips</Text>
            {otherTips.length === 0 ? <Text style={{ color: colors.secondary }}>No other tips yet.</Text> : tipList(otherTips)}
          </View>
        </ScrollView>
      ) : null}

      {section === "ratings" ? (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={scrollStyle} contentInsetAdjustmentBehavior="never" keyboardShouldPersistTaps="handled">
          <Card style={{ paddingVertical: 12, gap: 8 }}>
            <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
              <Text style={{ color: colors.navy, fontSize: 18, fontWeight: "800" }}>Scorecard</Text>
              <View style={{ flexDirection: "row", alignItems: "baseline", gap: 4, flexShrink: 1 }}>
                {place.overall == null ? (
                  <Text style={{ color: colors.secondary, textAlign: "right" }}>No ratings yet</Text>
                ) : (
                  <>
                    <Text style={{ color: colors.navy, fontSize: 22, fontWeight: "800" }}>{scoreText(place.overall)}</Text>
                    <Text style={{ color: colors.secondary }}>overall</Text>
                  </>
                )}
                {place.my_rating?.edited ? <Text style={{ color: colors.secondary }}> · Edited</Text> : null}
              </View>
            </View>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <View style={{ flex: 1 }} />
              <Text style={{ width: YOU_COLUMN, textAlign: "center", color: colors.secondary, fontSize: 11, fontWeight: "800", letterSpacing: 0.6 }}>YOU</Text>
              <Text style={{ width: ALL_COLUMN, textAlign: "right", color: colors.secondary, fontSize: 11, fontWeight: "800", letterSpacing: 0.6 }}>ALL</Text>
            </View>
            <View style={{ gap: 2 }}>
              {SCORE_ROWS.map(([key, label]) => (
                <ScoreStripRow
                  key={key}
                  label={label}
                  average={place[key]}
                  value={signedIn ? scores[key] : 0}
                  onChange={(value) => (signedIn ? chooseScore(place, key, value) : askSignIn(place))}
                />
              ))}
            </View>
            {signedIn ? (
              <View style={{ gap: 8 }}>
                {needsTerms ? <TermsAgreement checked={agreed} onChange={setAgreed} /> : null}
                {ratingError ? <Text style={{ color: colors.ink }}>{ratingError}</Text> : null}
                {ratingMessage ? <Text style={{ color: colors.navy, fontWeight: "700" }}>{savingRating ? "Saving" : ratingMessage}</Text> : null}
                {savingRating && !ratingMessage ? <Text style={{ color: colors.secondary }}>Saving</Text> : null}
                {needsTerms ? (
                  <GoldButton label={savingRating ? "Saving" : "Save rating"} disabled={savingRating || !termsReady || !agreed} onPress={() => void saveRating(place)} />
                ) : null}
              </View>
            ) : null}
            <View style={{ alignSelf: "stretch", flexDirection: "row", justifyContent: "flex-end" }}>
              <GoldButton label="Add a rating" onPress={() => openAddRating(place)} />
            </View>
          </Card>
          {!signedIn ? (
            <Card style={{ paddingVertical: 12 }}>
              <Text style={{ color: colors.ink, lineHeight: 20 }}>Sign in to rate this field, add a tip, or vote.</Text>
              <View style={{ marginTop: 8 }}>
                <GoldButton label="Sign in" onPress={() => askSignIn(place)} />
              </View>
            </Card>
          ) : null}
        </ScrollView>
      ) : null}

      <Modal visible={tipOpen} animationType="slide" onRequestClose={closeTip}>
        {tipOpen ? <StatusBar style="dark" /> : null}
        <TipSheet onClose={closeTip}>
          <TipComposer
            key={draftId}
            draftId={draftId}
            placeKey={placeKey}
            token={sessionToken}
            needsTerms={needsTerms}
            agreed={agreed}
            onAgree={setAgreed}
            termsReady={termsReady}
            saving={savingTip}
            onAcceptTerms={async () => {
              if (!token || token === "preview") return;
              await acceptTerms(token);
              setTermsAccepted(true);
            }}
            onSave={(draft) => saveTip(place, draft)}
          />
        </TipSheet>
      </Modal>
    </View>
  );
}

type TipDraft = {
  category: TipCategory;
  title: string;
  stars: number;
  tags: string[];
  review: string;
  picked: PlaceSuggestion | null;
  address: string;
};

function TipComposer({
  draftId,
  placeKey,
  token,
  needsTerms,
  agreed,
  onAgree,
  termsReady,
  saving,
  onAcceptTerms,
  onSave,
}: {
  draftId: number;
  placeKey: string;
  token: string | null;
  needsTerms: boolean;
  agreed: boolean;
  onAgree: (next: boolean) => void;
  termsReady: boolean;
  saving: boolean;
  onAcceptTerms: () => Promise<void>;
  onSave: (draft: TipDraft) => Promise<string | null>;
}) {
  const [step, setStep] = useState(0);
  const [category, setCategory] = useState<TipCategory>("HOTEL");
  const [title, setTitle] = useState("");
  const [stars, setStars] = useState(0);
  const [tags, setTags] = useState<string[]>([]);
  const [review, setReview] = useState("");
  const [picked, setPicked] = useState<PlaceSuggestion | null>(null);
  const [address, setAddress] = useState("");
  const [suggestions, setSuggestions] = useState<PlaceSuggestion[]>([]);
  const [looking, setLooking] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const searchable = SEARCHABLE.has(category);

  useEffect(() => {
    setStep(0);
    setCategory("HOTEL");
    setTitle("");
    setStars(0);
    setTags([]);
    setReview("");
    setPicked(null);
    setAddress("");
    setSuggestions([]);
    setLooking(false);
    setNote(null);
    setError(null);
  }, [draftId]);

  async function searchPlaces() {
    if (!searchable) return;
    const query = title.trim();
    if (!token) {
      setNote("Sign in to search places.");
      return;
    }
    if (query.length < 3) {
      setSuggestions([]);
      setNote("Type at least 3 letters, then search.");
      return;
    }
    if (needsTerms && !agreed) {
      setNote("Agree to the Terms of Use.");
      return;
    }
    setLooking(true);
    setNote(null);
    try {
      if (needsTerms) await onAcceptTerms();
      const rows = await fetchPlaceSuggestions(token, placeKey, category, query);
      setSuggestions(rows);
      setNote(rows.length === 0 ? "No matching places. The name is saved as you type it." : null);
    } catch (err) {
      setSuggestions([]);
      setNote(err instanceof ApiError ? err.message : "Place search is unavailable. The name is saved as you type it.");
    } finally {
      setLooking(false);
    }
  }

  function goNext() {
    if (step === 0 && !title.trim()) {
      setError("Add the place name.");
      return;
    }
    const noteOptional = tipNoteOptional(category) && title.trim().length > 0;
    if (step === 1 && (stars < 1 || (!noteOptional && !review.trim()))) {
      setError(noteOptional ? "Add stars." : "Add stars and a note.");
      return;
    }
    setError(null);
    setStep((current) => Math.min(2, current + 1));
  }

  async function finish() {
    const message = await onSave({ category, title, stars, tags, review, picked, address });
    setError(message);
  }

  return (
    <View style={{ gap: 10 }}>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
        {["Place", "Your tip", "Review"].map((label, index) => (
          <Text
            key={label}
            style={{
              overflow: "hidden",
              borderRadius: 14,
              paddingHorizontal: 12,
              paddingVertical: 6,
              backgroundColor: index === step ? colors.gold : colors.white,
              color: colors.navy,
              fontWeight: "700",
            }}
          >
            {index + 1}. {label}
          </Text>
        ))}
      </View>
      {step === 0 ? (
        <View style={{ gap: 10 }}>
          <Text style={{ color: colors.secondary, fontWeight: "700" }}>Category</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
            {TIP_CATEGORIES.map((item) => (
              <Chip
                key={item.id}
                label={item.label}
                selected={category === item.id}
                onPress={() => {
                  setCategory(item.id);
                  setPicked(null);
                  setAddress("");
                  setSuggestions([]);
                  setNote(null);
                }}
              />
            ))}
          </View>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <TextInput
              value={title}
              onChangeText={(value) => {
                setTitle(value);
                if (picked && value.trim() !== picked.name) setPicked(null);
              }}
              placeholder="Place name"
              placeholderTextColor={colors.secondary}
              style={[inputStyle, { flex: 1, minWidth: 0 }]}
            />
            {searchable ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Search"
                disabled={looking}
                onPress={() => void searchPlaces()}
                style={{ minHeight: 44, paddingHorizontal: 14, borderRadius: 12, backgroundColor: colors.gold, alignItems: "center", justifyContent: "center", flexShrink: 0 }}
              >
                <Text style={{ color: colors.navy, fontWeight: "800" }}>{looking ? "Searching" : "Search"}</Text>
              </Pressable>
            ) : null}
          </View>
          {needsTerms && searchable ? <TermsAgreement checked={agreed} onChange={onAgree} /> : null}
          {note ? <Text style={{ color: colors.secondary }}>{note}</Text> : null}
          {suggestions.length > 0 ? (
            <View style={{ borderWidth: 1, borderColor: colors.line, borderRadius: 12, backgroundColor: colors.white }}>
              {suggestions.map((item) => (
                <Hit
                  key={item.place_id}
                  label={item.name}
                  onPress={() => {
                    setTitle(item.name);
                    setPicked(item);
                    setAddress(item.formatted_address);
                    setSuggestions([]);
                  }}
                >
                  <Text style={{ color: colors.ink, fontWeight: "700" }}>{item.name}</Text>
                  <Text style={{ color: colors.secondary }}>{item.formatted_address}</Text>
                </Hit>
              ))}
            </View>
          ) : null}
          {searchable ? (
            <TextInput
              value={address}
              onChangeText={(value) => {
                setAddress(value);
                if (picked && value.trim() !== picked.formatted_address) setPicked(null);
              }}
              placeholder="Address, if search does not list it"
              placeholderTextColor={colors.secondary}
              style={inputStyle}
            />
          ) : null}
        </View>
      ) : null}
      {step === 1 ? (
        <View style={{ gap: 10 }}>
          <Text style={{ color: colors.navy, fontWeight: "800" }}>{title}</Text>
          <StarPicker label="Stars" average={null} value={stars} onChange={setStars} />
          <Text style={{ color: colors.secondary, fontWeight: "700" }}>Tags</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
            {TIP_TAGS.map((tag) => (
              <Chip
                key={tag}
                label={tag}
                selected={tags.includes(tag)}
                onPress={() => setTags((current) => (current.includes(tag) ? current.filter((item) => item !== tag) : [...current, tag]))}
              />
            ))}
          </View>
          <CommentGuidance />
          {tipNoteOptional(category) ? <Text style={{ color: colors.secondary }}>A note is optional once the place name is filled in.</Text> : null}
          <TextInput value={review} onChangeText={setReview} multiline placeholder={TIP_PLACEHOLDER} placeholderTextColor="#A8A29E" style={[inputStyle, { minHeight: 88 }]} />
        </View>
      ) : null}
      {step === 2 ? (
        <View style={{ gap: 8 }}>
          <Text style={{ color: colors.navy, fontSize: 18, fontWeight: "800" }}>Review</Text>
          <Text style={{ color: colors.secondary, fontWeight: "700" }}>{categoryLabel(category)}</Text>
          <Text style={{ color: colors.navy, fontSize: 17, fontWeight: "800" }}>{title.trim()}</Text>
          <StarGlyphs value={stars} />
          {address.trim() ? <Text style={{ color: colors.secondary }}>{address.trim()}</Text> : null}
          {tags.length > 0 ? <Text style={{ color: colors.secondary }}>{tags.join(" · ")}</Text> : null}
          {review.trim() ? <Text style={{ color: colors.ink, lineHeight: 20 }}>{review.trim()}</Text> : null}
          {needsTerms ? <TermsAgreement checked={agreed} onChange={onAgree} /> : null}
        </View>
      ) : null}
      {error ? <Text style={{ color: colors.ink }}>{error}</Text> : null}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
        {step > 0 ? (
          <View style={{ flexGrow: 1 }}>
            <OutlineButton label="Back" onPress={() => { setError(null); setStep((current) => current - 1); }} />
          </View>
        ) : null}
        <View style={{ flexGrow: 1 }}>
          {step < 2 ? (
            <GoldButton label="Continue" onPress={goNext} />
          ) : (
            <GoldButton label={saving ? "Saving" : "Add tip"} disabled={saving || !termsReady || (needsTerms && !agreed)} onPress={() => void finish()} />
          )}
        </View>
      </View>
    </View>
  );
}

function MapLegend({ label, icon, swatch }: { label: string; icon?: ComponentProps<typeof FontAwesome>["name"]; swatch?: string }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 6, minHeight: 28 }}>
      {swatch ? <View style={{ width: 14, height: 14, borderRadius: 7, backgroundColor: swatch }} /> : null}
      {icon ? <FontAwesome name={icon} size={14} color={colors.navy} /> : null}
      <Text style={{ color: colors.secondary }}>{label}</Text>
    </View>
  );
}

function TipSheet({ onClose, children }: { onClose: () => void; children: ReactNode }) {
  const insets = useSafeAreaInsets();
  return (
    <View style={{ flex: 1, backgroundColor: colors.bone, paddingTop: insets.top + 8 }}>
      <View style={{ flexDirection: "row", alignItems: "center", paddingHorizontal: 16, gap: 8 }}>
        <Text style={{ color: colors.navy, fontSize: 22, fontWeight: "800", flex: 1 }}>Add a family tip</Text>
        <Pressable accessibilityRole="button" accessibilityLabel="Close" onPress={onClose} style={{ minHeight: 44, minWidth: 44, alignItems: "center", justifyContent: "center" }}>
          <FontAwesome name="times" size={20} color={colors.navy} />
        </Pressable>
      </View>
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ padding: 16, gap: 10, paddingBottom: insets.bottom + 24 }}>
        {children}
      </ScrollView>
    </View>
  );
}

const YOU_COLUMN = 118;
const ALL_COLUMN = 36;

function ScoreStripRow({
  label,
  average,
  value,
  onChange,
}: {
  label: string;
  average: number | null;
  value: number;
  onChange: (value: number) => void;
}) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 8, minHeight: 44 }}>
      <Text style={{ color: colors.ink, flex: 1 }}>{label}</Text>
      <View style={{ width: YOU_COLUMN, flexDirection: "row", justifyContent: "center" }}>
        {[1, 2, 3, 4, 5].map((score) => (
          <Hit key={score} label={`${label} ${score} of 5`} onPress={() => onChange(score)} style={{ width: 22, alignItems: "center", minHeight: 36 }}>
            <FontAwesome name={score <= value ? "star" : "star-o"} size={16} color={score <= value ? colors.gold : colors.line} />
          </Hit>
        ))}
      </View>
      <Text style={{ width: ALL_COLUMN, textAlign: "right", color: colors.navy, fontWeight: "800", fontVariant: ["tabular-nums"] }}>{scoreText(average)}</Text>
    </View>
  );
}

function StarPicker({
  label,
  average,
  value,
  onChange,
}: {
  label: string;
  average: number | null;
  value: number;
  onChange: (value: number) => void;
}) {
  const showAverage = label !== "Stars";
  return (
    <View style={{ gap: 4 }}>
      <View style={{ flexDirection: "row", alignItems: "flex-start", gap: 8 }}>
        <Text style={{ color: colors.ink, flex: 1 }}>{label}</Text>
        {showAverage ? <Text style={{ color: colors.secondary, flexShrink: 0 }}>Everyone {scoreText(average)}</Text> : null}
      </View>
      <View style={{ flexDirection: "row", flexShrink: 0 }}>
        {[1, 2, 3, 4, 5].map((score) => (
          <Hit
            key={score}
            label={`${label} ${score} of 5`}
            onPress={() => onChange(score)}
            style={{ width: 36, alignItems: "center" }}
          >
            <FontAwesome name={score <= value ? "star" : "star-o"} size={20} color={colors.gold} />
          </Hit>
        ))}
      </View>
    </View>
  );
}

function StarGlyphs({ value }: { value: number }) {
  return (
    <View accessibilityLabel={`${value} of 5`} style={{ flexDirection: "row", gap: 2 }}>
      {[1, 2, 3, 4, 5].map((score) => (
        <FontAwesome key={score} name={score <= value ? "star" : "star-o"} size={14} color={score <= value ? colors.gold : colors.line} />
      ))}
    </View>
  );
}

function TipCard({
  tip,
  signedIn,
  token,
  pending,
  distance,
  onVote,
  onHidden,
}: {
  tip: LocationTip;
  signedIn: boolean;
  token: string | null;
  pending: boolean;
  distance: number | null;
  onVote: (choice: TipVote) => void;
  onHidden: () => void;
}) {
  const posted = formatKickoff(tip.created_at).day;
  const [reporting, setReporting] = useState(false);
  const [reportNote, setReportNote] = useState<string | null>(null);

  async function report() {
    if (!token) return;
    setReporting(true);
    setReportNote(null);
    try {
      const result = await flagRecommendation(token, tip.id);
      if (result.already_reported) {
        setReportNote("You already reported this tip.");
        return;
      }
      if (result.hidden) {
        onHidden();
        return;
      }
      setReportNote("Reported.");
    } catch (error) {
      setReportNote(error instanceof ApiError ? error.message : "Could not report that tip.");
    } finally {
      setReporting(false);
    }
  }

  return (
    <Card style={{ paddingVertical: 12 }}>
      <Text style={{ color: colors.secondary, fontSize: 12, fontWeight: "700" }}>{categoryLabel(tip.category)}</Text>
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8, marginTop: 2 }}>
        <Text style={{ color: colors.navy, fontSize: 17, fontWeight: "800", flex: 1 }}>{tip.title}</Text>
        <StarGlyphs value={tip.rating} />
      </View>
      {tip.formatted_address ? (
        <Text style={{ color: colors.secondary, marginTop: 4 }}>
          {tip.formatted_address}
          {tip.place_provider === "geoapify" ? " · © Geoapify" : ""}
        </Text>
      ) : null}
      {distance != null ? <Text style={{ color: colors.secondary, marginTop: 2 }}>{distance.toFixed(1)} miles</Text> : null}
      {tip.tags.length > 0 ? <Text style={{ color: colors.secondary, marginTop: 4 }}>{tip.tags.join(" · ")}</Text> : null}
      {tip.review_text.trim() || tip.edited ? (
        <Text style={{ color: colors.ink, marginTop: 6, lineHeight: 20 }}>
          {tip.review_text.trim()}
          {tip.edited ? `${tip.review_text.trim() ? " · " : ""}Edited` : ""}
        </Text>
      ) : null}
      <Text style={{ color: colors.secondary, marginTop: 6 }}>{posted}</Text>
      <View style={{ marginTop: 8 }}>
        <TipVotes upvotes={tip.upvotes} downvotes={tip.downvotes} mine={tip.my_vote} pending={pending} onVote={onVote} />
      </View>
      {signedIn ? (
        <View style={{ marginTop: 4 }}>
          <Hit label="Report" disabled={reporting || !token} onPress={() => void report()}>
            <Text style={{ color: colors.navy, fontWeight: "700", opacity: reporting ? 0.6 : 1 }}>Report</Text>
          </Hit>
          {reportNote ? <Text style={{ color: colors.secondary, marginTop: 4 }}>{reportNote}</Text> : null}
        </View>
      ) : null}
    </Card>
  );
}

function GameList({ title, games }: { title: string; games: LocationGame[] }) {
  const [open, setOpen] = useState(false);
  return (
    <View style={{ gap: open ? 8 : 0 }}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        aria-expanded={open}
        accessibilityLabel={title}
        onPress={() => setOpen((current) => !current)}
        style={{ minHeight: 44, flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}
      >
        <Text style={{ color: colors.ink, fontSize: 18, fontWeight: "800" }}>{title}</Text>
        <FontAwesome name={open ? "chevron-down" : "chevron-right"} size={14} color={colors.navy} />
      </Pressable>
      {open && games.length === 0 ? <Text style={{ color: colors.secondary }}>None on the schedule.</Text> : null}
      {open ? games.map((game) => {
        const scored = game.home_score != null && game.away_score != null;
        const when = formatKickoff(game.starts_at);
        return (
          <Card key={game.id} style={{ paddingVertical: 10 }}>
            <Text style={{ color: colors.ink, fontWeight: "800" }}>{game.home_team} vs {game.away_team}</Text>
            <Text style={{ color: colors.secondary, marginTop: 2 }}>
              {when.day} · {when.clock}
              {game.field_name ? ` · ${game.field_name}` : ""}
              {scored ? ` · ${game.home_score}–${game.away_score}` : ""}
            </Text>
          </Card>
        );
      }) : null}
    </View>
  );
}

const inputStyle = {
  minHeight: 44,
  borderRadius: 12,
  borderWidth: 1,
  borderColor: colors.line,
  backgroundColor: colors.white,
  paddingHorizontal: 12,
  paddingVertical: 8,
  color: colors.ink,
  fontSize: 16,
} as const;
