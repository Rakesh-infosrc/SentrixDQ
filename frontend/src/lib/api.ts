import { clearAuthStorage, getAuthToken } from "@/lib/auth-storage";
import { AUTH_DISABLED } from "@/lib/demo-config";

type ApiErrorEnvelope = {
  error?: {
    message?: string;
    details?: unknown;
  };
};

function baseUrl() {
  const v = import.meta.env.VITE_API_URL;
  if (v && v.trim().length > 0) {
    return v.replace(/\/+$/, "");
  }
  // Vite dev: use same-origin relative paths so `server.proxy` can forward to FastAPI.
  if (import.meta.env.DEV) {
    return "";
  }
  if (typeof window !== "undefined" && window.location?.origin) {
    return window.location.origin.replace(/\/+$/, "");
  }
  return "";
}

export class ApiError extends Error {
  status: number;
  details?: unknown;

  constructor(message: string, status: number, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.details = details;
  }
}

export async function apiFetch<T>(path: string, init?: RequestInit & { timeoutMs?: number }): Promise<T> {
  const base = baseUrl();
  let normalizedPath = path.startsWith("/") ? path : `/${path}`;
  
  // Prepend /api if not already there (unless it's a health check/special root path)
  if (!normalizedPath.startsWith("/api") && !normalizedPath.startsWith("/health") && normalizedPath !== "/") {
    normalizedPath = `/api${normalizedPath}`;
  }
  
  const url = `${base}${normalizedPath}`;

  const token = getAuthToken();
  const headers = new Headers(init?.headers);
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (typeof window !== "undefined" && !headers.has("X-Lakebase-Branch")) {
    const activeBranch = window.localStorage.getItem("sentrixdq_lakebase_branch") || "production";
    headers.set("X-Lakebase-Branch", activeBranch);
  }

  const timeoutMs = init?.timeoutMs ?? 60000;
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  let res: Response;
  try {
    res = await fetch(url, { 
      ...init, 
      headers, 
      signal: controller.signal,
      credentials: 'include' // Important for HTTP-only cookies
    });
  } catch (e: any) {
    if (e.name === "AbortError") {
      throw new ApiError(`Request timed out after ${timeoutMs / 1000} seconds.`, 408);
    }
    const msg =
      base || url
        ? `Cannot reach the API at ${base || url}. Is the backend running? (e.g. \`uvicorn app.main:app --reload --host 0.0.0.0 --port 8002\` in the backend folder)`
        : "API URL not set. Set VITE_API_URL in .env (e.g. http://localhost:8002) or deploy frontend/backend on the same origin.";
    throw new ApiError(msg, 0, e);
  } finally {
    clearTimeout(timeoutId);
  }

  const ct = res.headers.get("content-type") ?? "";
  const isJson = ct.includes("application/json");
  const payload = isJson ? ((await res.json()) as unknown) : await res.text();

  if (!res.ok) {
    // Session expiry only — not failed login attempts (POST /auth/login also returns 401).
    const isLoginAttempt = normalizedPath.includes("/auth/login");
    if (res.status === 401 && !isLoginAttempt && !AUTH_DISABLED) {
      clearAuthStorage();
      if (typeof window !== "undefined" && !window.location.pathname.includes('/login')) {
        window.location.href = '/login?expired=true';
      }
    }

    if (isJson && payload && typeof payload === "object") {
      const env = payload as ApiErrorEnvelope;
      const msg = env.error?.message ?? res.statusText ?? "Request failed";
      throw new ApiError(msg, res.status, env.error?.details ?? payload);
    }
    throw new ApiError(typeof payload === "string" ? payload : res.statusText, res.status, payload);
  }

  return payload as T;
}

export function apiGet<T>(path: string, timeoutMs?: number): Promise<T> {
  return apiFetch<T>(path, { method: "GET", timeoutMs });
}

export function apiPostJson<T>(path: string, body: unknown, timeoutMs?: number): Promise<T> {
  return apiFetch<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    timeoutMs,
  });
}

/** Dependency validate (Composer/Cloud Run) — fail fast when upstream is slow or unreachable. */
export const DEPENDENCY_VALIDATE_TIMEOUT_MS = 28_000;

