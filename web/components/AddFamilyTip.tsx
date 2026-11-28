"use client";

import { LoaderCircle } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { flushSync } from "react-dom";

import { CommentBox, TIP_PLACEHOLDER, TermsCheckbox } from "@/components/CommentFields";
import { EMPTY_ADDRESS, PlaceNameInput, StaticFieldName, formatTipAddress, matchesPlace, tipNoteRequired, type PlaceAddressDraft } from "@/components/PlaceNameInput";
import { acceptTerms, fetchClubLocations, postRecommendation } from "@/lib/api";
import type { LocationCard, TipCategory } from "@/lib/types";
import { signInHref, useAccount } from "@/lib/useAccount";

const CATEGORIES: { id: TipCategory; label: string }[] = [
  { id: "HOTEL", label: "Hotel" },
  { id: "RESTAURANT", label: "Team Food and Dining" },
  { id: "COFFEE_GAP", label: "Team Hangouts" },
  { id: "ACTIVITY", label: "Activity" },
  { id: "SIDELINE_TIP", label: "Sideline and Parking Tip" },
];

const TIP_TAGS = [
  "Good for Big Teams",
  "Quick Carbs",
  "Close to Fields",
  "Free Breakfast",
  "Paid Parking",
  "Bring Shade",
  "Good for Team Dinner",
  "Within 10 minutes of Fields",
  "Great Wi-Fi",
] as const;

const fieldClass = "mt-1 h-10 w-full rounded-xl border border-stone-200 bg-white px-3 text-sm text-navy";

export function AddFamilyTip() {
  const searchParams = useSearchParams();
  const clubId = (searchParams.get("club") ?? "").trim();
  const draft = searchParams.get("draft") ?? "start";
  return <AddFamilyTipScreen key={`${clubId}:${draft}`} clubId={clubId} />;
}

