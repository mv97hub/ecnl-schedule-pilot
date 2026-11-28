import { useQuery, useQueryClient } from "@tanstack/react-query";
import FontAwesome from "@expo/vector-icons/FontAwesome";
import { useRouter, type Href } from "expo-router";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Modal, Pressable, ScrollView, Text, TextInput, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { CommentGuidance, TIP_PLACEHOLDER, TermsAgreement } from "@/components/CommentNotice";
import { FieldMap } from "@/components/FieldMap";
import type { MapPoint } from "@/components/fieldMap";
import { Card, Chip, GoldButton, Hit, Loading, Notice, OutlineButton } from "@/components/ui";
import { ApiError, acceptTerms, fetchAuthMe, fetchFieldMap, fetchLocationDetail, fetchPlaceSuggestions, flagRecommendation, postRating, postRecommendation, postVote } from "@/lib/api";
import { formatKickoff } from "@/lib/format";
import { placePath, signInPath } from "@/lib/finishSignIn";
import { openMaps } from "@/lib/maps";
import { SCORE_ROWS, TIP_CATEGORIES, TIP_TABS, TIP_TAGS, categoryLabel, countLabel, scoreText, tipNoteOptional, type ScoreKey } from "@/lib/placeCopy";
import { useAccount } from "@/store/account";
import { colors } from "@/theme";
import type { LocationDetail, LocationGame, LocationTip, PlaceSuggestion, TipCategory } from "@/lib/types";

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

