"use client";

import { useParams, useSearchParams } from "next/navigation";

import { MapExplorerField } from "./MapExplorer";
import { TipWizardPage } from "./TipWizard";

function readVenueKey(raw: string | string[] | undefined): string {
  const value = Array.isArray(raw) ? raw[0] : raw;
  if (!value) return "";
  try {
    return value.includes("%") ? decodeURIComponent(value) : value;
  } catch {
    return value;
  }
}

export function MapExplorerRoute() {
  const params = useParams<{ venueKey: string }>();
  const search = useSearchParams();
  const venueKey = readVenueKey(params?.venueKey);
  const clubId = (search.get("club") ?? "").trim();
  return <MapExplorerField key={venueKey} venueKey={venueKey} clubId={clubId} />;
}

export function MapExplorerTipRoute() {
  const params = useParams<{ venueKey: string }>();
  const search = useSearchParams();
  const venueKey = readVenueKey(params?.venueKey);
  const clubId = (search.get("club") ?? "").trim();
  const draft = search.get("draft") ?? "start";
  const fieldHref = clubId
    ? `/locations/${encodeURIComponent(venueKey)}?club=${encodeURIComponent(clubId)}`
    : `/locations/${encodeURIComponent(venueKey)}`;
  const returnPath = clubId
    ? `/locations/${encodeURIComponent(venueKey)}/tip?club=${encodeURIComponent(clubId)}`
    : `/locations/${encodeURIComponent(venueKey)}/tip`;
  return (
    <TipWizardPage
      key={`${venueKey}:${draft}`}
      venueKey={venueKey}
      backHref={fieldHref}
      returnPath={returnPath}
      showMap
    />
  );
}
