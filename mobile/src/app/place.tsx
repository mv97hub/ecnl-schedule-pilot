import { Stack, useLocalSearchParams } from "expo-router";
import { ScrollView } from "react-native";

import { PlaceDetail } from "@/components/PlaceDetail";
import { colors } from "@/theme";

function one(value: string | string[] | undefined): string | undefined {
  const raw = Array.isArray(value) ? value[0] : value;
  const text = raw?.trim();
  return text || undefined;
}

export default function PlaceScreen() {
  const params = useLocalSearchParams<{
    venue_key?: string;
    venue_name?: string;
    city?: string;
    state?: string;
    tip?: string;
    draft?: string;
    club_name?: string;
    logo_url?: string;
  }>();
  return (
    <>
      <Stack.Screen options={{ title: "Field", headerBackTitle: "Back" }} />
      <ScrollView style={{ flex: 1, backgroundColor: colors.bone }} contentContainerStyle={{ padding: 16, paddingBottom: 32 }} keyboardShouldPersistTaps="handled">
        <PlaceDetail
          venueKey={one(params.venue_key)}
          venueName={one(params.venue_name)}
          city={one(params.city)}
          state={one(params.state)}
          startTip={one(params.tip) === "1"}
          tipDraft={one(params.draft)}
          clubName={one(params.club_name)}
          logoUrl={one(params.logo_url)}
        />
      </ScrollView>
    </>
  );
}
