/**
 * Low-cardinality name for a proxied API path. Never the raw path or a team id.
 */
export function upstreamRoute(path: readonly string[]): string {
  if (path.length === 1 && path[0] === "teams") return "/teams";
  if (path.length === 3 && path[0] === "teams" && path[2] === "schedule") return "/teams/{team_id}/schedule";
  if (path.length === 1 && path[0] === "standings") return "/standings";
  if (path.length === 2 && path[0] === "standings" && path[1] === "predicted") return "/standings/predicted";
  if (path.length === 1 && path[0] === "head-to-head") return "/head-to-head";
  if (path.length === 2 && path[0] === "locations" && path[1] === "club") return "/locations/club";
  if (path.length === 2 && path[0] === "locations" && path[1] === "detail") return "/locations/detail";
  if (path.length === 3 && path[0] === "locations" && path[1] === "map" && path[2] === "club") return "/locations/map/club";
  if (path.length === 3 && path[0] === "locations" && path[1] === "map" && path[2] === "field") return "/locations/map/field";
  if (path.length === 2 && path[0] === "admin" && path[1] === "field-gaps") return "/admin/field-gaps";
  return "other";
}
