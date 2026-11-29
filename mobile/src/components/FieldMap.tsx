import { useEffect, useRef, useState } from "react";
import { View } from "react-native";
import MapView, { Marker } from "react-native-maps";

import { mapRegion, type MapPoint } from "@/components/fieldMap";
import { MapPinFace } from "@/components/MapPinFace";
import { colors } from "@/theme";

function pointSignature(points: MapPoint[]): string {
  return points.map((point) => `${point.latitude},${point.longitude}`).join("|");
}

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
  const mapRef = useRef<MapView>(null);
  const signature = pointSignature(points);
  const region = mapRegion(points);
  const [tracking, setTracking] = useState(true);

  useEffect(() => {
    setTracking(true);
    const stopTracking = setTimeout(() => setTracking(false), 500);
    return () => clearTimeout(stopTracking);
  }, [signature, focusId]);

  useEffect(() => {
    if (!region) return;
    const frame = () => mapRef.current?.animateToRegion(region, 0);
    const frameNow = setTimeout(frame, 0);
    // Custom marker views can pull the camera out to a state view after the first layout.
    const frameAfter = setTimeout(frame, 650);
    return () => {
      clearTimeout(frameNow);
      clearTimeout(frameAfter);
    };
  }, [signature]);

  if (!region) {
    return <View style={{ height, borderRadius: 16, backgroundColor: colors.line }} />;
  }
  return (
    <MapView
      ref={mapRef}
      style={{ height, borderRadius: 16 }}
      initialRegion={region}
      onMapReady={() => mapRef.current?.animateToRegion(region, 0)}
      rotateEnabled={false}
      pitchEnabled={false}
    >
      {points.map((point) => (
        <Marker
          key={point.id}
          coordinate={{ latitude: point.latitude, longitude: point.longitude }}
          title={point.label}
          anchor={{ x: 0.5, y: 0.5 }}
          tracksViewChanges={tracking}
          onPress={() => onSelect(point.id)}
        >
          <MapPinFace point={point} focused={point.id === focusId} />
        </Marker>
      ))}
    </MapView>
  );
}
