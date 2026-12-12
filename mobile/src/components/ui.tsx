import FontAwesome from "@expo/vector-icons/FontAwesome";
import { useRouter } from "expo-router";
import { useState, type ReactNode } from "react";
import { ActivityIndicator, Image, Linking, Pressable, Text, View, type GestureResponderEvent, type StyleProp, type TextStyle, type ViewStyle } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { websiteOrigin } from "@/lib/api";
import { timeAgo } from "@/lib/present";
import { colors, resultColor } from "@/theme";

/** Person icon that opens the Preferences modal. White on navy headers; pass navy on a light bar. */
export function PreferencesButton({ color = colors.white }: { color?: string }) {
  const router = useRouter();
  return (
    <Hit label="Preferences" onPress={() => router.push("/favorites")} style={{ minWidth: 44, alignItems: "center" }}>
      <FontAwesome name="user" size={22} color={color} />
    </Hit>
  );
}

export function Crest({ uri, name, size = 40 }: { uri?: string | null; name: string; size?: number }) {
  const [failed, setFailed] = useState(false);
  const initials = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
  if (uri && !failed) {
    return (
      <Image
        source={{ uri }}
        accessibilityLabel=""
        onError={() => setFailed(true)}
        style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: colors.white }}
      />
    );
  }
  return (
    <View style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: colors.line, alignItems: "center", justifyContent: "center" }}>
      <Text style={{ color: colors.ink, fontWeight: "700", fontSize: Math.max(12, size * 0.32) }}>{initials || "?"}</Text>
    </View>
  );
}

/**
 * Shared navy bar for the main tabs. The profile control sits on the title row.
 * Pass logoName only when a club or team is the subject; an empty subject has no crest slot.
 */
export function NavyHeader({
  title,
  subtitle,
  logoUri,
  logoName,
  trailing,
  leading,
  paddingBottom = 18,
  gap = 8,
  children,
}: {
  title: string;
  subtitle?: string | null;
  logoUri?: string | null;
  logoName?: string | null;
  trailing?: ReactNode;
  /** Sits in front of the crest. Tab screens leave this empty. */
  leading?: ReactNode;
  paddingBottom?: number;
  gap?: number;
  children?: ReactNode;
}) {
  const insets = useSafeAreaInsets();
  const subject = logoName?.trim() ?? "";
  return (
    <View style={{ backgroundColor: colors.navy, paddingTop: insets.top + 16, paddingHorizontal: 20, paddingBottom, gap: children ? gap : 0 }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
        {leading}
        {subject ? <Crest uri={logoUri} name={subject} size={52} /> : null}
        <View style={{ flex: 1 }}>
          {title ? <Text style={{ color: colors.white, fontSize: 24, fontWeight: "800" }}>{title}</Text> : null}
          {subtitle ? <Text style={{ color: "rgba(255,255,255,0.8)" }}>{subtitle}</Text> : null}
        </View>
        {trailing ?? <PreferencesButton />}
      </View>
      {children}
    </View>
  );
}

export function ResultBadge({ result, score }: { result: "W" | "D" | "L"; score?: string | null }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
      <View style={{ minWidth: 28, minHeight: 28, borderRadius: 8, backgroundColor: resultColor(result), alignItems: "center", justifyContent: "center", paddingHorizontal: 6 }}>
        <Text style={{ color: colors.white, fontWeight: "800" }}>{result}</Text>
      </View>
      {score ? <Text style={{ color: colors.ink, fontWeight: "700", fontVariant: ["tabular-nums"] }}>{score}</Text> : null}
    </View>
  );
}

