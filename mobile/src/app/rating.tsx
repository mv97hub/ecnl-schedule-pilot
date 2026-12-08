import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Stack, useLocalSearchParams, useRouter, type Href } from "expo-router";
import { ScrollView } from "react-native";

import { AddRatingForm } from "@/components/AddRating";
import { Loading, Notice } from "@/components/ui";
import { fetchClubLocations } from "@/lib/api";
import { placePath, signInPath } from "@/lib/finishSignIn";
import { useAccount } from "@/store/account";
import { colors } from "@/theme";

function one(value: string | string[] | undefined): string | undefined {
  const raw = Array.isArray(value) ? value[0] : value;
  const text = raw?.trim();
  return text || undefined;
}

export default function AddRatingScreen() {
  const params = useLocalSearchParams<{
    club?: string;
    venue_key?: string;
    venue_name?: string;
    city?: string;
    state?: string;
    club_name?: string;
    logo_url?: string;
  }>();
  const clubId = one(params.club);
  const venueKey = one(params.venue_key);
  const venueName = one(params.venue_name);
  const city = one(params.city);
  const state = one(params.state);
  const field = venueName && city && state ? { venue_key: venueKey || venueName, venue_name: venueName, city, state } : null;
  const token = useAccount((state) => state.token);
  const sessionToken = token && token !== "preview" ? token : null;
  const router = useRouter();
  const client = useQueryClient();
  const locations = useQuery({
    queryKey: ["locations", "club", clubId, Boolean(token)],
    queryFn: () => fetchClubLocations(clubId!, token),
    enabled: Boolean(clubId && sessionToken && !field),
  });

  function backToRatings() {
    // Saving leaves the form and returns to the Ratings tab that opened it.
    void client.invalidateQueries({ queryKey: ["locations", "club"] });
    void client.invalidateQueries({ queryKey: ["locations", "detail"] });
    if (router.canGoBack()) router.back();
    else if (field) {
      router.replace(
        `${placePath({
          venueKey,
          venueName: field.venue_name,
          city: field.city,
          state: field.state,
          clubName: one(params.club_name),
          logoUrl: one(params.logo_url),
        })}&tab=ratings` as Href,
      );
    } else router.replace("/(tabs)/places" as Href);
  }

  return (
    <>
      <Stack.Screen options={{ title: "Add a rating", headerBackTitle: "Back" }} />
      <ScrollView
        style={{ flex: 1, backgroundColor: colors.bone }}
        contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
        keyboardShouldPersistTaps="handled"
      >
        {!field && !clubId ? <Notice title="Club unavailable" body="Open Add a rating from a club's Ratings tab." /> : null}
        {!field && clubId && !sessionToken ? (
          <Notice
            title="Sign in to rate"
            body="Ratings need an account."
            action="Sign in"
            onAction={() => router.push(signInPath(`/places?club=${encodeURIComponent(clubId)}`) as Href)}
          />
        ) : null}
        {field && !sessionToken ? (
          <Notice
            title="Sign in to rate"
            body="Ratings need an account."
            action="Sign in"
            onAction={() =>
              router.push(
                signInPath(
                  `${placePath({
                    venueKey,
                    venueName: field.venue_name,
                    city: field.city,
                    state: field.state,
                    clubName: one(params.club_name),
                    logoUrl: one(params.logo_url),
                  })}&tab=ratings`,
                ) as Href,
              )
            }
          />
        ) : null}
        {!field && sessionToken && locations.isPending ? <Loading label="Loading fields" /> : null}
        {!field && sessionToken && locations.isError ? (
          <Notice title="Fields unavailable" body="Could not load this club's fields." action="Try again" onAction={() => void locations.refetch()} />
        ) : null}
        {field && sessionToken ? (
          <AddRatingForm key={field.venue_key} fields={[field]} token={sessionToken} onSaved={backToRatings} />
        ) : null}
        {!field && sessionToken && locations.data ? (
          <AddRatingForm key={clubId} fields={locations.data.fields} token={sessionToken} onSaved={backToRatings} />
        ) : null}
      </ScrollView>
    </>
  );
}
