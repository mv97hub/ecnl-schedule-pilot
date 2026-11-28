import FontAwesome from "@expo/vector-icons/FontAwesome";
import { Text, View } from "react-native";

import type { MapPoint } from "@/components/fieldMap";
import { colors } from "@/theme";

const KIND_COLOR = {
  field: colors.navy,
  star: colors.gold,
  stay: colors.win,
  eat: colors.loss,
  do: colors.draw,
} as const;

/** Field and home pins keep a number or a star. Saved places use their own icon. */
export function MapPinFace({ point, focused }: { point: MapPoint; focused: boolean }) {
  const saved = point.kind === "stay" || point.kind === "eat" || point.kind === "do";
  const color = focused ? colors.gold : KIND_COLOR[point.kind];
  const ink = point.kind === "star" || focused ? colors.navy : colors.white;
  return (
    <View
      style={{
        minWidth: saved ? 32 : 28,
        height: saved ? 32 : 28,
        paddingHorizontal: saved ? 0 : 6,
        borderRadius: 16,
        backgroundColor: color,
        borderWidth: point.kind === "star" || focused ? 2 : 0,
        borderColor: colors.navy,
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      {point.kind === "stay" ? <FontAwesome name="bed" size={14} color={ink} /> : null}
      {point.kind === "eat" ? <FontAwesome name="cutlery" size={14} color={ink} /> : null}
      {point.kind === "do" ? <FontAwesome name="map-marker" size={16} color={ink} /> : null}
      {point.kind === "star" ? <Text style={{ color: ink, fontWeight: "800" }}>★</Text> : null}
      {point.kind === "field" ? <Text style={{ color: ink, fontWeight: "800" }}>{point.number ?? ""}</Text> : null}
    </View>
  );
}
