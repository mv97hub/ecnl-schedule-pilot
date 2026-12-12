import { useQuery } from "@tanstack/react-query";

import { ensureClubCatalog, ensureTeamCatalog } from "@/lib/api";
import { CLUB_CATALOG_KEY, TEAM_CATALOG_KEY } from "@/lib/catalog";

const catalogQuery = {
  staleTime: Infinity,
  gcTime: Infinity,
} as const;

/** The process team list. A screen that opens early waits on the download already running. */
export function useTeamCatalog(enabled = true) {
  return useQuery({
    queryKey: [TEAM_CATALOG_KEY],
    queryFn: ensureTeamCatalog,
    enabled,
    ...catalogQuery,
  });
}

/** The process club list. A screen that opens early waits on the download already running. */
export function useClubCatalog(enabled = true) {
  return useQuery({
    queryKey: [CLUB_CATALOG_KEY],
    queryFn: ensureClubCatalog,
    enabled,
    ...catalogQuery,
  });
}
