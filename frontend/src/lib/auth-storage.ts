/**
 * Session-scoped auth (cleared when the browser tab/window session ends).
 * Legacy localStorage keys are removed on read so restarts do not skip login.
 */

const TOKEN_KEY = "auth_token";
const USER_KEY = "auth_user";
const LEGACY_KEYS = [TOKEN_KEY, USER_KEY] as const;

let legacyCleared = false;

function clearLegacyLocalStorage(): void {
  if (legacyCleared || typeof window === "undefined") return;
  legacyCleared = true;
  for (const key of LEGACY_KEYS) {
    try {
      localStorage.removeItem(key);
    } catch {
      /* ignore */
    }
  }
}

export function getAuthToken(): string | null {
  clearLegacyLocalStorage();
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string): void {
  clearLegacyLocalStorage();
  try {
    sessionStorage.setItem(TOKEN_KEY, token);
  } catch {
    /* ignore */
  }
}

export function getAuthUserJson(): string | null {
  clearLegacyLocalStorage();
  try {
    return sessionStorage.getItem(USER_KEY);
  } catch {
    return null;
  }
}

export function setAuthUserJson(json: string): void {
  clearLegacyLocalStorage();
  try {
    sessionStorage.setItem(USER_KEY, json);
  } catch {
    /* ignore */
  }
}

export function clearAuthStorage(): void {
  clearLegacyLocalStorage();
  try {
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(USER_KEY);
  } catch {
    /* ignore */
  }
}
