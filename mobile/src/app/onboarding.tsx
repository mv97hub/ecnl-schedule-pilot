import { useRouter } from "expo-router";
import { Keyboard, ScrollView, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { FavoritesEditor } from "@/components/FavoritesEditor";
import { GoldButton, LegalLinks } from "@/components/ui";
import { useFavorites } from "@/store/favorites";
import { APP_DESCRIPTION, colors } from "@/theme";

export default function Onboarding() {
  const complete = useFavorites((state) => state.completeOnboarding);
  const router = useRouter();

  function finish() {
    Keyboard.dismiss();
    complete();
    router.replace("/(tabs)");
  }

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: colors.bone }}>
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ padding: 20, gap: 16, paddingBottom: 40 }}>
        <Text style={{ color: colors.navy, fontSize: 34, fontWeight: "800" }}>Premier Gameday HQ</Text>
        <Text style={{ color: colors.ink, fontSize: 18, fontWeight: "700" }}>Pick a favorite club and up to 4 teams.</Text>
        <FavoritesEditor />
        <GoldButton label="Done" onPress={finish} />
        <View>
          <Text style={{ color: colors.secondary, fontSize: 16, lineHeight: 22 }}>{APP_DESCRIPTION}</Text>
          <LegalLinks />
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}
