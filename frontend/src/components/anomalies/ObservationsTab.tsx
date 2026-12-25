import * as React from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useQuery } from "@tanstack/react-query";
import { getAnomalySummary, type AnomalyRuleSummaryItem, type DatasourceType } from "@/lib/api-anomalies";
import { apiGet } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { format } from "date-fns";
import { CheckCircle, AlertTriangle, AlertCircle, XCircle, Clock } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { useConnectionContext } from "@/contexts/ConnectionContext";
import { isTableAllowed } from "@/lib/auth-utils";

type DiscoverTablesResp = {
  datasource: string;
  tables: Array<{ table_name?: string | null }>;
};

const statusColors: Record<string, string> = {
  OK: "bg-green-500/10 text-green-700 dark:text-green-400 border-green-500/20",
  WARN: "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20",
  ALERT: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20",
  SUPPRESSED: "bg-gray-500/10 text-gray-700 dark:text-gray-400 border-gray-500/20",
  ERROR: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20 border-dashed",
};

const statusIcons: Record<string, React.ReactNode> = {
  OK: <CheckCircle className="h-4 w-4" />,
  WARN: <AlertTriangle className="h-4 w-4" />,
  ALERT: <AlertCircle className="h-4 w-4" />,
  SUPPRESSED: <Clock className="h-4 w-4" />,
  ERROR: <XCircle className="h-4 w-4" />,
};

type ParsedTableName = {
  database: string;
  schema: string;
  table: string;
  fullName: string;
};

function parseTableName(tableName: string): ParsedTableName | null {
  if (!tableName) return null;
  const parts = tableName.split(".").filter(Boolean);
  if (parts.length === 3) {
    // catalog.schema.table or database.schema.table
    return {
      database: parts[0],
      schema: parts[1],
      table: parts[2],
      fullName: tableName,
    };
  } else if (parts.length === 2) {
    // schema.table (default database)
    return {
      database: "default",
      schema: parts[0],
      table: parts[1],
      fullName: tableName,
    };
  } else if (parts.length === 1) {
    // table only (default database and schema)
    return {
      database: "default",
      schema: "default",
      table: parts[0],
      fullName: tableName,
    };
  }
  return null;
}

type ObservationsTabProps = { connectionIds?: string[] | null };

