import * as React from "react";
import { listConnections, type Connection } from "@/lib/api-integrations-connections";
import { useQueries, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "./AuthContext";
import { ApiError } from "@/lib/api";
import { AUTH_DISABLED, INTEGRATION_DATASOURCES, shouldSkipLocalAuth } from "@/lib/demo-config";

/** Connections list is local JSON on backend — allow headroom when API is cold-starting. */
const CONNECTIONS_LIST_TIMEOUT_MS = import.meta.env.DEV ? 45_000 : 60_000;

export type Datasource = "databricks" | "aws_athena" | "clickhouse" | "postgresql";

type ConnectionContextValue = {
  activeConnectionId: Partial<Record<Datasource, string[]>>;
  setActiveConnectionId: (datasource: Datasource, connectionId: string | null) => void;
  toggleConnectionId: (datasource: Datasource, connectionId: string) => void;
  connections: Connection[];
  /** True only when there is no connection data yet (first load). */
  isLoading: boolean;
  /** True when re-fetching connections while stale/cached data is already shown. */
  isRefreshing: boolean;
  isError: boolean;
  refreshConnections: (datasource?: Datasource) => Promise<void>;
  selectedTable: string | null;
  setSelectedTable: (table: string | null) => void;
  selectedDs: string | null;
  setSelectedDs: (ds: string | null) => void;
};

const STORAGE_KEY = "dq_active_connection_id_v2";
const TABLE_STORAGE_KEY = "dq_selected_table";
const DS_STORAGE_KEY = "dq_selected_ds";

function loadFromStorage(): Partial<Record<Datasource, string[]>> {
  try {
    const rawv2 = localStorage.getItem(STORAGE_KEY);
    if (!rawv2) return {};
    const parsed = JSON.parse(rawv2);
    const out: Partial<Record<Datasource, string[]>> = {};
    for (const key in parsed) {
      const val = parsed[key];
      if (Array.isArray(val)) {
        out[key as Datasource] = val.filter(v => typeof v === "string");
      }
    }
    return out;
  } catch {
    return {};
  }
}

function saveToStorage(value: Partial<Record<Datasource, string[]>>) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(value));
  } catch { /* ignore */ }
}

const CONNECTIONS_CACHE_KEY = "dq_connections_cache_v1";
const CONNECTIONS_CACHE_TS_KEY = "dq_connections_cache_ts_v1";
/** Persist connection list across tab/browser restarts for instant Integrations / scope UI. */
const CONNECTIONS_CACHE_TTL_MS = 24 * 60 * 60 * 1000;

