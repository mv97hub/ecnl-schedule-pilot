import type { MergePlan } from "./favoriteMerge.ts";

/**
 * First launch signs in or skips, then opens the favorites chooser.
 * A later sign-in keeps the screen it came from. Downloaded account favorites go home.
 */
export function destinationAfterSignIn(
  from: "gate" | "profile" | "field",
  onboarded: boolean,
  plan: MergePlan,
  next: string | null,
): string | null {
  if (from === "gate" && !onboarded) return "/onboarding";
  if (plan === "download") return "/(tabs)";
  if (from === "profile") return null;
  if (from === "field" && next) return next;
  if (!onboarded) return "/onboarding";
  return "/(tabs)";
}
