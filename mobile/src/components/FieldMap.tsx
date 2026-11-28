import { useMemo } from "react";
import { View } from "react-native";
import MapView, { Marker } from "react-native-maps";

import { mapRegion, type MapPoint } from "@/components/fieldMap";
import { MapPinFace } from "@/components/MapPinFace";
import { colors } from "@/theme";

/** Apple Maps on iOS. Android uses FieldMap.android.tsx and does not mount this view. */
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
  const region = useMemo(() => mapRegion(points), [points]);
  if (!region) {
    return <View style={{ height, borderRadius: 16, backgroundColor: colors.line }} />;
  }
  return (
    <MapView style={{ height, borderRadius: 16 }} region={region} rotateEnabled={false} pitchEnabled={false}>
      {points.map((point) => (
        <Marker
          key={point.id}
          coordinate={{ latitude: point.latitude, longitude: point.longitude }}
          title={point.label}
          anchor={{ x: 0.5, y: 0.5 }}
          onPress={() => onSelect(point.id)}
        >
          <MapPinFace point={point} focused={point.id === focusId} />
        </Marker>
      ))}
    </MapView>
  );
}
