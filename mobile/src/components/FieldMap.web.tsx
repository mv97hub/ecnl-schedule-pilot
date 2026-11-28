import { View } from "react-native";

import { mapRegion, type MapPoint } from "@/components/fieldMap";
import { MapPinFace } from "@/components/MapPinFace";
import { Hit } from "@/components/ui";

/** Web stand-in. The device build uses the native map in FieldMap.tsx. */
export function FieldMap({
  points,
  focusId,
  onSelect,
  height,
}: {
  points: MapPoint[];
  focusId: string | null;
  onSelect: (id: string) => void;
  height: number;
}) {
  const region = mapRegion(points);
  return (
    <View style={{ height, borderRadius: 16, backgroundColor: "#D7E3D0", overflow: "hidden" }}>
      {region
        ? points.map((point) => {
            const left = ((point.longitude - (region.longitude - region.longitudeDelta / 2)) / region.longitudeDelta) * 100;
            const top = ((region.latitude + region.latitudeDelta / 2 - point.latitude) / region.latitudeDelta) * 100;
            const focused = point.id === focusId;
            return (
              <Hit
                key={point.id}
                label={point.label}
                onPress={() => onSelect(point.id)}
                style={{
                  position: "absolute",
                  left: `${Math.min(92, Math.max(4, left))}%`,
                  top: `${Math.min(88, Math.max(6, top))}%`,
                  minWidth: 44,
                  minHeight: 44,
                  marginLeft: -22,
                  marginTop: -22,
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                <MapPinFace point={point} focused={focused} />
              </Hit>
            );
          })
        : null}
    </View>
  );
}
