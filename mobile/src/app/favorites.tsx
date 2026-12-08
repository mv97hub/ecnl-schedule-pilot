import { Stack, useRouter, type Href } from "expo-router";
import { useEffect, useRef, useState } from "react";
import { Alert, Modal, Pressable, ScrollView, Text, View } from "react-native";

import { ReportIssue } from "@/components/ReportIssue";
import { SignInButtons } from "@/components/SignInButtons";
import { GoldButton, Hit, LegalLinks, Loading, OutlineButton, SheetDoneButton } from "@/components/ui";
import { deleteAccount, logoutSession } from "@/lib/api";
import { retryFavoriteSync } from "@/lib/accountFavorites";
import { DELETE_ACCOUNT_CONFIRM } from "@/lib/deleteAccountCopy";
import { useAccount } from "@/store/account";
import { colors } from "@/theme";

function providerLabel(providers: string[]): string {
  return providers.map((provider) => (provider === "apple" ? "Apple" : provider === "google" ? "Google" : provider)).join(", ");
}

export default function FavoritesScreen() {
  const router = useRouter();
  const ready = useAccount((state) => state.ready);
  const token = useAccount((state) => state.token);
  const user = useAccount((state) => state.user);
  const clearSession = useAccount((state) => state.clearSession);
  const deleting = useRef(false);
  const [signInOpen, setSignInOpen] = useState(false);

  useEffect(() => {
    retryFavoriteSync();
  }, []);

  useEffect(() => {
    if (user) setSignInOpen(false);
  }, [user]);

  async function signOut() {
    if (token) {
      try {
        await logoutSession(token);
      } catch {
        // The phone session still ends. The website cookie, if any, is a different token.
      }
    }
    clearSession();
  }

  function confirmDelete() {
    Alert.alert("Delete account", DELETE_ACCOUNT_CONFIRM, [
      { text: "Cancel", style: "cancel" },
      {
        text: "Delete account",
        style: "destructive",
        onPress: () => {
          void removeAccount();
        },
      },
    ]);
  }

  async function removeAccount() {
    if (!token || deleting.current) return;
    deleting.current = true;
    try {
      await deleteAccount(token);
      clearSession();
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not delete the account.";
      Alert.alert("Delete account", message);
    } finally {
      deleting.current = false;
    }
  }

  return (
    <>
      <Stack.Screen
        options={{
          title: "Preferences",
          headerRight: () => <SheetDoneButton onPress={() => router.back()} />,
        }}
      />
      <ScrollView keyboardShouldPersistTaps="handled" style={{ flex: 1, backgroundColor: colors.bone }} contentContainerStyle={{ padding: 20, gap: 16, paddingBottom: 40 }}>
        {!ready ? <Loading label="Opening preferences" /> : null}
        {ready && token && !user ? (
          <View style={{ gap: 8 }}>
            <Text style={{ color: colors.ink, lineHeight: 20 }}>Could not load the account.</Text>
            <OutlineButton label="Sign out" onPress={() => void signOut()} />
            <OutlineButton label="Favorite Teams" onPress={() => router.push("/profile-favorites" as Href)} />
          </View>
        ) : null}
        {ready && !token ? (
          <View style={{ gap: 8 }}>
            <OutlineButton label="Favorite Teams" onPress={() => router.push("/profile-favorites" as Href)} />
            <GoldButton label="Sign in" onPress={() => setSignInOpen(true)} />
          </View>
        ) : null}
        {ready && user ? (
          <View style={{ gap: 8 }}>
            <MenuRow label="Favorite Teams" onPress={() => router.push("/profile-favorites" as Href)} />
            <MenuRow label="Home address" onPress={() => router.push("/home-address" as Href)} />
            <View style={{ backgroundColor: colors.white, borderRadius: 16, borderWidth: 1, borderColor: colors.line, padding: 16, gap: 8 }}>
              <Text style={{ color: colors.navy, fontSize: 22, fontWeight: "800" }}>{user.display_name}</Text>
              <Text style={{ color: colors.ink }}>{user.email || "No email from the provider"}</Text>
              <Text style={{ color: colors.secondary }}>{providerLabel(user.providers) || "Signed in"}</Text>
              <AccountSignOut onPress={() => void signOut()} />
            </View>
            <MenuRow label="Delete account" onPress={confirmDelete} danger />
          </View>
        ) : null}
        <View>
          <Text style={{ color: colors.secondary, fontSize: 12, lineHeight: 16 }}>
            Independent platform built for youth soccer families. Not affiliated with, endorsed by, or sponsored by the Elite Clubs National League (ECNL), Athlete One, Total Global Sports, or any member clubs.
          </Text>
          <LegalLinks />
        </View>
        <ReportIssue />
      </ScrollView>
      <Modal visible={signInOpen && !user} transparent animationType="fade" onRequestClose={() => setSignInOpen(false)}>
        <ScrollView keyboardShouldPersistTaps="handled" style={{ flex: 1, backgroundColor: "rgba(20,40,75,0.45)" }} contentContainerStyle={{ flexGrow: 1, justifyContent: "center", padding: 20 }}>
          <View style={{ backgroundColor: colors.white, borderRadius: 16, borderWidth: 1, borderColor: colors.line, padding: 16, gap: 12 }}>
            <Text style={{ color: colors.navy, fontSize: 22, fontWeight: "800" }}>Sign in</Text>
            <SignInButtons from="profile" next={null} />
            <OutlineButton label="Skip" onPress={() => setSignInOpen(false)} />
          </View>
        </ScrollView>
      </Modal>
    </>
  );
}

function AccountSignOut({ onPress }: { onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="Sign out"
      onPress={onPress}
      hitSlop={8}
      style={{ alignSelf: "flex-start", backgroundColor: colors.white, borderWidth: 1, borderColor: colors.navy, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 }}
    >
      <Text style={{ color: colors.navy, fontSize: 13, fontWeight: "600" }}>Sign out</Text>
    </Pressable>
  );
}

function MenuRow({ label, onPress, danger }: { label: string; onPress: () => void; danger?: boolean }) {
  return (
    <Hit label={label} onPress={onPress} style={{ backgroundColor: colors.white, borderRadius: 14, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 16 }}>
      <Text style={{ color: danger ? colors.loss : colors.ink, fontWeight: "800", fontSize: 16 }}>{label}</Text>
    </Hit>
  );
}
