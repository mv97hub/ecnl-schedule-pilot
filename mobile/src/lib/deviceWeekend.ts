import { fetchClub, fetchClubMap, fetchSchedule, fetchStoredFieldPins, fetchTeams } from "@/lib/api";
import { assembleDeviceWeekend, devicePinPlaces, easternDay, emptyWeekend, type DeviceGame, type StoredField } from "@/lib/homeScreen";
import type { ClubDetail, Team, WeekendMap, WeekendTeam } from "@/lib/types";

const TEAM_ID_LIMIT = 100;

function squadFromTeam(team: Team): WeekendTeam {
  return {
    id: team.id,
    name: team.name,
    age_group: team.age_group,
    gender: team.gender === "girls" ? "girls" : "boys",
    tier: team.tier ?? "ECNL",
  };
}

async function teamsById(ids: number[]): Promise<Map<number, Team>> {
  const found = new Map<number, Team>();
  const unique = [...new Set(ids)];
  for (let offset = 0; offset < unique.length; offset += TEAM_ID_LIMIT) {
    const slice = unique.slice(offset, offset + TEAM_ID_LIMIT);
    if (slice.length === 0) continue;
    const rows = await fetchTeams({ ids: slice });
    for (const row of rows) found.set(row.id, row);
  }
  return found;
}

function recordOf(club: ClubDetail | null): { wins: number; draws: number; losses: number } | null {
  if (!club) return null;
  return { wins: club.record.wins, draws: club.record.draws, losses: club.record.losses };
}

/** Saved club and teams on this phone, plus stored field pins for home and away. Does not call GET /me/weekend. */
export async function loadDeviceWeekend(clubId: string | null, teamIds: number[]): Promise<WeekendMap> {
  const today = easternDay(new Date());
  const savedTeams = teamIds.slice(0, 4);
  if (!clubId && savedTeams.length === 0) return emptyWeekend(today);

  let club: ClubDetail | null = null;
  if (clubId) {
    try {
      club = await fetchClub(clubId);
    } catch {
      club = null;
    }
  }

  const favoriteRows = savedTeams.length ? await teamsById(savedTeams) : new Map<number, Team>();
  let squads: WeekendTeam[] = savedTeams.flatMap((id) => {
    const row = favoriteRows.get(id);
    return row ? [squadFromTeam(row)] : [];
  });
  let clubGames = false;
  if (squads.length === 0 && club) {
    clubGames = true;
    squads = club.squads.map((squad) => ({
      id: squad.id,
      name: squad.name,
      age_group: squad.age_group,
      gender: squad.gender,
      tier: squad.tier,
    }));
  }

  const clubName = club?.name ?? favoriteRows.get(savedTeams[0] ?? -1)?.name ?? null;
  const clubLogo = club?.logo_url ?? favoriteRows.get(savedTeams[0] ?? -1)?.logo_url ?? null;
  if (squads.length === 0) {
    return {
      ...emptyWeekend(today),
      has_favorites: Boolean(clubId || savedTeams.length),
      club_name: clubName,
      club_logo_url: clubLogo,
      record: recordOf(club),
    };
  }

  const schedules = await Promise.all(squads.map((squad) => fetchSchedule(squad.id, "all")));
  const opponentIds = schedules.flatMap((schedule) => schedule.games.map((game) => game.opponent.id));
  const opponents = await teamsById(opponentIds);
  const games: DeviceGame[] = [];
  squads.forEach((squad, index) => {
    for (const game of schedules[index]?.games ?? []) {
      const opponent = opponents.get(game.opponent.id);
      games.push({
        id: game.id,
        starts_at: game.starts_at,
        timezone: game.timezone,
        status: game.status,
        side: game.side,
        venue_name: game.venue_name,
        city: game.city,
        state: game.state,
        field_name: game.field_name,
        squad,
        opponent_id: game.opponent.id,
        opponent_name: game.opponent.name,
        opponent_logo_url: opponent?.logo_url ?? game.opponent.logo_url ?? null,
        opponent_club_name: opponent?.name ?? null,
        event: game.event,
        competition_kind: game.competition_kind,
      });
    }
  });

  const mapKey = clubId ?? favoriteRows.get(savedTeams[0] ?? -1)?.club_key ?? null;
  let fields: StoredField[] = [];
  if (mapKey) {
    try {
      const map = await fetchClubMap(mapKey);
      fields = map.fields;
    } catch {
      fields = [];
    }
  }

  let storedPins: StoredField[] = [];
  try {
    storedPins = await fetchStoredFieldPins(devicePinPlaces(games));
  } catch {
    storedPins = [];
  }

  return assembleDeviceWeekend({
    today,
    clubName,
    clubLogo,
    record: recordOf(club),
    clubGames,
    teams: squads,
    games,
    fields: [...fields, ...storedPins],
  });
}
