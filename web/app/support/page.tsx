import type { Metadata } from "next";

import { LegalArticle } from "@/components/LegalArticle";
import { SupportReportForm } from "@/components/SupportReportForm";

const SUPPORT_EMAIL = "premiergamedayhq@gmail.com";

export const metadata: Metadata = {
  title: "Support | Premier Gameday HQ",
  description:
    "Help for Premier Gameday HQ, a schedule companion for ECNL families. The app is not affiliated with ECNL.",
};

export default function SupportPage() {
  return (
    <LegalArticle
      title="Support"
      lede="Premier Gameday HQ is a schedule companion for ECNL families. It is not affiliated with, endorsed by, or sponsored by ECNL."
    >
      <p>The app works without an account. Skip leaves favorites on this phone. Schedule, standings, and club pages do not need a sign-in.</p>
      <p>Sign in from the first screen or from the person icon (Preferences). On iPhone, sign in with Apple or with Google. On Android, sign in with Google. Android does not offer Sign in with Apple. Check “I agree to the Terms of Use” before either button.</p>
      <p>Signed in, Preferences shows the name and email from Apple or Google, Favorites, Home address, Team calendar, Sign out, and Delete account.</p>
      <p>Delete account is inside the app. The confirmation says: “Your profile, favorites, home address, and calendar links are removed. Your ratings, votes, and family tips stay. Your Google or Apple account is not deleted.” Confirming removes the profile, favorites, home address, and calendar links. Ratings, votes, and family tips stay. Family tips stay anonymous. The name stored on them becomes “ECNL Family”. Deleting the Premier Gameday HQ account does not delete the Google or Apple account. The same delete action is on Profile on this website after you sign in.</p>
      <p>Someone who used Sign in with Apple can also stop the app under Settings → Apple ID → Sign-In &amp; Security → Sign in with Apple. The server does not call Apple’s token-revoke endpoint.</p>
      <p>To change the club or the teams saved on this phone, open Favorites from Preferences.</p>
      <p>Pull to refresh on any tab to load the latest published schedule, table, or club page.</p>
      <p>If a kickoff or score looks wrong, it follows the published league data.</p>
      <p>
        Email{" "}
        <a href={`mailto:${SUPPORT_EMAIL}`} className="font-medium text-navy underline underline-offset-4">
          {SUPPORT_EMAIL}
        </a>
        .
      </p>
      <SupportReportForm />
      <p>
        Independent platform built for youth soccer families. Not affiliated with, endorsed by, or sponsored by the Elite Clubs National League (ECNL), Athlete One, Total Global Sports, or any member clubs.
      </p>
    </LegalArticle>
  );
}
