import FontAwesome from "@expo/vector-icons/FontAwesome";
import { useEffect, useState } from "react";
import { Text, View } from "react-native";

import { TermsAgreement } from "@/components/CommentNotice";
import { GoldButton, Hit } from "@/components/ui";
import { ApiError, acceptTerms, fetchAuthMe, postRating } from "@/lib/api";
import type { ScoreKey } from "@/lib/placeCopy";
import { colors } from "@/theme";

/** The Ratings tab scores. The form does not add a sixth category. */
const RATING_ROWS: { key: ScoreKey; label: string }[] = [
  { key: "field_quality", label: "Field quality" },
  { key: "referees", label: "Referees" },
  { key: "parent_vibe", label: "Parent vibe" },
  { key: "parking_access", label: "Parking" },
  { key: "amenities", label: "Amenities" },
];

const EMPTY_SCORES: Record<ScoreKey, number> = {
  field_quality: 0,
  referees: 0,
  parent_vibe: 0,
  parking_access: 0,
  amenities: 0,
};

type RatingField = {
  venue_key: string;
  venue_name: string;
  city: string;
  state: string;
};

export function AddRatingForm({
  fields,
  token,
  onSaved,
}: {
  fields: RatingField[];
  token: string;
  onSaved: () => void;
}) {
  const [selected, setSelected] = useState<string | null>(fields.length === 1 ? fields[0].venue_key : null);
  const [scores, setScores] = useState<Record<ScoreKey, number>>(EMPTY_SCORES);
  const [agreed, setAgreed] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState<boolean | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const needsTerms = termsAccepted === false;
  const termsReady = termsAccepted !== null;

  useEffect(() => {
    let active = true;
    setTermsAccepted(null);
    fetchAuthMe(token)
      .then((me) => {
        if (active) setTermsAccepted(me.terms_accepted === true);
      })
      .catch(() => {
        if (active) setTermsAccepted(false);
      });
    return () => {
      active = false;
    };
  }, [token]);

  async function save() {
    const field = fields.find((item) => item.venue_key === selected);
    if (!field) {
      setError("Choose a field.");
      return;
    }
    if (!field.city.trim() || field.state.trim().length !== 2) {
      setError("This field is missing a city or state.");
      return;
    }
    if (RATING_ROWS.some((row) => scores[row.key] < 1 || scores[row.key] > 5)) {
      setError("Tap 1 to 5 stars on each row.");
      return;
    }
    if (needsTerms && !agreed) {
      setError("Agree to the Terms of Use.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      if (needsTerms) await acceptTerms(token);
      await postRating(token, {
        venue_name: field.venue_name,
        city: field.city,
        state: field.state,
        field_quality: scores.field_quality,
        referees: scores.referees,
        parent_vibe: scores.parent_vibe,
        parking_access: scores.parking_access,
        amenities: scores.amenities,
        surface_vote: null,
        comment: null,
      });
      onSaved();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not save that rating.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <View accessibilityLabel="Add a rating" style={{ gap: 16 }}>
      {fields.length === 0 ? <Text style={{ color: colors.secondary }}>No fields are stored for this club yet.</Text> : null}
      {fields.length > 0 ? (
        <View style={{ gap: 6 }}>
          <Text style={{ color: colors.secondary }}>{fields.length === 1 ? "Field" : "Choose a field."}</Text>
          {fields.map((field) => {
            const active = field.venue_key === selected;
            return (
              <Hit
                key={field.venue_key}
                label={field.venue_name}
                pressed={active}
                onPress={() => {
                  setSelected(field.venue_key);
                  setError(null);
                }}
                style={{
                  borderRadius: 12,
                  borderWidth: 1,
                  borderColor: active ? colors.gold : colors.line,
                  backgroundColor: colors.white,
                  paddingHorizontal: 12,
                }}
              >
                <Text style={{ color: colors.navy, fontWeight: "700" }}>{field.venue_name}</Text>
                <Text style={{ color: colors.secondary }}>{[field.city, field.state].filter(Boolean).join(", ")}</Text>
              </Hit>
            );
          })}
        </View>
      ) : null}
      <View style={{ gap: 12 }}>
        {RATING_ROWS.map((row) => (
          <RatingStars
            key={row.key}
            label={row.label}
            value={scores[row.key]}
            onChange={(value) => {
              setScores((current) => ({ ...current, [row.key]: value }));
              setError(null);
            }}
          />
        ))}
      </View>
      {needsTerms ? <TermsAgreement checked={agreed} onChange={setAgreed} /> : null}
      {error ? <Text style={{ color: colors.ink }}>{error}</Text> : null}
      {fields.length > 0 ? (
        <GoldButton
          label={saving ? "Saving" : "Save"}
          disabled={saving || !termsReady || (needsTerms && !agreed)}
          onPress={() => void save()}
        />
      ) : null}
    </View>
  );
}

function RatingStars({ label, value, onChange }: { label: string; value: number; onChange: (value: number) => void }) {
  return (
    <View style={{ gap: 4 }}>
      <Text style={{ color: colors.ink, fontWeight: "700" }}>{label}</Text>
      <View style={{ flexDirection: "row" }}>
        {[1, 2, 3, 4, 5].map((score) => (
          <Hit key={score} label={`${label} ${score} of 5`} onPress={() => onChange(score)} style={{ width: 36, alignItems: "center" }}>
            <FontAwesome name={score <= value ? "star" : "star-o"} size={22} color={colors.gold} />
          </Hit>
        ))}
      </View>
    </View>
  );
}
