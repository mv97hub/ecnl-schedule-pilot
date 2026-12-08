import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Stack, useLocalSearchParams, useRouter, type Href } from "expo-router";
import { ScrollView } from "react-native";

import { AddRatingForm } from "@/components/AddRating";
import { Loading, Notice } from "@/components/ui";
import { fetchClubLocations } from "@/lib/api";
import { signInPath } from "@/lib/finishSignIn";
import { useAccount } from "@/store/account";
import { colors } from "@/theme";

function one(value: string | string[] | undefined): string | undefined {
  const raw = Array.isArray(value) ? value[0] : value;
  const text = raw?.trim();
  return text || undefined;
}

export default function AddRatingScreen() {
  const params = useLocalSearchParams<{ club?: string }>();
  const clubId = one(params.club);
  const token = useAccount((state) => state.token);
  const sessionToken = token && token !== "preview" ? token : null;
  const router = useRouter();
  const client = useQueryClient();
  const locations = useQuery({
    queryKey: ["locations", "club", clubId, Boolean(token)],
    queryFn: () => fetchClubLocations(clubId!, token),
    enabled: Boolean(clubId && sessionToken),
  });

  function backToRatings() {
    // Opened from Places → Ratings. Saving leaves the form and refreshes that tab.
    void client.invalidateQueries({ queryKey: ["locations", "club"] });
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)/places" as Href);
  }

  return (
    <>
      <Stack.Screen options={{ title: "Add a rating", headerBackTitle: "Back" }} />
      <ScrollView
        style={{ flex: 1, backgroundColor: colors.bone }}
        contentContainerStyle={{ padding: 16, paddingBottom: 32 }}
        keyboardShouldPersistTaps="handled"
      >
        {!clubId ? <Notice title="Club unavailable" body="Open Add a rating from a club's Ratings tab." /> : null}
        {clubId && !sessionToken ? (
          <Notice
            title="Sign in to rate"
            body="Ratings need an account."
            action="Sign in"
            onAction={() => router.push(signInPath(`/places?club=${encodeURIComponent(clubId)}`) as Href)}
          />
        ) : null}
        {sessionToken && locations.isPending ? <Loading label="Loading fields" /> : null}
        {sessionToken && locations.isError ? (
          <Notice title="Fields unavailable" body="Could not load this club's fields." action="Try again" onAction={() => void locations.refetch()} />
        ) : null}
        {sessionToken && locations.data ? (
          <AddRatingForm key={clubId} fields={locations.data.fields} token={sessionToken} onSaved={backToRatings} />
        ) : null}
      </ScrollView>
    </>
  );
}