function AddFamilyTipScreen({ clubId }: { clubId: string }) {
  const router = useRouter();
  const [clubName, setClubName] = useState("");
  const [fields, setFields] = useState<LocationCard[]>([]);
  const [venueKey, setVenueKey] = useState("");
  const [loading, setLoading] = useState(Boolean(clubId));
  const [error, setError] = useState<string | null>(clubId ? null : "Choose a club before adding a tip.");
  const [category, setCategory] = useState<TipCategory>("HOTEL");
  const [title, setTitle] = useState("");
  const [tipStars, setTipStars] = useState(0);
  const [tags, setTags] = useState<string[]>([]);
  const [review, setReview] = useState("");
  const account = useAccount();
  const [tipError, setTipError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [placeId, setPlaceId] = useState<string | null>(null);
  const [address, setAddress] = useState<PlaceAddressDraft>(EMPTY_ADDRESS);
  const needsTerms = Boolean(account && !account.terms_accepted && !termsAccepted);

  useEffect(() => {
    if (!clubId) return;
    let active = true;
    setLoading(true);
    fetchClubLocations(clubId)
      .then((payload) => {
        if (!active) return;
        setClubName(payload.club_name);
        setFields(payload.fields);
        const first = payload.fields[0];
        setVenueKey(first?.venue_key ?? "");
        setTitle("");
        setError(payload.fields.length === 0 ? "This club has no home fields." : null);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setFields([]);
        const message = err instanceof Error ? err.message : "Failed to load fields";
        setError(message.includes("404") ? "Club not found" : message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [clubId]);

  const selected = fields.find((item) => item.venue_key === venueKey) ?? null;
  const backHref = clubId ? `/locations?club=${encodeURIComponent(clubId)}` : "/locations";

  function chooseField(nextKey: string) {
    setVenueKey(nextKey);
  }

  function toggleTag(tag: string) {
    setTags((current) => (current.includes(tag) ? current.filter((item) => item !== tag) : [...current, tag]));
  }

  const noteRequired = tipNoteRequired(category, placeId, title, address);

  async function saveTip() {
    if (!selected) return;
    if (!title.trim() || tipStars < 1 || (noteRequired && !review.trim())) {
      setTipError(noteRequired ? "Add a name, stars, and a note." : "Add a name and stars.");
      return;
    }
    if (needsTerms && !agreed) {
      setTipError("Agree to the Terms of Use.");
      return;
    }
    setSaving(true);
    setTipError(null);
    try {
      if (needsTerms) {
        await acceptTerms();
        setTermsAccepted(true);
      }
      await postRecommendation({
        venue_name: selected.venue_name,
        city: selected.city,
        state: selected.state,
        category,
        title: title.trim(),
        rating: tipStars,
        review_text: review.trim(),
        tags,
        place_id: matchesPlace(category) ? placeId : null,
        formatted_address: matchesPlace(category) && !placeId ? formatTipAddress(address) || null : null,
      });
      flushSync(() => {
        setCategory("HOTEL");
        setTitle("");
        setTipStars(0);
        setTags([]);
        setReview("");
        setPlaceId(null);
        setAddress(EMPTY_ADDRESS);
        setTipError(null);
        setAgreed(false);
        setSaving(false);
      });
      router.push(backHref);
    } catch (err: unknown) {
      setTipError(err instanceof Error ? err.message : "Could not add that tip.");
      setSaving(false);
    }
  }

  return (
    <div className="min-h-full bg-bone">
      <main className="mx-auto max-w-3xl px-4 py-6 sm:px-6 sm:py-8">
        <Link href={backHref} className="text-sm font-medium text-navy underline-offset-4 hover:underline">
          {clubName ? clubName : "Places"}
        </Link>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight text-navy">Add a family tip</h1>
        <p className="mt-1 text-sm text-stone-500">Pick one of this club’s fields, then add the tip. It shows with the other tips for those fields.</p>
        {loading ? (
          <div className="mt-6 flex items-center gap-2 text-sm text-stone-500">
            <LoaderCircle className="size-4 animate-spin" />
            Loading fields
          </div>
        ) : error ? (
          <p className="mt-6 text-sm text-ink">{error}</p>
        ) : account === null ? (
          <section className="mt-6 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
            <h2 className="text-lg font-semibold text-navy">Add a tip</h2>
            <Link
              href={signInHref(clubId ? `/locations/tip?club=${encodeURIComponent(clubId)}` : "/locations/tip")}
              className="mt-4 inline-flex rounded-full bg-gold px-3 py-1.5 text-sm font-medium text-navy"
            >
              Sign in to add a tip
            </Link>
          </section>
        ) : account === undefined ? (
          <p className="mt-6 text-sm text-stone-500">Loading</p>
        ) : (
          <form
            className="mt-6 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm"
            onSubmit={(event) => {
              event.preventDefault();
              void saveTip();
            }}
          >
            {fields.length > 1 ? (
              <label htmlFor="tip-field" className="block text-[10px] font-medium uppercase tracking-wide text-stone-400">
                Field
                <select
                  id="tip-field"
                  value={venueKey}
                  onChange={(event) => chooseField(event.target.value)}
                  data-tip-field
                  className={fieldClass}
                >
                  {fields.map((item) => (
                    <option key={item.venue_key} value={item.venue_key}>
                      {item.venue_name}
                      {item.city ? `, ${item.city}` : ""}
                      {item.state ? `, ${item.state}` : ""}
                    </option>
                  ))}
                </select>
              </label>
            ) : selected ? (
              <StaticFieldName name={selected.venue_name} city={selected.city} state={selected.state} />
            ) : null}
            <label htmlFor="club-tip-category" className="mt-3 block max-w-sm text-[10px] font-medium uppercase tracking-wide text-stone-400">
              Category
              <select
                id="club-tip-category"
                value={category}
                onChange={(event) => {
                  setCategory(event.target.value as TipCategory);
                  setPlaceId(null);
                  setAddress(EMPTY_ADDRESS);
                }}
                className={fieldClass}
              >
                {CATEGORIES.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <div className="mt-3">
              <PlaceNameInput
                id="club-tip-title"
                category={category}
                venue={selected}
                value={title}
                onChange={setTitle}
                placeId={placeId}
                onPlaceId={setPlaceId}
                address={address}
                onAddress={setAddress}
                className={fieldClass}
              />
            </div>
            <fieldset className="mt-3">
              <legend className="text-[10px] font-medium uppercase tracking-wide text-stone-400">Stars</legend>
              <div className="mt-1 flex gap-1">
                {[1, 2, 3, 4, 5].map((score) => (
                  <button
                    key={score}
                    type="button"
                    aria-label={`Stars ${score} out of 5`}
                    aria-pressed={tipStars === score}
                    onClick={() => setTipStars(score)}
                    className={`h-8 w-8 rounded-full border text-sm font-semibold ${
                      tipStars === score ? "border-gold bg-gold text-navy" : "border-stone-200 bg-white text-ink"
                    }`}
                  >
                    {score}
                  </button>
                ))}
              </div>
            </fieldset>
            <fieldset className="mt-3">
              <legend className="text-[10px] font-medium uppercase tracking-wide text-stone-400">Tags</legend>
              <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                {TIP_TAGS.map((tag) => (
                  <label key={tag} className="flex items-center gap-2 text-sm text-ink">
                    <input type="checkbox" checked={tags.includes(tag)} onChange={() => toggleTag(tag)} />
                    {tag}
                  </label>
                ))}
              </div>
            </fieldset>
            <CommentBox
              id="club-tip-review"
              label="Review"
              optional={!noteRequired}
              placeholder={TIP_PLACEHOLDER}
              value={review}
              onChange={setReview}
            />
            {needsTerms ? <TermsCheckbox id="club-tip-terms" checked={agreed} onChange={setAgreed} /> : null}
            {tipError ? <p className="mt-3 text-sm text-ink">{tipError}</p> : null}
            <button type="submit" disabled={saving || (needsTerms && !agreed)} className="mt-4 rounded-full bg-gold px-3 py-1.5 text-sm font-medium text-navy disabled:opacity-60">
              {saving ? "Saving" : "Add tip"}
            </button>
          </form>
        )}
      </main>
    </div>
  );
}
