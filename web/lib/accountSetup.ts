/** Where a brand-new account goes after Google or Apple. Favorites, then the home address. */
export const SETUP_FAVORITES = "/profile/favorites?setup=1";
export const SETUP_ADDRESS = "/profile/address?setup=1";

export function isAccountSetup(value: string | null): boolean {
  return value === "1";
}

/** A new account starts at favorites. A returning account keeps the path it asked for. */
export function destinationAfterSignIn(created: boolean, nextPath: string): string {
  return created ? SETUP_FAVORITES : nextPath;
}