export function PlaceDetail({
  venueKey,
  venueName,
  city,
  state,
  startTip = false,
}: {
  venueKey?: string;
  venueName?: string;
  city?: string;
  state?: string;
  startTip?: boolean;
}) {
  const token = useAccount((state) => state.token);
  const signedIn = Boolean(token);
  const sessionToken = token && token !== "preview" ? token : null;
  const router = useRouter();
  const client = useQueryClient();
  const queryKey = ["locations", "detail", venueKey ?? "", venueName ?? "", city ?? "", state ?? "", signedIn] as const;
  const detail = useQuery({
    queryKey,
    queryFn: () => fetchLocationDetail({ venueKey, venueName, city, state }, sessionToken),
    enabled: Boolean(venueKey || (venueName && city && state)),
  });
  const [scores, setScores] = useState<Record<ScoreKey, number>>(EMPTY);
  const [ratingError, setRatingError] = useState<string | null>(null);
  const [ratingMessage, setRatingMessage] = useState<string | null>(null);
  const [savingRating, setSavingRating] = useState(false);
  const [category, setCategory] = useState<TipCategory>("HOTEL");
  const [title, setTitle] = useState("");
  const [stars, setStars] = useState(0);
  const [tags, setTags] = useState<string[]>([]);
  const [review, setReview] = useState("");
  const [tipError, setTipError] = useState<string | null>(null);
  const [savingTip, setSavingTip] = useState(false);
  const [tipOpen, setTipOpen] = useState(false);
  const [tab, setTab] = useState("all");
  const [agreed, setAgreed] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState<boolean | null>(null);
  const [picked, setPicked] = useState<PlaceSuggestion | null>(null);
  const [address, setAddress] = useState("");
  const [suggestions, setSuggestions] = useState<PlaceSuggestion[]>([]);
  const offeredTip = useRef<string | null>(null);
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
  const searchable = SEARCHABLE.has(category);

  useEffect(() => {
    if (!searchable || !sessionToken || !placeKey || needsTerms || picked || title.trim().length < 3) {
      setSuggestions([]);
      return;
    }
    let active = true;
    const handle = setTimeout(() => {
      fetchPlaceSuggestions(sessionToken, placeKey, category, title.trim())
        .then((rows) => {
          if (active) setSuggestions(rows);
        })
        .catch(() => {
          if (active) setSuggestions([]);
        });
    }, 300);
    return () => {
      active = false;
      clearTimeout(handle);
    };
  }, [searchable, sessionToken, placeKey, needsTerms, picked, title, category]);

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
    const venueName = detail.data.venue_name;
    setTitle((current) => current || venueName);
    // loadedRatingKey already includes the venue and the saved stars, so a later refetch does not wipe a tap.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadedRatingKey]);

  useEffect(() => {
    if (!startTip || !signedIn || !detail.data) return;
    const key = placeKey || detail.data.venue_name;
    if (offeredTip.current === key) return;
    offeredTip.current = key;
    setTipOpen(true);
  }, [startTip, signedIn, placeKey, detail.data]);

  const visibleTips = useMemo(() => {
    const tips = detail.data?.recommendations ?? [];
    const chosen = TIP_TABS.find((item) => item.id === tab);
    if (!chosen?.categories) return tips;
    const allowed = new Set(chosen.categories);
    return tips.filter((tip) => allowed.has(tip.category));
  }, [detail.data, tab]);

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
  }

  async function saveTip(place: LocationDetail) {
    if (!token) return askSignIn(place);
    const placeName = title.trim();
    const noteText = review.trim();
    const noteOptional = tipNoteOptional(category) && placeName.length > 0;
    if (!placeName || stars < 1 || (!noteOptional && !noteText)) {
      setTipError(tipNoteOptional(category) ? "Add a place name and stars." : "Add a place name, stars, and a note.");
      return;
    }
    if (needsTerms && !agreed) {
      setTipError("Agree to the Terms of Use.");
      return;
    }
    setSavingTip(true);
    setTipError(null);
    try {
      if (needsTerms) {
        await acceptTerms(token);
        setTermsAccepted(true);
      }
      const manualAddress = address.trim();
      await postRecommendation(token, {
        venue_name: place.venue_name,
        city: place.city,
        state: place.state,
        category,
        title: title.trim(),
        rating: stars,
        review_text: noteText,
        tags,
        place_id: picked?.place_id ?? null,
        formatted_address: picked?.formatted_address ?? (SEARCHABLE.has(category) && manualAddress ? manualAddress : null),
      });
      setTitle("");
      setStars(0);
      setTags([]);
      setReview("");
      setPicked(null);
      setAddress("");
      setSuggestions([]);
      setTipOpen(false);
      await detail.refetch();
    } catch (error) {
      setTipError(error instanceof ApiError ? error.message : "Could not add that tip.");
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

  async function vote(place: LocationDetail, tip: LocationTip, choice: "up" | "down") {
    if (!token) return askSignIn(place);
    setTipError(null);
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
    }
  }

  if (!venueKey && !(venueName && city && state)) {
    return <Notice title="Field unavailable" body="That field link is missing a venue." />;
  }
  if (detail.isPending) return <Loading label="Loading this field" />;
  if (detail.isError || !detail.data) {
    return <Notice title="Field unavailable" body="That complex was not found." action="Try again" onAction={() => void detail.refetch()} />;
  }

  const place = detail.data;
  const distances = new Map((fieldMap.data?.tips ?? []).map((tip) => [tip.id, tip.distance_miles]));
  const mapPoints: MapPoint[] = [];
  if (fieldMap.data?.latitude != null && fieldMap.data.longitude != null) {
    mapPoints.push({
      id: fieldMap.data.venue_key,
      latitude: fieldMap.data.latitude,
      longitude: fieldMap.data.longitude,
      label: fieldMap.data.venue_name,
      kind: "field",
    });
  }
  for (const tip of fieldMap.data?.tips ?? []) {
    if (tip.latitude == null || tip.longitude == null) continue;
    mapPoints.push({
      id: `tip-${tip.id}`,
      latitude: tip.latitude,
      longitude: tip.longitude,
      label: tip.title,
      kind: markerKind(tip.category),
    });
  }

  return (
    <View style={{ gap: 12 }}>
      <View style={{ gap: 2 }}>
        <Text style={{ color: colors.navy, fontSize: 26, fontWeight: "800" }}>{place.venue_name}</Text>
        <Text style={{ color: colors.secondary }}>
          {place.city}, {place.state}
          {` · ${countLabel(place.ratings_count, "rating", "ratings")}`}
        </Text>
        {fieldMap.data?.formatted_address ? <Text style={{ color: colors.ink }}>{fieldMap.data.formatted_address}</Text> : null}
      </View>
      <OutlineButton
        label="Directions"
        onPress={() => openMaps({ name: place.venue_name, city: place.city, state: place.state })}
      />

      <Card style={{ paddingVertical: 12, gap: 8 }}>
        <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
          <Text style={{ color: colors.navy, fontSize: 18, fontWeight: "800" }}>Ratings</Text>
          <Text style={{ color: colors.secondary, flexShrink: 1, textAlign: "right" }}>
            {place.overall == null ? "No ratings yet" : `${scoreText(place.overall)} overall`}
            {place.my_rating?.edited ? " · Edited" : ""}
          </Text>
        </View>
        <View style={{ gap: 2 }}>
          {SCORE_ROWS.map(([key, label]) =>
            signedIn ? (
              <StarPicker key={key} label={label} value={scores[key]} onChange={(value) => chooseScore(place, key, value)} />
            ) : (
              <StarReadout key={key} label={label} value={place[key]} />
            ),
          )}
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
      </Card>

      {!signedIn ? (
        <Card style={{ paddingVertical: 12 }}>
          <Text style={{ color: colors.ink, lineHeight: 20 }}>Sign in to rate this field, add a tip, or vote.</Text>
          <View style={{ marginTop: 8 }}>
            <GoldButton label="Sign in" onPress={() => askSignIn(place)} />
          </View>
        </Card>
      ) : null}

      {mapPoints.length > 0 ? <FieldMap points={mapPoints} focusId={null} onSelect={() => undefined} height={mapHeight} /> : null}
      {fieldMap.data && fieldMap.data.latitude == null ? <Text style={{ color: colors.secondary }}>No map point for this field yet.</Text> : null}
      <Text style={{ color: colors.secondary, lineHeight: 18 }}>Pins are saved lookups, not verified locations. Map data © OpenStreetMap.</Text>

      <View style={{ gap: 8 }}>
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
          <Text style={{ color: colors.navy, fontSize: 20, fontWeight: "800" }}>Things to do</Text>
          <Text style={{ color: colors.secondary }}>{countLabel(place.recommendations.length, "tip", "tips")}</Text>
        </View>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
          {TIP_TABS.map((item) => (
            <Chip key={item.id} label={item.label} selected={tab === item.id} onPress={() => setTab(item.id)} />
          ))}
        </ScrollView>
        {visibleTips.length === 0 ? <Text style={{ color: colors.secondary }}>No tips in this tab yet.</Text> : null}
        {visibleTips.map((tip) => (
          <TipCard
            key={tip.id}
            tip={tip}
            signedIn={signedIn}
            token={sessionToken}
            distance={distances.get(tip.id) ?? null}
            onVote={(choice) => void vote(place, tip, choice)}
            onHidden={() => dropTip(tip.id)}
          />
        ))}
        {tipError && !tipOpen ? <Text style={{ color: colors.ink }}>{tipError}</Text> : null}
        <GoldButton
          label="Add a field tip"
          onPress={() => {
            if (!signedIn) {
              askSignIn(place);
              return;
            }
            setTipError(null);
            setTipOpen(true);
          }}
        />
      </View>

      <GameList title="Upcoming games" games={place.upcoming} />
      <GameList title="Recent games" games={place.recent} />

      <Modal visible={tipOpen} animationType="slide" onRequestClose={closeTip}>
        <TipSheet onClose={closeTip}>
          <Text style={{ color: colors.secondary, fontWeight: "700" }}>Category</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
            {TIP_CATEGORIES.map((item) => (
              <Chip key={item.id} label={item.label} selected={category === item.id} onPress={() => setCategory(item.id)} />
            ))}
          </View>
          <TextInput
            value={title}
            onChangeText={(value) => {
              setTitle(value);
              if (picked && value.trim() !== picked.name) setPicked(null);
            }}
            placeholder="Place name"
            placeholderTextColor={colors.secondary}
            style={inputStyle}
          />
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
          <StarPicker label="Stars" value={stars} onChange={setStars} />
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
          {tipNoteOptional(category) ? (
            <Text style={{ color: colors.secondary }}>A note is optional once the place name is filled in.</Text>
          ) : null}
          <TextInput value={review} onChangeText={setReview} multiline placeholder={TIP_PLACEHOLDER} placeholderTextColor="#A8A29E" style={[inputStyle, { minHeight: 88 }]} />
          {needsTerms ? <TermsAgreement checked={agreed} onChange={setAgreed} /> : null}
          {tipError ? <Text style={{ color: colors.ink }}>{tipError}</Text> : null}
          <GoldButton label={savingTip ? "Saving" : "Add tip"} disabled={savingTip || !termsReady || (needsTerms && !agreed)} onPress={() => void saveTip(place)} />
        </TipSheet>
      </Modal>
    </View>
  );
}