export function Hit({
  label,
  onPress,
  onPressIn,
  onPressOut,
  onTouchStart,
  onTouchMove,
  children,
  style,
  disabled,
  pressed,
  pressRetentionOffset,
}: {
  label: string;
  onPress: () => void;
  onPressIn?: () => void;
  onPressOut?: () => void;
  onTouchStart?: (event: GestureResponderEvent) => void;
  onTouchMove?: (event: GestureResponderEvent) => void;
  children: ReactNode;
  style?: StyleProp<ViewStyle>;
  disabled?: boolean;
  pressed?: boolean;
  /** Extra distance outside the row that still counts as the same press after a small shift. */
  pressRetentionOffset?: number;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: !!disabled, selected: !!pressed }}
      disabled={disabled}
      onPress={onPress}
      onPressIn={onPressIn}
      onPressOut={onPressOut}
      onTouchStart={onTouchStart}
      onTouchMove={onTouchMove}
      pressRetentionOffset={pressRetentionOffset}
      style={({ pressed }) => [{ minHeight: 44, justifyContent: "center", opacity: disabled ? 0.4 : pressed ? 0.7 : 1 }, style]}
    >
      {children}
    </Pressable>
  );
}

export function GoldButton({ label, onPress, disabled }: { label: string; onPress: () => void; disabled?: boolean }) {
  return (
    <Hit label={label} onPress={onPress} disabled={disabled} style={{ backgroundColor: colors.gold, borderRadius: 12, paddingHorizontal: 16, alignItems: "center" }}>
      <Text style={{ color: colors.navy, fontWeight: "800", fontSize: 16 }}>{label}</Text>
    </Hit>
  );
}

/** Small gold pill for the top right of a sheet. Navy text on gold (#F2B705). */
export function SheetDoneButton({ onPress }: { onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="Done"
      onPress={onPress}
      hitSlop={8}
      style={{ minHeight: 44, justifyContent: "center", paddingLeft: 8 }}
    >
      <View style={{ backgroundColor: colors.gold, borderRadius: 999, paddingHorizontal: 12, paddingVertical: 5 }}>
        <Text style={{ color: colors.navy, fontSize: 15, fontWeight: "800" }}>Done</Text>
      </View>
    </Pressable>
  );
}

