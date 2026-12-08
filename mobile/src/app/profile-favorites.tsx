import { Stack, useRouter } from "expo-router";
import { useEffect } from "react";
import { Keyboard, ScrollView } from "react-native";

import { FavoritesEditor } from "@/components/FavoritesEditor";
import { SheetDoneButton } from "@/components/ui";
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
      <Stack.Screen options={{ title: "Favorites", headerRight: () => <SheetDoneButton onPress={close} /> }} />
      <ScrollView keyboardShouldPersistTaps="handled" style={{ flex: 1, backgroundColor: colors.bone }} contentContainerStyle={{ padding: 20, paddingBottom: 40 }}>
        <FavoritesEditor />
      </ScrollView>
    </>
  );
}
