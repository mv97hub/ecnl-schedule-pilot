import FontAwesome from "@expo/vector-icons/FontAwesome";
import { type ComponentProps } from "react";
import { ScrollView, Text, View } from "react-native";

import { Hit } from "@/components/ui";
import { FAMILY_TIP_EMPTY, familyTile, type FamilyTipCount } from "@/lib/fieldFamily";
import { scoreText } from "@/lib/placeCopy";
import type { LocationDetail, TipCategory } from "@/lib/types";
import { colors } from "@/theme";

const TIP_ICONS: Record<TipCategory, ComponentProps<typeof FontAwesome>["name"]> = {
  HOTEL: "bed",
  RESTAURANT: "cutlery",
  SIDELINE_TIP: "car",
  COFFEE_GAP: "coffee",
  ACTIVITY: "ticket",
};

function TipCounts({ tips }: { tips: FamilyTipCount[] }) {
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12, marginTop: 8 }}>
      {tips.map((item) => (
        <View key={item.category} accessibilityLabel={`${item.count} ${item.label}`} style={{ alignItems: "center", minWidth: 64 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 4 }}>
            <FontAwesome name={TIP_ICONS[item.category]} size={14} color={colors.navy} />
            <Text style={{ color: colors.navy, fontWeight: "800" }}>{item.count}</Text>
          </View>
          <Text style={{ color: colors.ink, fontSize: 11, marginTop: 2, textAlign: "center" }}>{item.label}</Text>
        </View>
      ))}
    </View>
  );
}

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
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 12, alignItems: "center" }}>
        {tile.ratings.map((item) => (
          <View
            key={item.key}
            accessibilityLabel={`${item.label} ${scoreText(item.value)}`}
            style={{ flexDirection: "row", alignItems: "center", gap: 4 }}
          >
            <Text style={{ color: colors.secondary, fontSize: 12 }}>{item.label}</Text>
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
        <TipCounts tips={tile.tips} />
      )}
    </View>
  );
}
