export type FilterQuery = {
  app?: string;
  severity?: string;
  env?: string;
  status?: string;
  impact?: string;
  searchText?: string;
};

export function parseFilterQuery(str: string): FilterQuery {
  const f: FilterQuery = {};
  // Match key:value pairs or standalone words/quoted-strings
  const tokens = str.match(/(?:[^\s"]+|"[^"]*")+/g) || [];
  const leftover: string[] = [];
  
  for (const t of tokens) {
    if (t.includes(':')) {
      const parts = t.split(':');
      const k = parts[0].toLowerCase();
      // join the rest in case value has a colon, and remove quotes
      const v = parts.slice(1).join(':').replace(/(^"|"$)/g, ''); 
      if (['app','severity','env','status','impact'].includes(k)) {
        (f as any)[k] = v;
        continue;
      }
    }
    leftover.push(t);
  }
  
  if (leftover.length > 0) {
    f.searchText = leftover.join(" ");
  }
  
  return f;
}

export function buildFilterString(f: FilterQuery): string {
  const parts: string[] = [];
  if (f.app) parts.push(`app:${f.app.includes(' ') ? `"${f.app}"` : f.app}`);
  if (f.severity) parts.push(`severity:${f.severity.includes(' ') ? `"${f.severity}"` : f.severity}`);
  if (f.env) parts.push(`env:${f.env.includes(' ') ? `"${f.env}"` : f.env}`);
  if (f.status) parts.push(`status:${f.status.includes(' ') ? `"${f.status}"` : f.status}`);
  if (f.impact) parts.push(`impact:${f.impact.includes(' ') ? `"${f.impact}"` : f.impact}`);
  if (f.searchText) parts.push(f.searchText);
  return parts.join(" ");
}

export function filterQueryToURLParams(f: FilterQuery): URLSearchParams {
  const params = new URLSearchParams();
  if (f.app) params.set('app', f.app.toLowerCase());
  if (f.severity) params.set('severity', f.severity.toLowerCase());
  if (f.status) params.set('status', f.status.toLowerCase());
  if (f.impact) params.set('impact', f.impact.toLowerCase());
  if (f.searchText) params.set('q', f.searchText);
  return params;
}

export function urlParamsToFilterQuery(params: URLSearchParams): FilterQuery {
  const f: FilterQuery = {};
  const app = params.get('app');
  if (app) f.app = app;
  const severity = params.get('severity');
  if (severity) f.severity = severity.toUpperCase(); // Normalize up for internal usage
  const status = params.get('status');
  if (status) f.status = status;
  const impact = params.get('impact');
  if (impact) f.impact = impact;
  const q = params.get('q');
  if (q) f.searchText = q;
  return f;
}

export type DashboardTimeRange = "1H" | "24H" | "7D" | "30D" | "ALL";

export function isAllTimeRange(range: DashboardTimeRange): boolean {
  return range === "ALL";
}

/** Cutoff for client-side time filters; `null` when range is all-time (no cutoff). */
export function timeRangeCutoff(range: DashboardTimeRange): Date | null {
  if (range === "ALL") return null;
  const now = Date.now();
  const ms =
    range === "1H"
      ? 60 * 60 * 1000
      : range === "24H"
        ? 24 * 60 * 60 * 1000
        : range === "7D"
          ? 7 * 24 * 60 * 60 * 1000
          : 30 * 24 * 60 * 60 * 1000;
  return new Date(now - ms);
}

export function timeRangeToTrendDays(range: DashboardTimeRange): number {
  switch (range) {
    case "1H":
    case "24H":
      return 1;
    case "7D":
      return 7;
    case "30D":
      return 30;
    case "ALL":
      // Backend ``GET /dashboard/rule-trends`` caps days at 90.
      return 90;
    default:
      return 7;
  }
}

/** Hours for governance hub / latest-run failure window (aligned with Cloud SQL ``dq_table_runs``). */
export function timeRangeToFailureHours(range: DashboardTimeRange): number {
  switch (range) {
    case "1H":
      return 1;
    case "24H":
      return 24;
    case "7D":
      return 7 * 24;
    case "30D":
      return 30 * 24;
    case "ALL":
      return 90 * 24;
    default:
      return 24;
  }
}

/** Postgres failure window days for KPI strip (aligned with ``get_total_failures_window``). */
export function timeRangeToFailureDays(range: DashboardTimeRange): number {
  switch (range) {
    case "1H":
    case "24H":
      return 1;
    case "7D":
      return 7;
    case "30D":
      return 30;
    case "ALL":
      return 90;
    default:
      return 7;
  }
}

export function failureCountForTimeRange(
  metrics: Record<string, unknown> | undefined,
  range: DashboardTimeRange,
): number {
  const m = metrics || {};
  const key =
    range === "1H" || range === "24H"
      ? "total_fail_count_1d"
      : range === "7D"
        ? "total_fail_count_7d"
        : range === "30D"
          ? "total_fail_count_30d"
          : "total_fail_count_90d";
  const v = m[key];
  if (typeof v === "number" && !Number.isNaN(v)) return v;
  if (range === "24H" && typeof m.total_fail_count_24h === "number") {
    return m.total_fail_count_24h as number;
  }
  return 0;
}

export function timeRangeFailureLabel(range: DashboardTimeRange): string {
  switch (range) {
    case "1H":
      return "Failures (1h)";
    case "24H":
      return "Failures (24h)";
    case "7D":
      return "Failures (7d)";
    case "30D":
      return "Failures (30d)";
    case "ALL":
      return "Failures (all time)";
    default:
      return "Failures";
  }
}

export function timeRangeHubLabel(range: DashboardTimeRange): string {
  switch (range) {
    case "1H":
      return "last 1 hour";
    case "24H":
      return "last 24 hours";
    case "7D":
      return "last 7 days";
    case "30D":
      return "last 30 days";
    case "ALL":
      return "all time";
    default:
      return "selected window";
  }
}

function isoAgeMinutes(iso: string | undefined | null): number | null {
  if (!iso) return null;
  try {
    let normalized = iso;
    if (normalized.includes("T") && !normalized.includes("Z") && !normalized.includes("+")) {
      normalized = `${normalized}Z`;
    }
    const ts = new Date(normalized);
    if (Number.isNaN(ts.getTime())) return null;
    const ageMin = (Date.now() - ts.getTime()) / 60000;
    return ageMin >= 0 ? ageMin : null;
  } catch {
    return null;
  }
}

/** Whether a governance asset had a failure within the dashboard time window. */
export function governanceAssetInTimeRange(
  asset: {
    minutes_since_failure?: number | null;
    fail_count_24h?: number;
    has_active_incident?: boolean;
    latest_ts?: string | null;
    incident?: { created_at?: string };
  },
  range: DashboardTimeRange,
): boolean {
  if (range === "ALL") return true;

  const maxMinutes =
    range === "1H" ? 60 : range === "24H" ? 24 * 60 : range === "7D" ? 7 * 24 * 60 : 30 * 24 * 60;

  const failMins =
    typeof asset.minutes_since_failure === "number" && asset.minutes_since_failure >= 0
      ? asset.minutes_since_failure
      : isoAgeMinutes(asset.latest_ts);

  if ((asset.fail_count_24h || 0) > 0 && failMins !== null && failMins <= maxMinutes) {
    return true;
  }

  if (asset.has_active_incident) {
    const incCreated =
      (asset.incident as { created_at?: string } | undefined)?.created_at ??
      (asset.incident as { createdAt?: string } | undefined)?.createdAt;
    const incMins = isoAgeMinutes(incCreated);
    if (incMins !== null && incMins <= maxMinutes) return true;
  }

  return false;
}
