import { useQueryClient } from "@tanstack/react-query";
import { useFocusEffect } from "expo-router";
import { useCallback } from "react";
import { View } from "react-native";

import { SignedInHome } from "@/components/SignedInHome";
import { Loading } from "@/components/ui";
import { useAccount } from "@/store/account";
import { useFavorites } from "@/store/favorites";
import { colors } from "@/theme";

/** One home for a session and for teams saved on this phone. Favorites stay on the device. */
export default function HomeScreen() {
  const token = useAccount((state) => state.token);
  const ready = useAccount((state) => state.ready);
  const queryClient = useQueryClient();
  useFocusEffect(
    useCallback(() => {
      if (!useFavorites.getState().hydrated) return;
      void queryClient.invalidateQueries({ queryKey: ["weekend"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    }, [queryClient]),
  );
  if (!ready) {
    return (
      <View style={{ flex: 1, backgroundColor: colors.bone, justifyContent: "center" }}>
        <Loading />
      </View>
    );
  }
  return <SignedInHome token={token} />;
}
