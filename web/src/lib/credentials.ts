export interface Credentials {
  site: string;
  key: string;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const READ_KEY = /^bcn_r_[A-Za-z0-9_-]{43}$/;

/** Credentials travel in the URL fragment (#site=…&key=…): browsers never send the
 * fragment to any server, so the read key does not end up in access logs. */
export function parseCredentials(hash: string): Credentials | null {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const site = params.get("site")?.trim() ?? "";
  const key = params.get("key")?.trim() ?? "";
  return UUID.test(site) && READ_KEY.test(key) ? { site, key } : null;
}

export function credentialsError(site: string, key: string): string | null {
  if (!UUID.test(site.trim())) return "The site ID is a UUID, as printed by `beacon site create`.";
  if (!READ_KEY.test(key.trim())) return "A read key starts with bcn_r_ and is 49 characters long.";
  return null;
}

export function toHash(credentials: Credentials): string {
  return `#${new URLSearchParams({ site: credentials.site, key: credentials.key })}`;
}
