/** The operator's sign-in session, kept in this browser until "Sign out" (owner decision). */
export interface Session {
  token: string;
  name: string;
}

const KEY = "argus.session";

export function loadSession(): Session | null {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (!raw) return null;
    const value: unknown = JSON.parse(raw);
    if (
      value &&
      typeof value === "object" &&
      "token" in value &&
      "name" in value &&
      typeof value.token === "string" &&
      typeof value.name === "string"
    ) {
      return { token: value.token, name: value.name };
    }
  } catch {
    // unreadable storage: sign in again
  }
  return null;
}

export function saveSession(session: Session | null): void {
  try {
    if (session) window.localStorage.setItem(KEY, JSON.stringify(session));
    else window.localStorage.removeItem(KEY);
  } catch {
    // storage unavailable (private mode): the session lasts for this page only
  }
}
