import { Text, View } from "react-native";

import { eventKind, kindWord } from "@/lib/competitionKind";
import { colors } from "@/theme";

/** Showcase, Tournament, or Playoff. A conference game, including a missing kind, renders nothing. */
export function KindBadge({ kind }: { kind: string | null | undefined }) {
  const word = kindWord(kind) ?? kindWord(eventKind({ competition_kind: kind }));
  if (!word) return null;
  return (
    <View
      accessibilityLabel={word}
      style={{
        alignSelf: "flex-start",
        borderRadius: 999,
        borderWidth: 1,
        borderColor: colors.gold,
        backgroundColor: "#F2B70526",
        paddingHorizontal: 8,
        paddingVertical: 2,
      }}
    >
      <Text style={{ color: colors.navy, fontSize: 10, fontWeight: "800", letterSpacing: 0.6 }}>{word.toUpperCase()}</Text>
    </View>
  );
}
