// docs/dev/04-api-reference.md: thin fetch wrapper. Every mutating/auth'd
// call goes through here so token attachment and refresh live in one place.

// In production the console and the API share one address, so a built image works on any domain. Development sets a full URL.
export const API_URL = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") || "/api";

function getAccessToken() {
  return localStorage.getItem("access_token");
}

function getRefreshToken() {
  return localStorage.getItem("refresh_token");
}

export function setTokens(access: string, refresh: string) {
  localStorage.setItem("access_token", access);
  localStorage.setItem("refresh_token", refresh);
}

export function clearTokens() {
  localStorage.removeItem("access_token");
  localStorage.removeItem("refresh_token");
}

export function isAuthenticated() {
  return Boolean(getAccessToken());
}

// DRF's default serializer validation error shape is
// {"field_name": ["message", ...], ...} (or {"non_field_errors": [...]})
// -- distinct from this app's custom {"error": {"code","message"}} shape
// used by hand-written views. Surface the first field's first message
// rather than falling through to a raw JSON dump.
function firstFieldError(body: unknown): string | undefined {
  if (!body || typeof body !== "object" || Array.isArray(body)) return undefined;
  for (const value of Object.values(body as Record<string, unknown>)) {
    if (Array.isArray(value) && typeof value[0] === "string") return value[0];
    if (typeof value === "string") return value;
  }
  return undefined;
}

export class ApiError extends Error {
  status: number;
  code?: string;
  /** The parsed JSON error body, for extra fields such as a pending sign-in token. */
  data?: Record<string, unknown>;
  constructor(status: number, message: string, code?: string, data?: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

async function refreshAccessToken(): Promise<boolean> {
  const refresh = getRefreshToken();
  if (!refresh) return false;
  const res = await fetch(`${API_URL}/auth/refresh/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh }),
  });
  if (!res.ok) return false;
  const data = await res.json();
  localStorage.setItem("access_token", data.access);
  return true;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  { auth = true, retry = true }: { auth?: boolean; retry?: boolean } = {}
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (auth) {
    const token = getAccessToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(`${API_URL}${path}`, { ...options, headers });

  if (res.status === 401 && auth && retry) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      return apiFetch<T>(path, options, { auth, retry: false });
    }
    clearTokens();
  }

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    let code: string | undefined;
    let data: Record<string, unknown> | undefined;
    try {
      const body = await res.json();
      data = body && typeof body === "object" ? body : undefined;
      message = body?.error?.message || body?.detail || firstFieldError(body) || JSON.stringify(body);
      code = body?.error?.code;
    } catch {
      // non-JSON error body -- keep the generic message
    }
    throw new ApiError(res.status, message, code, data);
  }

  if (res.status === 204) return undefined as T;
  return res.json();
}

/** Downloads an authenticated file (the browser cannot attach the bearer token to a plain link). */
export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const token = getAccessToken();
  const res = await fetch(`${API_URL}${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!res.ok) {
    let message = `Download failed (${res.status})`;
    try {
      message = (await res.json())?.error?.message || message;
    } catch {
      // keep the generic message
    }
    throw new ApiError(res.status, message);
  }
  const match = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] || fallbackName;
  a.click();
  URL.revokeObjectURL(url);
}
