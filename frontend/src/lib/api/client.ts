/**
 * Typed API client.
 *
 * - The access token lives only in this module's memory: never localStorage or sessionStorage.
 * - The refresh token is an HttpOnly cookie the browser sends automatically to /api/v1/auth.
 * - Refresh is single-flight: concurrent callers share one request, because the server
 *   treats a second use of a rotated refresh token as theft and ends the session.
 */
import type { ApiErrorBody, SessionInfo, TokenResponse, User } from "./types";

const API_BASE = "/api/v1";
const CSRF_HEADER = { "X-AG-CSRF": "1" };

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

let accessToken: string | null = null;
let accessExpiresAt = 0;
let refreshInFlight: Promise<User | null> | null = null;

export function setAccessToken(token: string | null, expiresInSeconds = 0): void {
  accessToken = token;
  accessExpiresAt = token ? Date.now() + expiresInSeconds * 1000 : 0;
}

async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as ApiErrorBody;
    return new ApiError(res.status, body.error.code, body.error.message, body.error.details);
  } catch {
    return new ApiError(res.status, "NETWORK_ERROR", "The server could not be reached");
  }
}

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  try {
    return await fetch(`${API_BASE}${path}`, {
      ...init,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...init.headers },
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "The server could not be reached. Check your connection");
  }
}

function acceptTokens(body: TokenResponse): User {
  setAccessToken(body.access_token, body.expires_in);
  return body.user;
}

/** Exchange the refresh cookie for a new access token. Resolves null when signed out. */
export function refreshSession(): Promise<User | null> {
  refreshInFlight ??= (async () => {
    try {
      const res = await send("/auth/refresh", { method: "POST", headers: CSRF_HEADER });
      if (res.status === 401) {
        setAccessToken(null);
        return null;
      }
      if (!res.ok) throw await parseError(res);
      return acceptTokens((await res.json()) as TokenResponse);
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight;
}

/** Authenticated request with one transparent refresh-and-retry on expiry. */
export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  if (!accessToken || Date.now() > accessExpiresAt - 15_000) await refreshSession();

  const attempt = () =>
    send(path, {
      ...init,
      headers: { ...init.headers, ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}) },
    });

  let res = await attempt();
  if (res.status === 401 && (await refreshSession())) res = await attempt();
  if (!res.ok) throw await parseError(res);
  return (res.status === 204 ? undefined : await res.json()) as T;
}

async function postAuth(path: string, body: unknown): Promise<User> {
  const res = await send(path, { method: "POST", headers: CSRF_HEADER, body: JSON.stringify(body) });
  if (!res.ok) throw await parseError(res);
  return acceptTokens((await res.json()) as TokenResponse);
}

export const authApi = {
  login: (email: string, password: string) => postAuth("/auth/login", { email, password }),
  register: (email: string, password: string, displayName: string) =>
    postAuth("/auth/register", { email, password, display_name: displayName }),
  async logout(): Promise<void> {
    await send("/auth/logout", { method: "POST", headers: CSRF_HEADER });
    setAccessToken(null);
  },
  logoutAll: () => apiFetch<void>("/auth/logout-all", { method: "POST" }),
  sessions: () => apiFetch<SessionInfo[]>("/auth/sessions"),
  revokeSession: (id: string) => apiFetch<void>(`/auth/sessions/${encodeURIComponent(id)}`, { method: "DELETE" }),
  me: () => apiFetch<User>("/users/me"),
};
