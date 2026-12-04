import MaterialCommunityIcons from "@expo/vector-icons/MaterialCommunityIcons";
import { Text, View } from "react-native";

import type { TipCount } from "@/lib/tipCounts";
import { colors } from "@/theme";

/** Icon and count only. The category name stays on the accessibility label. */
export function TipCounts({
  tips,
  size = 14,
  countSize,
  spread = false,
}: {
  tips: TipCount[];
  size?: number;
  countSize?: number;
  spread?: boolean;
}) {
  return (
    <View
      style={{
        flexDirection: "row",
        flexWrap: "nowrap",
        alignItems: "center",
        justifyContent: spread ? "space-between" : "flex-start",
        alignSelf: spread ? "stretch" : undefined,
        gap: spread ? 0 : 12,
        marginTop: 8,
      }}
    >
      {tips.map((item) => (
        <View
          key={item.category}
          accessibilityLabel={`${item.count} ${item.label}`}
          style={{ flexDirection: "row", flexShrink: 0, alignItems: "center", gap: 4 }}
        >
          <MaterialCommunityIcons name={item.icon} size={size} color={colors.navy} />
          <Text style={{ color: colors.navy, fontWeight: "800", fontSize: countSize }}>{item.count}</Text>
        </View>
      ))}
    </View>
  );
}