export function ObservationsTab({ connectionIds }: ObservationsTabProps = {}) {
  const [datasourceFilter, setDatasourceFilter] = React.useState<DatasourceType | "ALL">("ALL");
  const [databaseFilter, setDatabaseFilter] = React.useState<string>("ALL");
  const [schemaFilter, setSchemaFilter] = React.useState<string>("ALL");
  const [tableFilter, setTableFilter] = React.useState<string>("ALL");
  const [metricFilter, setMetricFilter] = React.useState<string>("ALL");

  const summaryQuery = useQuery({
    queryKey: ["anomaly-summary-observations", connectionIds],
    queryFn: () => getAnomalySummary(connectionIds),
    enabled: !!connectionIds && connectionIds.length > 0,
    staleTime: 30_000,
  });

  // For table discovery, if multiple connections are selected, we'll try to use one from the active datasource.
  // Note: For now, discovery still uses a single connection ID. 
  // We'll use the first IDs that match the datasource filter if possible.
  const tablesDiscoverQuery = useQuery({
    queryKey: ["tables_discover", datasourceFilter, connectionIds],
    queryFn: async () => {
      if (datasourceFilter === "ALL" || !connectionIds || connectionIds.length === 0) {
        return { datasource: "", tables: [] };
      }
      // Try to find a connection ID that might belong to this datasource (not strictly guaranteed without more mapping, 
      // but the API will return 404/error if it's the wrong datasource anyway)
      // For now we just use the first one.
      const firstId = connectionIds[0];
      return apiGet<DiscoverTablesResp>(`/tables/${datasourceFilter}/discover?connection_id=${encodeURIComponent(firstId)}`)
        .catch(() => ({ datasource: datasourceFilter, tables: [] }));
    },
    enabled: datasourceFilter !== "ALL" && !!connectionIds && connectionIds.length > 0,
    staleTime: 60_000,
  });

  const { user, isSuperAdmin } = useAuth();
  const { connections } = useConnectionContext();

  const rows: AnomalyRuleSummaryItem[] = React.useMemo(() => {
    const list = summaryQuery.data?.rules_summary ?? [];
    if (isSuperAdmin) return list;

    const scope = {
      allowedDatasources: user?.allowedDatasources || [],
      allowedConnections: user?.allowedConnections || [],
      allowedTables: user?.allowedTables || [],
    };

    return list.filter(r => {
      return (connectionIds || []).some(id => {
        const conn = connections.find(c => c.id === id);
        if (!conn) return false;
        const dsMatch = (conn.datasource || "").toLowerCase() === (r.datasource || "").toLowerCase();
        if (!dsMatch) return false;

        return isTableAllowed(scope, r.datasource, conn.connection_name, r.table_name, conn.id, isSuperAdmin);
      });
    });
  }, [summaryQuery.data?.rules_summary, connectionIds, connections, user, isSuperAdmin]);

  // Parse all table names and build hierarchy
  const parsedTables = React.useMemo(() => {
    const fromRules = rows.map((r) => r.table_name).filter(Boolean) as string[];
    const fromDiscover =
      datasourceFilter !== "ALL"
        ? (tablesDiscoverQuery.data?.tables ?? []).map((t) => t.table_name).filter((x): x is string => !!x)
        : [];
    const allTables = Array.from(new Set([...fromRules, ...fromDiscover]));
    return allTables.map(parseTableName).filter((x): x is ParsedTableName => x !== null);
  }, [rows, datasourceFilter, tablesDiscoverQuery.data?.tables]);

  // Database options: unique databases from parsed tables
  // When datasource is selected, show databases from discovered tables OR from rules matching that datasource
  const databaseOptions = React.useMemo(() => {
    if (datasourceFilter === "ALL") {
      // Show all databases from all parsed tables (from rules)
      const set = new Set(parsedTables.map((pt) => pt.database));
      return Array.from(set).sort();
    }
    // When datasource is selected: include tables from discovered tables OR from rules with that datasource
    const discoveredTableNames = new Set(
      (tablesDiscoverQuery.data?.tables ?? []).map((t) => t.table_name).filter((x): x is string => !!x)
    );
    const ruleTableNames = new Set(
      rows.filter((r) => r.datasource === datasourceFilter).map((r) => r.table_name).filter(Boolean)
    );
    const filtered = parsedTables.filter((pt) => {
      return discoveredTableNames.has(pt.fullName) || ruleTableNames.has(pt.fullName);
    });
    const set = new Set(filtered.map((pt) => pt.database));
    return Array.from(set).sort();
  }, [parsedTables, datasourceFilter, rows, tablesDiscoverQuery.data?.tables]);

  // Schema options: unique schemas from parsed tables matching selected database
  const schemaOptions = React.useMemo(() => {
    if (databaseFilter === "ALL") return [];
    let filtered = parsedTables.filter((pt) => pt.database === databaseFilter);
    if (datasourceFilter !== "ALL") {
      // When datasource is selected, filter to tables from discovered tables OR rules with that datasource
      const discoveredTableNames = new Set(
        (tablesDiscoverQuery.data?.tables ?? []).map((t) => t.table_name).filter((x): x is string => !!x)
      );
      const ruleTableNames = new Set(
        rows.filter((r) => r.datasource === datasourceFilter).map((r) => r.table_name).filter(Boolean)
      );
      filtered = filtered.filter((pt) => discoveredTableNames.has(pt.fullName) || ruleTableNames.has(pt.fullName));
    }
    const set = new Set(filtered.map((pt) => pt.schema));
    return Array.from(set).sort();
  }, [parsedTables, databaseFilter, datasourceFilter, rows, tablesDiscoverQuery.data?.tables]);

  // Table options: unique tables from parsed tables matching selected database + schema
  // Returns objects with fullName (for filtering) and table name (for display)
  const tableOptions = React.useMemo(() => {
    if (databaseFilter === "ALL" || schemaFilter === "ALL") return [];
    let filtered = parsedTables.filter((pt) => pt.database === databaseFilter && pt.schema === schemaFilter);
    if (datasourceFilter !== "ALL") {
      // When datasource is selected, filter to tables from discovered tables OR rules with that datasource
      const discoveredTableNames = new Set(
        (tablesDiscoverQuery.data?.tables ?? []).map((t) => t.table_name).filter((x): x is string => !!x)
      );
      const ruleTableNames = new Set(
        rows.filter((r) => r.datasource === datasourceFilter).map((r) => r.table_name).filter(Boolean)
      );
      filtered = filtered.filter((pt) => discoveredTableNames.has(pt.fullName) || ruleTableNames.has(pt.fullName));
    }
    // Deduplicate by fullName, keeping the parsed table info
    const map = new Map<string, ParsedTableName>();
    filtered.forEach((pt) => {
      // Ensure fullName is a valid string
      if (pt && pt.fullName && typeof pt.fullName === "string" && !map.has(pt.fullName)) {
        map.set(pt.fullName, pt);
      }
    });
    return Array.from(map.values()).sort((a, b) => a.table.localeCompare(b.table));
  }, [parsedTables, databaseFilter, schemaFilter, datasourceFilter, rows, tablesDiscoverQuery.data?.tables]);

  const filteredRows = React.useMemo(() => {
    return rows.filter((r) => {
      if (datasourceFilter !== "ALL" && r.datasource !== datasourceFilter) return false;
      if (metricFilter !== "ALL" && r.metric_name !== metricFilter) return false;

      // Filter by database/schema/table hierarchy
      if (databaseFilter !== "ALL" || schemaFilter !== "ALL" || tableFilter !== "ALL") {
        const parsed = parseTableName(r.table_name);
        if (!parsed) return false; // Skip if can't parse

        if (databaseFilter !== "ALL" && parsed.database !== databaseFilter) return false;
        if (schemaFilter !== "ALL" && parsed.schema !== schemaFilter) return false;
        if (tableFilter !== "ALL" && parsed.fullName !== tableFilter) return false;
      }

      return true;
    });
  }, [rows, datasourceFilter, databaseFilter, schemaFilter, tableFilter, metricFilter]);

  // Metric options: filter by selected table if a table is selected
  const metricOptions = React.useMemo(() => {
    let filtered = rows;

    // If a table is selected, only show metrics for that table
    if (tableFilter !== "ALL") {
      filtered = filtered.filter((r) => r.table_name === tableFilter);
    }
    // Also apply datasource/database/schema filters for metric options
    if (datasourceFilter !== "ALL") {
      filtered = filtered.filter((r) => r.datasource === datasourceFilter);
    }
    if (databaseFilter !== "ALL" || schemaFilter !== "ALL") {
      filtered = filtered.filter((r) => {
        const parsed = parseTableName(r.table_name);
        if (!parsed) return false;
        if (databaseFilter !== "ALL" && parsed.database !== databaseFilter) return false;
        if (schemaFilter !== "ALL" && parsed.schema !== schemaFilter) return false;
        return true;
      });
    }

    const set = new Set(filtered.map((r) => r.metric_name).filter(Boolean));
    return Array.from(set).sort();
  }, [rows, datasourceFilter, databaseFilter, schemaFilter, tableFilter]);

  const formatTs = (ts: string | null | undefined) => {
    if (!ts) return "N/A";
    try {
      const d = new Date(ts);
      return isNaN(d.getTime()) ? "N/A" : format(d, "MMM d, yyyy HH:mm");
    } catch {
      return "N/A";
    }
  };

  // Reset filters when parent filter changes
  React.useEffect(() => {
    if (databaseFilter !== "ALL" && !databaseOptions.includes(databaseFilter)) {
      setDatabaseFilter("ALL");
      setSchemaFilter("ALL");
      setTableFilter("ALL");
    }
  }, [datasourceFilter, databaseOptions, databaseFilter]);

  React.useEffect(() => {
    if (schemaFilter !== "ALL" && !schemaOptions.includes(schemaFilter)) {
      setSchemaFilter("ALL");
      setTableFilter("ALL");
    }
  }, [databaseFilter, schemaOptions, schemaFilter]);

  React.useEffect(() => {
    if (tableFilter !== "ALL") {
      const tableOptionFullNames = tableOptions.map((pt) => pt.fullName);
      if (!tableOptionFullNames.includes(tableFilter)) {
        setTableFilter("ALL");
      }
    }
  }, [schemaFilter, tableOptions, tableFilter]);

  // Reset metric filter when table changes and current metric is not available for the new table
  React.useEffect(() => {
    if (metricFilter !== "ALL" && !metricOptions.includes(metricFilter)) {
      setMetricFilter("ALL");
    }
  }, [tableFilter, metricOptions, metricFilter]);

  const allRules = summaryQuery.data?.rules_summary ?? [];
  const hasNoRules = !summaryQuery.isLoading && !summaryQuery.error && allRules.length === 0;

  return (
    <div className="h-full flex flex-col overflow-hidden">
      <div className="flex flex-col gap-3 p-4 border-b bg-muted/30">
        <div className="flex flex-wrap items-end gap-4">
          <div className="grid gap-1.5">
            <Label className="text-xs text-muted-foreground">Datasource</Label>
            <Select value={datasourceFilter} onValueChange={(v) => setDatasourceFilter(v as DatasourceType | "ALL")}>
              <SelectTrigger className="w-[160px] h-9">
                <SelectValue placeholder="All" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="ALL">All</SelectItem>
                <SelectItem value="databricks">Databricks</SelectItem>
                <SelectItem value="snowflake">Snowflake</SelectItem>
                <SelectItem value="bigquery">BigQuery</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label className="text-xs text-muted-foreground">Database</Label>
            <Select
              value={databaseFilter}
              onValueChange={(v) => {
                setDatabaseFilter(v);
                setSchemaFilter("ALL");
                setTableFilter("ALL");
              }}
              disabled={datasourceFilter === "ALL" ? databaseOptions.length === 0 : tablesDiscoverQuery.isLoading}
            >
              <SelectTrigger className="w-[180px] h-9">
                <SelectValue
                  placeholder={
                    datasourceFilter === "ALL"
                      ? "All"
                      : tablesDiscoverQuery.isLoading
                        ? "Loading..."
                        : databaseOptions.length === 0
                          ? "No databases"
                          : "All"
                  }
                />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="ALL">All</SelectItem>
                {databaseOptions.map((db) => (
                  <SelectItem key={db} value={db}>
                    {db}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label className="text-xs text-muted-foreground">Schema</Label>
            <Select
              value={schemaFilter}
              onValueChange={(v) => {
                setSchemaFilter(v);
                setTableFilter("ALL");
              }}
              disabled={databaseFilter === "ALL" || schemaOptions.length === 0}
            >
              <SelectTrigger className="w-[180px] h-9">
                <SelectValue placeholder={databaseFilter === "ALL" ? "Select database first" : schemaOptions.length === 0 ? "No schemas" : "All"} />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="ALL">All</SelectItem>
                {schemaOptions.map((schema) => (
                  <SelectItem key={schema} value={schema}>
                    {schema}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label className="text-xs text-muted-foreground">Table</Label>
            <Select
              value={tableFilter}
              onValueChange={(v) => {
                // Ensure we always set a string value
                setTableFilter(typeof v === "string" ? v : "ALL");
              }}
              disabled={schemaFilter === "ALL" || tableOptions.length === 0}
            >
              <SelectTrigger className="w-[240px] h-9">
                <SelectValue
                  placeholder={
                    schemaFilter === "ALL"
                      ? "Select schema first"
                      : tableOptions.length === 0
                        ? "No tables"
                        : "All"
                  }
                />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="ALL">All</SelectItem>
                {tableOptions
                  .filter((pt) => pt && pt.fullName && typeof pt.fullName === "string" && pt.table)
                  .map((pt) => (
                    <SelectItem key={pt.fullName} value={pt.fullName}>
                      {String(pt.table)}
                    </SelectItem>
                  ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label className="text-xs text-muted-foreground">Metric</Label>
            <Select
              value={metricFilter}
              onValueChange={setMetricFilter}
              disabled={tableFilter !== "ALL" && metricOptions.length === 0}
            >
              <SelectTrigger className="w-[200px] h-9">
                <SelectValue
                  placeholder={
                    tableFilter !== "ALL" && metricOptions.length === 0
                      ? "No metrics for table"
                      : "All"
                  }
                />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="ALL">All</SelectItem>
                {metricOptions.map((m) => (
                  <SelectItem key={m} value={m}>
                    {m}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="text-xs text-muted-foreground ml-2">
            {filteredRows.length} observation{filteredRows.length !== 1 ? "s" : ""}
          </div>
        </div>
      </div>

      <Card className="flex-1 min-h-0 mx-4 mb-4 flex flex-col overflow-hidden">
        <CardHeader className="flex-shrink-0 py-3">
          <CardTitle className="text-sm font-medium">Latest observations by rule</CardTitle>
          <p className="text-xs text-muted-foreground mt-0.5">
            One row per anomaly rule; filters apply at datasource, database, schema, table, and metric level.
          </p>
        </CardHeader>
        <CardContent className="flex-1 min-h-0 p-0 flex flex-col">
          {summaryQuery.isLoading ? (
            <div className="px-4 pb-4">
              <Skeleton className="h-[320px] w-full rounded-md" />
            </div>
          ) : (
            <>
              <div className="grid grid-cols-[minmax(140px,1fr)_minmax(180px,1.5fr)_100px_120px_100px_160px] gap-3 border-b px-4 py-2 text-xs font-medium text-muted-foreground bg-muted/30">
                <div>Metric</div>
                <div>Table</div>
                <div>Datasource</div>
                <div className="text-center">Status</div>
                <div className="text-right">Value</div>
                <div className="text-right">Latest run</div>
              </div>
              <ScrollArea className="flex-1">
                <div className="divide-y">
                  {filteredRows.map((r) => (
                    <div
                      key={r.anomaly_rule_id}
                      className="grid grid-cols-[minmax(140px,1fr)_minmax(180px,1.5fr)_100px_120px_100px_160px] gap-3 items-center px-4 py-2.5 text-sm hover:bg-muted/20"
                    >
                      <div className="font-medium truncate" title={r.metric_name}>
                        {r.metric_name || "N/A"}
                      </div>
                      <div className="truncate text-muted-foreground" title={r.table_name}>
                        {r.table_name || "N/A"}
                      </div>
                      <div className="text-muted-foreground capitalize">{r.datasource || "N/A"}</div>
                      <div className="flex justify-center">
                        <Badge
                          variant="outline"
                          className={cn("text-xs", statusColors[r.latest_status] ?? "bg-muted text-muted-foreground")}
                        >
                          <span className="mr-1">{statusIcons[r.latest_status] ?? null}</span>
                          {r.latest_status || "N/A"}
                        </Badge>
                      </div>
                      <div className="text-right tabular-nums">
                        {r.latest_observed_value != null ? Number(r.latest_observed_value).toFixed(2) : "N/A"}
                      </div>
                      <div className="text-right text-muted-foreground text-xs tabular-nums">
                        {formatTs(r.latest_ts)}
                      </div>
                    </div>
                  ))}
                </div>
                {summaryQuery.error && (
                  <div className="px-4 py-8 text-center text-sm text-destructive space-y-2">
                    <p className="font-medium">Failed to load summary</p>
                    <p className="text-xs">
                      {summaryQuery.error instanceof Error
                        ? summaryQuery.error.message
                        : "Check that the backend is running and anomaly rules are configured."}
                    </p>
                  </div>
                )}
                {!summaryQuery.isLoading && !summaryQuery.error && hasNoRules && (
                  <div className="px-4 py-12 text-center max-w-md mx-auto space-y-4">
                    <div className="flex justify-center">
                      <div className="rounded-full bg-muted p-4">
                        <AlertCircle className="h-8 w-8 text-muted-foreground/60" />
                      </div>
                    </div>
                    <div className="space-y-2">
                      <p className="font-semibold text-lg text-foreground">No enabled rules found</p>
                      <p className="text-sm text-muted-foreground">
                        Observations only appear for rules that are currently <strong>enabled</strong> and have been executed.
                      </p>
                    </div>
                    <div className="bg-muted/50 rounded-lg p-4 text-left space-y-3 border border-dashed">
                      <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Quick Start Guide:</p>
                      <ul className="text-xs text-muted-foreground space-y-2">
                        <li className="flex gap-2">
                          <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-primary/10 text-[10px] font-bold text-primary">1</span>
                          <span>Go to the <strong>Anomaly Rules</strong> tab.</span>
                        </li>
                        <li className="flex gap-2">
                          <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-primary/10 text-[10px] font-bold text-primary">2</span>
                          <span>Ensure your rule is <strong>toggled on</strong>.</span>
                        </li>
                        <li className="flex gap-2">
                          <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-primary/10 text-[10px] font-bold text-primary">3</span>
                          <span>Click <strong>"Run Now"</strong> to generate the first observation.</span>
                        </li>
                      </ul>
                    </div>
                    <Button variant="outline" onClick={() => (document.querySelector('[value="rules"]') as HTMLButtonElement)?.click()}>
                      View Anomaly Rules
                    </Button>
                  </div>
                )}
                {!summaryQuery.isLoading && !summaryQuery.error && !hasNoRules && filteredRows.length === 0 && (
                  <div className="px-4 py-8 text-center text-sm text-muted-foreground space-y-2">
                    <p className="font-medium">No observations match the current filters</p>
                    <p className="text-xs">
                      Found {allRules.length} rule{allRules.length !== 1 ? "s" : ""} total, but none match the selected filters.
                      Try changing datasource, database, schema, table, or metric.
                    </p>
                    {process.env.NODE_ENV === "development" && (
                      <details className="mt-4 text-left text-xs">
                        <summary className="cursor-pointer text-muted-foreground">Debug info</summary>
                        <div className="mt-2 space-y-1 font-mono">
                          <div>Total rules: {allRules.length}</div>
                          <div>Filtered rules: {filteredRows.length}</div>
                          <div>Filters: datasource={datasourceFilter}, db={databaseFilter}, schema={schemaFilter}, table={tableFilter}, metric={metricFilter}</div>
                          <div className="mt-2">All rule tables:</div>
                          <ul className="list-disc list-inside ml-2">
                            {allRules.slice(0, 10).map((r) => (
                              <li key={r.anomaly_rule_id}>
                                {r.table_name} ({r.datasource}) - {r.metric_name}
                              </li>
                            ))}
                            {allRules.length > 10 && <li>... and {allRules.length - 10} more</li>}
                          </ul>
                        </div>
                      </details>
                    )}
                  </div>
                )}
              </ScrollArea>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