/** POST JSON with request timeout (aborts after timeoutMs). Use for long-running calls like rule execution. */
export async function apiPostJsonWithTimeout<T>(
  path: string,
  body: unknown,
  timeoutMs: number
): Promise<T> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    let normalizedPath = path.startsWith("/") ? path : `/${path}`;
    if (!normalizedPath.startsWith("/api") && !normalizedPath.startsWith("/health") && normalizedPath !== "/") {
      normalizedPath = `/api${normalizedPath}`;
    }
    const url = `${baseUrl()}${normalizedPath}`;
    const token = getAuthToken();
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }

    const res = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      signal: controller.signal,
      credentials: 'include'
    });
    clearTimeout(timeoutId);
    const ct = res.headers.get("content-type") ?? "";
    const isJson = ct.includes("application/json");
    const payload = isJson ? ((await res.json()) as unknown) : await res.text();
    if (!res.ok) {
      const isLoginAttempt = normalizedPath.includes("/auth/login");
      if (res.status === 401 && !isLoginAttempt && !AUTH_DISABLED) {
        clearAuthStorage();
        if (typeof window !== "undefined" && !window.location.pathname.includes('/login')) {
          window.location.href = '/login?expired=true';
        }
      }

      if (isJson && payload && typeof payload === "object") {
        const env = payload as ApiErrorEnvelope;
        const msg = env.error?.message ?? res.statusText ?? "Request failed";
        throw new ApiError(msg, res.status, env.error?.details ?? payload);
      }
      throw new ApiError(typeof payload === "string" ? payload : res.statusText, res.status, payload);
    }

    return payload as T;
  } catch (err) {
    clearTimeout(timeoutId);
    if (err instanceof Error && err.name === "AbortError") {
      throw new ApiError(
        `Request timed out after ${timeoutMs / 1000} seconds.`,
        408,
        { timeout_ms: timeoutMs }
      );
    }
    throw err;
  }
}

export function apiPutJson<T>(path: string, body: unknown, timeoutMs?: number): Promise<T> {
  return apiFetch<T>(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    timeoutMs,
  });
}

export function apiPatchJson<T>(path: string, body: unknown): Promise<T> {
  return apiFetch<T>(path, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function apiDelete<T>(path: string): Promise<T> {
  return apiFetch<T>(path, { method: "DELETE" });
}

export function apiPostForm<T>(path: string, form: FormData): Promise<T> {
  return apiFetch<T>(path, { method: "POST", body: form });
}

// --- Rule execution & scheduler API paths (backend/app/api/routes_rule_execution, routes_schedule) ---

export function tablesRuleLatestUrl(datasource: string, tableName: string, ruleId: string, connectionId?: string): string {
  const url = `/tables/${datasource}/${encodeURIComponent(tableName)}/rules/${encodeURIComponent(ruleId)}/latest`;
  return connectionId ? `${url}?connection_id=${encodeURIComponent(connectionId)}` : url;
}

export function tablesRuleHistoryUrl(datasource: string, tableName: string, ruleId: string, days = 7, connectionId?: string): string {
  const url = `/tables/${datasource}/${encodeURIComponent(tableName)}/rules/${encodeURIComponent(ruleId)}/history?days=${days}`;
  return connectionId ? `${url}&connection_id=${encodeURIComponent(connectionId)}` : url;
}

export function tablesRuleFailedSamplesUrl(datasource: string, tableName: string, ruleId: string, executionId: string, connectionId?: string): string {
  const url = `/tables/${datasource}/${encodeURIComponent(tableName)}/rules/${encodeURIComponent(ruleId)}/failed-samples?execution_id=${encodeURIComponent(executionId)}`;
  return connectionId ? `${url}&connection_id=${encodeURIComponent(connectionId)}` : url;
}

export function tablesExecutionSummaryUrl(datasource: string, tableName: string, connectionId?: string): string {
  const url = `/tables/${datasource}/${encodeURIComponent(tableName)}/rules/execution-summary`;
  return connectionId ? `${url}?connection_id=${encodeURIComponent(connectionId)}` : url;
}

export function tablesTrendUrl(datasource: string, tableName: string, days = 7, connectionId?: string): string {
  const url = `/tables/${datasource}/${encodeURIComponent(tableName)}/trend?days=${days}`;
  return connectionId ? `${url}&connection_id=${encodeURIComponent(connectionId)}` : url;
}

export function tablesScheduleUrl(datasource: string, tableName: string, connectionId?: string): string {
  const url = `/tables/${datasource}/${encodeURIComponent(tableName)}/schedule`;
  return connectionId ? `${url}?connection_id=${encodeURIComponent(connectionId)}` : url;
}

export function tablesDependencyCatalogUrl(
  datasource: string,
  tableName: string,
  connectionId?: string,
): string {
  const url = `/tables/${datasource}/${encodeURIComponent(tableName)}/dependency/catalog`;
  return connectionId ? `${url}?connection_id=${encodeURIComponent(connectionId)}` : url;
}

export function tablesDependencyValidateUrl(
  datasource: string,
  tableName: string,
  connectionId?: string,
): string {
  const url = `/tables/${datasource}/${encodeURIComponent(tableName)}/dependency/validate`;
  return connectionId ? `${url}?connection_id=${encodeURIComponent(connectionId)}` : url;
}

export function tablesUpstreamHealthUrl(datasource: string, tableName: string, connectionId?: string): string {
  const url = `/tables/${datasource}/${encodeURIComponent(tableName)}/upstream-health`;
  return connectionId ? `${url}?connection_id=${encodeURIComponent(connectionId)}` : url;
}

export function schedulerJobsUrl(connectionIds?: string[]): string {
  if (!connectionIds?.length) return `/scheduler/jobs`;
  const params = new URLSearchParams();
  connectionIds.forEach(id => params.append("connection_id", id));
  return `/scheduler/jobs?${params.toString()}`;
}

export function getApplicationDetails(appId: string): Promise<any> {
  return apiGet<any>(`/applications/${appId}/details`);
}

