import FontAwesome from "@expo/vector-icons/FontAwesome";
import { Text, View } from "react-native";

import { TipCounts } from "@/components/TipCounts";
import { familyTile } from "@/lib/fieldFamily";
import { scoreText } from "@/lib/placeCopy";
import { tipCounts } from "@/lib/tipCounts";
import type { LocationDetail } from "@/lib/types";
import { colors } from "@/theme";

export function FieldFamilySummary({
  detail,
  pending,
}: {
  detail: LocationDetail | null;
  pending: boolean;
}) {
  if (pending && !detail) return null;
  const tile = familyTile(detail);
  return (
    <View style={{ marginTop: 8 }}>
      <View style={{ flexDirection: "row", flexWrap: "wrap", columnGap: 12, rowGap: 4 }}>
        {tile.ratings.map((item) => (
          <View
            key={item.key}
            accessibilityLabel={`${item.label} ${scoreText(item.value)}`}
            style={{ flexDirection: "row", flexShrink: 0, alignItems: "center", gap: 4 }}
          >
            <Text style={{ color: colors.secondary, fontSize: 12 }}>{item.label}</Text>
            <Text style={{ color: colors.navy, fontWeight: "800" }}>{scoreText(item.value)}</Text>
            <FontAwesome name="star" size={12} color={item.value == null ? colors.line : colors.gold} />
          </View>
        ))}
      </View>
      <TipCounts tips={tipCounts(detail?.recommendations ?? [])} spread />
    </View>
  );
}
