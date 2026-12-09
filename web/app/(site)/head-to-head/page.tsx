import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";

import { HeadToHeadBoard } from "@/components/HeadToHeadBoard";
import { fetchHeadToHead } from "@/lib/api";
import { teamDisplayLabel } from "@/lib/format";
import { matchupDescription, matchupSearch } from "@/lib/formatShareText";

type HeadToHeadQuery = {
  teamA?: string;
  teamB?: string;
  conferenceOnly?: string;
  conference_only?: string;
  gender?: string;
};

function teamId(value: string | undefined): number | null {
  const id = Number(value);
  return Number.isInteger(id) && id > 0 ? id : null;
}

function conferenceOnly(query: HeadToHeadQuery): boolean {
  return query.conferenceOnly === "1" || query.conference_only === "true";
}

function shareGender(query: HeadToHeadQuery): "boys" | "girls" {
  return query.gender === "girls" ? "girls" : "boys";
}

export async function generateMetadata({ searchParams }: { searchParams: Promise<HeadToHeadQuery> }): Promise<Metadata> {
  const query = await searchParams;
  const teamA = teamId(query.teamA);
  const teamB = teamId(query.teamB);
  if (teamA == null || teamB == null || teamA === teamB) {
    return { title: "Match Up | ECNL" };
  }
  try {
    const data = await fetchHeadToHead(teamA, teamB, conferenceOnly(query));
    const gender = shareGender(query);
    const image = `/api/og/h2h?${matchupSearch(teamA, teamB, conferenceOnly(query), gender)}`;
    const leftName = teamDisplayLabel({ name: data.team_a_stats.name, age_group: data.team_a_stats.age_group, gender, tier: data.team_a_stats.tier });
    const rightName = teamDisplayLabel({ name: data.team_b_stats.name, age_group: data.team_b_stats.age_group, gender, tier: data.team_b_stats.tier });
    const title = `${leftName} vs ${rightName} | ECNL H2H Scouting`;
    const description = matchupDescription(data, gender);
    return {
      title,
      description,
      openGraph: { title, description, images: [{ url: image, width: 1080, height: 860 }] },
      twitter: { card: "summary_large_image", title, description, images: [image] },
    };
  } catch {
    return { title: "Match Up | ECNL" };
  }
}

async function DynamicMarker() {
  await connection();
  return null;
}

export default function HeadToHeadPage() {
  return (
    <>
      <Suspense fallback={null}>
        <DynamicMarker />
      </Suspense>
      <Suspense fallback={null}>
        <HeadToHeadBoard />
      </Suspense>
    </>
  );
}
