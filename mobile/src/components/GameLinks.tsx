import FontAwesome from "@expo/vector-icons/FontAwesome";
import { useRouter, type Href } from "expo-router";
import { useState, type ComponentProps } from "react";
import { Text, View } from "react-native";

import { Hit } from "@/components/ui";
import { fetchTeams } from "@/lib/api";
import { clubPlacesPath, placePath } from "@/lib/finishSignIn";
import { useSession } from "@/store/session";
import { colors } from "@/theme";

const clubKeys = new Map<number, string | null>();

async function clubKeyForTeam(id: number): Promise<string | null> {
  if (clubKeys.has(id)) return clubKeys.get(id) ?? null;
  const rows = await fetchTeams({ ids: [id] });
  const row = rows[0];
  const key = row ? row.club_key || (row.club_id != null ? String(row.club_id) : null) : null;
  clubKeys.set(id, key);
  return key;
}

export function GameLinks({
  place,
  teamId,
  opponentId,
  side,
}: {
  place: { venueKey?: string | null; venueName: string; city: string; state: string };
  teamId: number;
  opponentId: number;
  side: "home" | "away";
}) {
  const router = useRouter();
  const setMatchup = useSession((state) => state.setMatchup);
  const setViewedClubId = useSession((state) => state.setViewedClubId);
  const [openingClub, setOpeningClub] = useState(false);
  const [openingPlace, setOpeningPlace] = useState(false);

  async function openPlace() {
    if (openingPlace) return;
    setOpeningPlace(true);
    try {
      const ownerId = side === "away" ? opponentId : teamId;
      const key = await clubKeyForTeam(ownerId);
      if (key) {
        router.push(clubPlacesPath(key) as Href);
        return;
      }
      router.push(placePath(place) as Href);
    } finally {
      setOpeningPlace(false);
    }
  }

  function openMatchup() {
    setMatchup("a", teamId);
    setMatchup("b", opponentId);
    router.push("/matchup");
  }

  async function openClub() {
    if (openingClub) return;
    setOpeningClub(true);
    try {
      const key = await clubKeyForTeam(opponentId);
      if (!key) return;
      setViewedClubId(key);
      router.push("/club");
    } finally {
      setOpeningClub(false);
    }
  }

  return (
    <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-around" }}>
      <LinkIcon name="map-marker" label="Places" onPress={() => void openPlace()} disabled={openingPlace} />
      <LinkIcon name="exchange" label="Match-up" onPress={openMatchup} />
      <LinkIcon name="shield" label="Club" onPress={() => void openClub()} disabled={openingClub} />
    </View>
  );
}

function LinkIcon({
  name,
  label,
  onPress,
  disabled,
}: {
  name: ComponentProps<typeof FontAwesome>["name"];
  label: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  return (
    <Hit label={label} onPress={onPress} disabled={disabled} style={{ minWidth: 72, alignItems: "center" }}>
      <FontAwesome name={name} size={18} color={colors.navy} />
      <Text style={{ color: colors.navy, fontSize: 11, fontWeight: "700", marginTop: 2 }}>{label}</Text>
    </Hit>
  );
}