export function OutlineButton({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <Hit label={label} onPress={onPress} style={{ borderRadius: 12, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.white, paddingHorizontal: 14, alignItems: "center" }}>
      <Text style={{ color: colors.navy, fontWeight: "700" }}>{label}</Text>
    </Hit>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  idleColor = colors.ink,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  /** Unselected label color. Defaults to ink, matching Schedules and Tables. */
  idleColor?: string;
}) {
  return (
    <View style={{ flexDirection: "row", backgroundColor: colors.white, borderRadius: 12, borderWidth: 1, borderColor: colors.line, padding: 4, gap: 4 }}>
      {options.map((option) => {
        const selected = option.value === value;
        return (
          <Pressable
            key={option.value}
            accessibilityRole="button"
            accessibilityState={{ selected }}
            onPress={() => onChange(option.value)}
            style={{ flex: 1, minHeight: 40, borderRadius: 9, alignItems: "center", justifyContent: "center", backgroundColor: selected ? colors.navy : colors.white, paddingHorizontal: 2 }}
          >
            <Text numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.75} style={{ color: selected ? colors.white : idleColor, fontWeight: "700", textAlign: "center" }}>
              {option.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

export function Chip({ label, selected, onPress, style }: { label: string; selected?: boolean; onPress: () => void; style?: StyleProp<ViewStyle> }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ selected: !!selected }}
      onPress={onPress}
      style={[
        { minHeight: 44, paddingHorizontal: 14, borderRadius: 22, alignItems: "center", justifyContent: "center", flexDirection: "row", backgroundColor: selected ? colors.navy : colors.white, borderWidth: 1, borderColor: selected ? colors.navy : colors.line },
        style,
      ]}
    >
      <Text numberOfLines={1} style={{ color: selected ? colors.white : colors.ink, fontWeight: "700", flexShrink: 1 }}>{label}</Text>
    </Pressable>
  );
}

export function Card({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  return <View style={[{ backgroundColor: colors.white, borderRadius: 16, borderWidth: 1, borderColor: colors.line, padding: 16 }, style]}>{children}</View>;
}

export function Loading({ label = "Loading the published schedule" }: { label?: string }) {
  return (
    <View style={{ padding: 32, alignItems: "center", gap: 12 }}>
      <ActivityIndicator color={colors.navy} />
      <Text style={{ color: colors.secondary }}>{label}</Text>
    </View>
  );
}

export function Notice({ title, body, action, onAction }: { title: string; body: string; action?: string; onAction?: () => void }) {
  return (
    <Card>
      <Text style={{ color: colors.ink, fontSize: 18, fontWeight: "800" }}>{title}</Text>
      <Text style={{ color: colors.secondary, marginTop: 6, lineHeight: 20 }}>{body}</Text>
      {action && onAction ? (
        <View style={{ marginTop: 12 }}>
          <GoldButton label={action} onPress={onAction} />
        </View>
      ) : null}
    </Card>
  );
}

export function openSitePage(path: string): void {
  Linking.openURL(`${websiteOrigin()}${path}`).catch(() => undefined);
}

export function LegalLinks() {
  return (
    <View style={{ flexDirection: "row", gap: 24 }}>
      <Hit label="Privacy" onPress={() => openSitePage("/privacy")}>
        <Text style={{ color: colors.navy, fontSize: 14, fontWeight: "700" }}>Privacy</Text>
      </Hit>
      <Hit label="Support" onPress={() => openSitePage("/support")}>
        <Text style={{ color: colors.navy, fontSize: 14, fontWeight: "700" }}>Support</Text>
      </Hit>
    </View>
  );
}

type SavedDataSource = { data: unknown; isError: boolean; isPaused: boolean; dataUpdatedAt: number };

/** One line for a screen that is showing its cached copy: the last refresh failed, or the request is paused offline. */
export function SavedDataNote({ query, style }: { query: SavedDataSource; style?: StyleProp<TextStyle> }) {
  if (query.data == null || !(query.isError || query.isPaused)) return null;
  const updated = query.dataUpdatedAt > 0 ? ` · updated ${timeAgo(query.dataUpdatedAt)}` : "";
  return <Text style={[{ color: colors.secondary, fontSize: 13 }, style]}>Showing saved data{updated}</Text>;
}

export function ProjectionBar({ points, expected }: { points: number; expected: number }) {
  const now = Math.max(points, 0);
  const rest = Math.max(expected - points, 0);
  const total = Math.max(now + rest, 0.01);
  return (
    <View style={{ height: 12, borderRadius: 6, overflow: "hidden", flexDirection: "row", backgroundColor: colors.line }}>
      <View style={{ flex: now / total, backgroundColor: colors.navy }} />
      <View style={{ flex: rest / total, backgroundColor: colors.gold }} />
    </View>
  );
}

/** Positive magnitude sits on the team `favored` names. Left is team A. */
export function EdgeMeter({ value, favored }: { value: number; favored: "team_a" | "team_b" | "even" }) {
  const magnitude = Math.max(0, Math.min(100, Math.abs(value)));
  const toward = favored === "team_a" ? -magnitude : favored === "team_b" ? magnitude : 0;
  const marker = ((toward + 100) / 200) * 100;
  const side = favored === "team_a" ? "left" : favored === "team_b" ? "right" : "center";
  return (
    <View accessibilityLabel={`Edge meter toward the ${side}`}>
      <View style={{ height: 14, borderRadius: 7, backgroundColor: "rgba(255,255,255,0.25)", overflow: "hidden" }}>
        <View style={{ position: "absolute", left: "50%", top: 0, bottom: 0, width: 2, backgroundColor: colors.white }} />
        <View style={{ position: "absolute", left: `${marker}%`, marginLeft: -7, top: 0, width: 14, height: 14, borderRadius: 7, backgroundColor: colors.gold }} />
      </View>
    </View>
  );
}