function TipSheet({ onClose, children }: { onClose: () => void; children: ReactNode }) {
  const insets = useSafeAreaInsets();
  return (
    <View style={{ flex: 1, backgroundColor: colors.bone, paddingTop: insets.top + 8 }}>
      <View style={{ flexDirection: "row", alignItems: "center", paddingHorizontal: 16, gap: 8 }}>
        <Text style={{ color: colors.navy, fontSize: 22, fontWeight: "800", flex: 1 }}>Add a field tip</Text>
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

function StarReadout({ label, value }: { label: string; value: number | null }) {
  const filled = value == null ? 0 : Math.max(0, Math.min(5, Math.round(value)));
  return (
    <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8, minHeight: 36 }}>
      <Text style={{ color: colors.ink, flex: 1 }}>{label}</Text>
      <StarGlyphs value={filled} />
      <Text style={{ color: colors.navy, fontWeight: "700", width: 28, textAlign: "right" }}>{scoreText(value)}</Text>
    </View>
  );
}

function StarPicker({ label, value, onChange }: { label: string; value: number; onChange: (value: number) => void }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
      <Text style={{ color: colors.ink, flex: 1 }}>{label}</Text>
      <View style={{ flexDirection: "row" }}>
        {[1, 2, 3, 4, 5].map((score) => (
          <Hit
            key={score}
            label={`${label} ${score} of 5`}
            onPress={() => onChange(score)}
            style={{ width: 34, alignItems: "center" }}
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
  distance,
  onVote,
  onHidden,
}: {
  tip: LocationTip;
  signedIn: boolean;
  token: string | null;
  distance: number | null;
  onVote: (choice: "up" | "down") => void;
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
      <Text style={{ color: colors.secondary, marginTop: 6 }}>
        {tip.author_name} · {posted}
      </Text>
      {signedIn ? (
        <View style={{ flexDirection: "row", gap: 8, marginTop: 6 }}>
          <View style={{ flex: 1 }}>
            <OutlineButton label={`Up ${tip.upvotes}`} onPress={() => onVote("up")} />
          </View>
          <View style={{ flex: 1 }}>
            <OutlineButton label={`Down ${tip.downvotes}`} onPress={() => onVote("down")} />
          </View>
        </View>
      ) : (
        <Text style={{ color: colors.secondary, marginTop: 6 }}>Up {tip.upvotes} · Down {tip.downvotes}</Text>
      )}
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
