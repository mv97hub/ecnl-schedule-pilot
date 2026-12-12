import { Stack, useRouter } from "expo-router";
import { useEffect } from "react";
import { Keyboard, ScrollView, View } from "react-native";

import { FavoritesEditor } from "@/components/FavoritesEditor";
import { GoldButton, OutlineButton } from "@/components/ui";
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
      <Stack.Screen options={{ title: "Favorites", headerBackVisible: false }} />
      <ScrollView keyboardShouldPersistTaps="handled" style={{ flex: 1, backgroundColor: colors.bone }} contentContainerStyle={{ padding: 20, paddingBottom: 40, gap: 16 }}>
        <FavoritesEditor />
        <View style={{ flexDirection: "row", gap: 8 }}>
          <View style={{ flex: 1 }}>
            <OutlineButton label="Back" onPress={close} />
          </View>
          <View style={{ flex: 1 }}>
            <GoldButton label="Done" onPress={close} />
          </View>
        </View>
      </ScrollView>
    </>
  );
}