function loadConnectionsCache(): Connection[] {
  try {
    const ts = Number(localStorage.getItem(CONNECTIONS_CACHE_TS_KEY) || "0");
    if (!ts || Date.now() - ts > CONNECTIONS_CACHE_TTL_MS) return [];
    const raw = localStorage.getItem(CONNECTIONS_CACHE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveConnectionsCache(connections: Connection[]) {
  try {
    if (connections.length) {
      localStorage.setItem(CONNECTIONS_CACHE_KEY, JSON.stringify(connections));
      localStorage.setItem(CONNECTIONS_CACHE_TS_KEY, String(Date.now()));
    }
  } catch { /* ignore */ }
}

const ConnectionContext = React.createContext<ConnectionContextValue | null>(null);

export function ConnectionProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const { token, isWorkspaceNative } = useAuth();
  const skipLocalAuth = shouldSkipLocalAuth(isWorkspaceNative);
  const [activeConnectionId, setState] = React.useState<Partial<Record<Datasource, string[]>>>(loadFromStorage);

  const [selectedTable, setSTable] = React.useState<string | null>(() => localStorage.getItem(TABLE_STORAGE_KEY));
  const [selectedDs, setSDs] = React.useState<string | null>(() => localStorage.getItem(DS_STORAGE_KEY));

  const setSelectedTable = React.useCallback((table: string | null) => {
    setSTable(table);
    if (table) localStorage.setItem(TABLE_STORAGE_KEY, table);
    else localStorage.removeItem(TABLE_STORAGE_KEY);
  }, []);

  const setSelectedDs = React.useCallback((ds: string | null) => {
    setSDs(ds);
    if (ds) localStorage.setItem(DS_STORAGE_KEY, ds);
    else localStorage.removeItem(DS_STORAGE_KEY);
  }, []);

  const connectionQueries = useQueries({
    queries: INTEGRATION_DATASOURCES.map(ds => ({
      queryKey: ["integrations-connections", ds],
      queryFn: async () => {
        try {
          const res = await listConnections(ds, CONNECTIONS_LIST_TIMEOUT_MS);
          return res;
        } catch (err) {
          console.error(`Failed to fetch ${ds} connections:`, err);
          if (import.meta.env.DEV && err instanceof ApiError && err.status === 408) {
            console.warn(
              `[connections] ${ds} list timed out — backend may still be starting. ` +
                "Cached connections are shown when available; retry after Application startup complete.",
            );
          }
          const cached = loadConnectionsCache().filter(
            (c) => (c.datasource || "").toLowerCase() === ds,
          );
          if (cached.length) {
            return { datasource: ds, connections: cached };
          }
          throw err;
        }
      },
      staleTime: 600_000,
      gcTime: 30 * 60 * 1000,
      placeholderData: () => {
        const cached = loadConnectionsCache().filter(
          (c) => (c.datasource || "").toLowerCase() === ds,
        );
        return cached.length ? { datasource: ds, connections: cached } : undefined;
      },
      enabled: skipLocalAuth || !!token,
    }))
  });

  const connections = React.useMemo(() => {
    const allowed = new Set(INTEGRATION_DATASOURCES);
    return connectionQueries
      .flatMap((q) => (q.data as { connections?: Connection[] })?.connections ?? [])
      .filter((c) => allowed.has((c.datasource || "").toLowerCase() as (typeof INTEGRATION_DATASOURCES)[number]));
  }, [connectionQueries]);

  React.useEffect(() => {
    if (connections.length) saveConnectionsCache(connections);
  }, [connections]);

  const hasAnyConnectionRows = connections.length > 0;

  const isLoading = connectionQueries.some(
    (q) => q.isPending && !((q.data as { connections?: Connection[] })?.connections?.length),
  ) && !hasAnyConnectionRows;

  const isRefreshing = connectionQueries.some(
    (q) => q.isFetching && ((q.data as { connections?: Connection[] })?.connections?.length ?? 0) > 0,
  );
  const isError = connectionQueries.every((q) => q.isError) && !hasAnyConnectionRows;

  // Drop stale ids from localStorage; auto-select when exactly one scoped connection exists.
  React.useEffect(() => {
    if (isLoading || !hasAnyConnectionRows) return;
    if (!skipLocalAuth && !token) return;

    setState((prev) => {
      const next = { ...prev };
      let changed = false;

      for (const ds of INTEGRATION_DATASOURCES) {
        const currentIds = next[ds] || [];
        const validIdsForDs = connections
          .filter((c) => (c.datasource || "").toLowerCase() === ds)
          .map((c) => c.id)
          .filter(Boolean) as string[];

        let target = currentIds.filter((id) => validIdsForDs.includes(id));

        if (target.length === 0 && validIdsForDs.length === 1) {
          target = [validIdsForDs[0]];
        }

        if (target.length === 0) {
          if (next[ds]) {
            delete next[ds];
            changed = true;
          }
        } else if (target.join(",") !== currentIds.join(",")) {
          next[ds] = target;
          changed = true;
        }
      }

      if (changed) saveToStorage(next);
      return changed ? next : prev;
    });
  }, [isLoading, hasAnyConnectionRows, skipLocalAuth, token, connections]);

  const refreshConnections = React.useCallback(async (datasource?: Datasource) => {
    const targets = datasource ? [datasource] : INTEGRATION_DATASOURCES;
    await Promise.all(
      targets.map(ds =>
        queryClient.invalidateQueries({ queryKey: ["integrations-connections", ds] })
      )
    );
  }, [queryClient]);

  const setActiveConnectionId = React.useCallback((datasource: Datasource, connectionId: string | null) => {
    setState((prev) => {
      const next = { ...prev };
      if (connectionId) next[datasource] = [connectionId];
      else delete next[datasource];
      saveToStorage(next);
      return next;
    });
  }, []);

  const toggleConnectionId = React.useCallback((datasource: Datasource, connectionId: string) => {
    setState((prev) => {
      const next = { ...prev };
      const current = next[datasource] || [];
      if (current.includes(connectionId)) {
        next[datasource] = current.filter(id => id !== connectionId);
        if (next[datasource]?.length === 0) delete next[datasource];
      } else {
        next[datasource] = [...current, connectionId];
      }
      saveToStorage(next);
      return next;
    });
  }, []);

  const value = React.useMemo(
    () => ({
      activeConnectionId,
      setActiveConnectionId,
      toggleConnectionId,
      connections,
      isLoading,
      isRefreshing,
      isError,
      refreshConnections,
      selectedTable,
      setSelectedTable,
      selectedDs,
      setSelectedDs
    }),
    [activeConnectionId, setActiveConnectionId, toggleConnectionId, connections, isLoading, isRefreshing, isError, refreshConnections, selectedTable, setSelectedTable, selectedDs, setSelectedDs]
  );


  return <ConnectionContext.Provider value={value}>{children}</ConnectionContext.Provider>;
}

export function useConnectionContext() {
  const ctx = React.useContext(ConnectionContext);
  if (!ctx) {
    return {
      activeConnectionId: {} as Partial<Record<Datasource, string[]>>,
      setActiveConnectionId: () => { },
      toggleConnectionId: () => { },
      connections: [],
      isLoading: false,
      isRefreshing: false,
      isError: false,
      refreshConnections: async () => { },
      selectedTable: null,
      setSelectedTable: () => { },
      selectedDs: null,
      setSelectedDs: () => { },
    };
  }
  return ctx;
}
