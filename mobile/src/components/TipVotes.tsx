import FontAwesome from "@expo/vector-icons/FontAwesome";
import { Text, View } from "react-native";

import { Hit } from "@/components/ui";
import { colors } from "@/theme";
import type { TipVote } from "@/lib/types";

export function TipVotes({
  upvotes,
  downvotes,
  mine,
  pending,
  onVote,
}: {
  upvotes: number;
  downvotes: number;
  mine: TipVote | null;
  pending?: boolean;
  onVote: (choice: TipVote) => void;
}) {
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
      <VoteButton choice="up" count={upvotes} pressed={mine === "up"} pending={pending} onVote={onVote} />
      <VoteButton choice="down" count={downvotes} pressed={mine === "down"} pending={pending} onVote={onVote} />
    </View>
  );
}

function VoteButton({
  choice,
  count,
  pressed,
  pending,
  onVote,
}: {
  choice: TipVote;
  count: number;
  pressed: boolean;
  pending?: boolean;
  onVote: (choice: TipVote) => void;
}) {
  const label = choice === "up" ? "Thumbs up" : "Thumbs down";
  return (
    <Hit
      label={`${label}, ${count}`}
      disabled={pending}
      pressed={pressed}
      onPress={() => onVote(choice)}
      style={{
        flexDirection: "row",
        alignItems: "center",
        gap: 6,
        minHeight: 44,
        paddingHorizontal: 12,
        borderRadius: 22,
        borderWidth: 1,
        borderColor: pressed ? colors.gold : colors.line,
        backgroundColor: pressed ? "#FBF3D0" : colors.white,
      }}
    >
      <FontAwesome name={choice === "up" ? "thumbs-up" : "thumbs-down"} size={14} color={colors.navy} />
      <Text style={{ color: colors.navy, fontWeight: "800" }}>{count}</Text>
    </Hit>
  );
}
