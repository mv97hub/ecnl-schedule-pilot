import { Stack, useRouter } from "expo-router";
import { useEffect } from "react";
import { Keyboard, ScrollView } from "react-native";

import { FavoritesEditor } from "@/components/FavoritesEditor";
import { GoldButton } from "@/components/ui";
import { retryFavoriteSync } from "@/lib/accountFavorites";
import { colors } from "@/theme";

export default function ProfileFavorites() {
  const router = useRouter();
  useEffect(() => {
    retryFavoriteSync();
  }, []);

  function close() {
    Keyboard.dismiss();
    router.back();
  }

  return (
    <>
      <Stack.Screen options={{ title: "Favorites" }} />
      <ScrollView keyboardShouldPersistTaps="handled" style={{ flex: 1, backgroundColor: colors.bone }} contentContainerStyle={{ padding: 20, paddingBottom: 40, gap: 16 }}>
        <FavoritesEditor />
        <GoldButton label="Done" onPress={close} />
      </ScrollView>
    </>
  );
}
