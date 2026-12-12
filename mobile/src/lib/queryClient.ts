import AsyncStorage from "@react-native-async-storage/async-storage";
import { createAsyncStoragePersister } from "@tanstack/query-async-storage-persister";
import { defaultShouldDehydrateQuery, QueryClient, type Query } from "@tanstack/react-query";

import { CLUB_CATALOG_KEY, TEAM_CATALOG_KEY } from "@/lib/catalog";

const MINUTE = 60 * 1000;
const DAY = 24 * 60 * MINUTE;

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5 * MINUTE,
      gcTime: 7 * DAY,
      networkMode: "offlineFirst",
      retry: 1,
    },
  },
});

export const queryPersister = createAsyncStoragePersister({
  storage: AsyncStorage,
  key: "soccer-away-day-cache",
});

/** The club and team catalogs live in memory for this process, so they are not written to disk. */
export function shouldPersistQuery(query: Query): boolean {
  const head = query.queryKey[0];
  if (head === TEAM_CATALOG_KEY || head === CLUB_CATALOG_KEY) return false;
  return defaultShouldDehydrateQuery(query);
}

export const QUERY_MAX_AGE = 7 * DAY;
