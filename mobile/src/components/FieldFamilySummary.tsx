import FontAwesome from "@expo/vector-icons/FontAwesome";
import { ScrollView, Text, View } from "react-native";

import { TipCounts } from "@/components/TipCounts";
import { Hit } from "@/components/ui";
import { FAMILY_TIP_EMPTY, familyTile } from "@/lib/fieldFamily";
import { scoreText } from "@/lib/placeCopy";
import { tipCounts } from "@/lib/tipCounts";
import type { LocationDetail } from "@/lib/types";
import { colors } from "@/theme";

export function FieldFamilySummary({
  detail,
  pending,
  onEmpty,
}: {
  detail: LocationDetail | null;
  pending: boolean;
  onEmpty: () => void;
}) {
  if (pending && !detail) return null;
  const tile = familyTile(detail);
  if (tile.kind === "empty") {
    return (
      <Hit label={FAMILY_TIP_EMPTY} onPress={onEmpty}>
        <Text style={{ color: colors.secondary, textDecorationLine: "underline" }}>{FAMILY_TIP_EMPTY}</Text>
      </Hit>
    );
  }
  return (
    <View style={{ marginTop: 8 }}>
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        contentContainerStyle={{ flexDirection: "row", flexWrap: "nowrap", gap: 12, alignItems: "center" }}
      >
        {tile.ratings.map((item) => (
          <View
            key={item.key}
            accessibilityLabel={`${item.label} ${scoreText(item.value)}`}
            style={{ flexDirection: "row", flexWrap: "nowrap", alignItems: "center", gap: 4 }}
          >
            <Text numberOfLines={1} style={{ color: colors.secondary, fontSize: 12 }}>{item.label}</Text>
            <Text style={{ color: colors.navy, fontWeight: "800" }}>{scoreText(item.value)}</Text>
            <FontAwesome name="star" size={12} color={item.value == null ? colors.line : colors.gold} />
          </View>
        ))}
      </ScrollView>
      {tile.tips == null ? (
        <Hit label={FAMILY_TIP_EMPTY} onPress={onEmpty}>
          <Text style={{ color: colors.secondary, marginTop: 8, textDecorationLine: "underline" }}>{FAMILY_TIP_EMPTY}</Text>
        </Hit>
      ) : (
        <TipCounts tips={tipCounts(detail?.recommendations ?? [])} />
      )}
    </View>
  );
}
