import type { Metadata } from "next";
import Link from "next/link";

import { LegalArticle } from "@/components/LegalArticle";

const SUPPORT_EMAIL = "premiergamedayhq@gmail.com";

export const metadata: Metadata = {
  title: "Privacy Policy | Premier Gameday HQ",
  description:
    "Premier Gameday HQ is a schedule companion for ECNL families. Sign in with Apple or Google is optional. It is not affiliated with ECNL.",
};

export default function PrivacyPage() {
  return (
    <LegalArticle
      title="Privacy Policy"
      lede="Premier Gameday HQ is a schedule companion for ECNL families. It is not affiliated with, endorsed by, or sponsored by ECNL."
    >
      <p>This page describes the Premier Gameday HQ app and the website on this domain.</p>
      <p>
        The app works without an account. Skip leaves favorites on the phone, up to 4 teams and 1 club. Those unsigned reads are schedule, standings, and club data.
      </p>
      <p>
        Sign in is optional. On iPhone, the app offers Sign in with Apple and Sign in with Google. On Android, the app offers Sign in with Google and does not offer Sign in with Apple. Apple or Google supplies your name and email. The app stores a session token on the device. Favorites, one home address, and one calendar link per favorite team are then stored on the account. The home address and calendar link are not public. The home address can include a map point when one can be found. The app does not request the phone&apos;s location.
      </p>
      <p>
        A device profile key is created on the phone and is not sent. The server may log a request, including the time, the path, and the network address, in order to operate the service. Those logs are not used for advertising or to build a cross-app profile.
      </p>
      <p>The app does not use push notifications, advertising, or a crash-reporting tool.</p>
      <p>A field can open in the Maps app on the device. Premier Gameday HQ does not read where the phone is.</p>
      <p>
        Ratings, family tips, and votes need an account. Family tips are anonymous on the app and on the location pages. While the account is open, the name stored on a tip can be the name Apple or Google supplied, or “ECNL Family” when that name is missing or is an email. The pages do not show it. After the account is deleted, the name stored on those tips is “ECNL Family”. A hotel, restaurant, or hangout tip can store that business&apos;s public name and address from Geoapify. Place search and a typed home-address lookup run on the server. The request sends the search text and the field point, or the street address for a home lookup. It does not send the account id, email, or display name.
      </p>
      <p>
        Posting a rating or a tip requires the{" "}
        <Link href="/terms" className="font-medium text-navy underline underline-offset-4">
          Terms of Use
        </Link>
        .
      </p>
      <p>
        You can delete the account in the app under Preferences, on Profile on this website, or by emailing{" "}
        <a href={`mailto:${SUPPORT_EMAIL}`} className="font-medium text-navy underline underline-offset-4">
          {SUPPORT_EMAIL}
        </a>
        . Deletion removes the profile, favorites, home address, and calendar links. Ratings, votes, and family tips stay. Family tips stay, and the name stored on them is “ECNL Family”. Deleting the Premier Gameday HQ account does not delete the Google or Apple account.
      </p>
      <p>
        The two admin accounts can see account email on the users page and on a contribution&apos;s history. Location pages do not show email or that history. After the account is deleted, that history can still contain the name and email from when the contribution was written. The users-page row does not stay.
      </p>
      <p>
        Contact{" "}
        <a href={`mailto:${SUPPORT_EMAIL}`} className="font-medium text-navy underline underline-offset-4">
          {SUPPORT_EMAIL}
        </a>
        .
      </p>
      <p>
        Independent platform built for youth soccer families. Not affiliated with, endorsed by, or sponsored by the Elite Clubs National League (ECNL), Athlete One, Total Global Sports, or any member clubs.
      </p>
    </LegalArticle>
  );
}
