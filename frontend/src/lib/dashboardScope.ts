/** Dashboard list item fields used for connection scope matching. */
export type DashboardScopeItem = {
  id?: string;
  value?: string;
  dashboard_id?: string;
  title?: string;
  label?: string;
  name?: string;
};

export type ConnectionDashboardScope = {
  allowed_dashboards?: string[];
};

function boardMatchKeys(d: DashboardScopeItem): Set<string> {
  const keys = new Set<string>();
  for (const field of ["id", "value", "dashboard_id", "title", "label", "name"] as const) {
    const raw = d[field];
    if (raw == null) continue;
    const s = String(raw).trim().toLowerCase();
    if (!s) continue;
    keys.add(s);
    if (s.includes(":")) {
      keys.add(s.split(":", 1)[1] ?? s);
    }
  }
  return keys;
}

/** Client-side mirror of backend ``filter_boards_by_connection_scope`` (strict). */
export function filterDashboardsByConnectionScope<T extends DashboardScopeItem>(
  conn: ConnectionDashboardScope | undefined,
  dashboards: T[]
): T[] {
  const allowedRaw = conn?.allowed_dashboards;
  if (!Array.isArray(allowedRaw) || allowedRaw.length === 0) {
    return dashboards;
  }
  const allowed = new Set(
    allowedRaw.map((v) => String(v).trim().toLowerCase()).filter(Boolean)
  );
  if (allowed.size === 0) {
    return dashboards;
  }
  return dashboards.filter((d) => {
    const keys = boardMatchKeys(d);
    for (const k of keys) {
      if (allowed.has(k)) return true;
    }
    return false;
  });
}
