import * as React from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Separator } from "@/components/ui/separator";
import { toast } from "@/hooks/use-toast";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPatchJson, apiPostJson } from "@/lib/api";

type DatasourceKey = "databricks" | "snowflake" | "bigquery";

type ListTablesResp = {
  datasource: string;
  tables: Array<{ table_name?: string | null }>;
};

type AnomalyItem = {
  id: string;
  pk?: string;
  sk?: string;
  metric?: string;
  value?: number;
  z_score?: number;
  severity?: string;
  status?: "open" | "ack" | "closed";
  created_at?: string;
  details_json?: string;
};

type ListAnomaliesResp = {
  datasource: string;
  table_name: string;
  days: number;
  items: AnomalyItem[];
};

function errMsg(e: unknown) {
  return e instanceof Error ? e.message : String(e);
}

function parseTableName(sk?: string) {
  if (!sk) return "";
  const m = sk.match(/TABLE#(.+)$/);
  return m ? m[1] : "";
}

export default function AnomaliesLegacy() {
  const qc = useQueryClient();
  const [open, setOpen] = React.useState(false);
  const [selected, setSelected] = React.useState<AnomalyItem | null>(null);

  const [days, setDays] = React.useState(7);
  const [datasource, setDatasource] = React.useState<DatasourceKey>("snowflake");
  const [tableName, setTableName] = React.useState<string>("");
  const [metricFilter, setMetricFilter] = React.useState<string>("all");

  const snowTables = useQuery({
    queryKey: ["tables_list", "snowflake"],
    queryFn: () => apiGet<ListTablesResp>("/tables/snowflake/list"),
    staleTime: 10_000,
  });
  const dbrTables = useQuery({
    queryKey: ["tables_list", "databricks"],
    queryFn: () => apiGet<ListTablesResp>("/tables/databricks/list"),
    staleTime: 10_000,
  });
  const bqTables = useQuery({
    queryKey: ["tables_list", "bigquery"],
    queryFn: () => apiGet<ListTablesResp>("/tables/bigquery/list"),
    staleTime: 10_000,
  });

  const tableOptions = React.useMemo(() => {
    const out: Array<{ ds: DatasourceKey; table: string }> = [];
    for (const t of snowTables.data?.tables ?? []) if (t.table_name) out.push({ ds: "snowflake", table: String(t.table_name) });
    for (const t of dbrTables.data?.tables ?? []) if (t.table_name) out.push({ ds: "databricks", table: String(t.table_name) });
    for (const t of bqTables.data?.tables ?? []) if (t.table_name) out.push({ ds: "bigquery", table: String(t.table_name) });
    out.sort((a, b) => `${a.ds}.${a.table}`.localeCompare(`${b.ds}.${b.table}`));
    return out;
  }, [dbrTables.data?.tables, snowTables.data?.tables, bqTables.data?.tables]);

  React.useEffect(() => {
    if (!tableName && tableOptions.length > 0) {
      setDatasource(tableOptions[0].ds);
      setTableName(tableOptions[0].table);
    }
  }, [tableName, tableOptions]);

  const anomaliesQuery = useQuery({
    enabled: !!tableName,
    queryKey: ["anomalies", datasource, tableName, days],
    queryFn: () =>
      apiGet<ListAnomaliesResp>(
        `/anomalies?datasource=${encodeURIComponent(datasource)}&table_name=${encodeURIComponent(tableName)}&days=${days}`,
      ),
    staleTime: 10_000,
  });

  const recomputeMut = useMutation({
    mutationFn: () =>
      apiPostJson(
        `/anomalies/recompute?datasource=${encodeURIComponent(datasource)}&table_name=${encodeURIComponent(tableName)}&days=${days}`,
        {},
      ),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["anomalies", datasource, tableName, days] });
      toast({ title: "Recomputed", description: "Anomalies recomputed from recent history." });
    },
    onError: (e: unknown) => toast({ title: "Recompute failed", description: errMsg(e) }),
  });

  const statusMut = useMutation({
    mutationFn: ({ id, status }: { id: string; status: "open" | "ack" | "closed" }) =>
      apiPatchJson(`/anomalies/${encodeURIComponent(id)}/status`, { status }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["anomalies", datasource, tableName, days] });
      toast({ title: "Updated", description: "Anomaly status updated." });
    },
    onError: (e: unknown) => toast({ title: "Update failed", description: errMsg(e) }),
  });

  const items = React.useMemo(() => {
    const raw = anomaliesQuery.data?.items ?? [];
    const filtered = metricFilter === "all" ? raw : raw.filter((a) => String(a.metric ?? "") === metricFilter);
    return filtered;
  }, [anomaliesQuery.data?.items, metricFilter]);

  return (
    <div className="h-full overflow-hidden">
      <div className="flex h-full flex-col gap-3 p-3">
        <header className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-lg font-semibold">Anomalies</h1>
            <p className="text-sm text-muted-foreground">From DynamoDB anomaly store (no hard-coded rows)</p>
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <div className="grid gap-1">
              <Label className="text-xs text-muted-foreground">Days</Label>
              <Input
                className="h-9 w-[140px]"
                value={String(days)}
                onChange={(e) => setDays(Math.max(1, Math.min(365, Number(e.target.value || 7))))}
              />
            </div>
            <div className="grid gap-1">
              <Label className="text-xs text-muted-foreground">Datasource</Label>
              <Select value={datasource} onValueChange={(v) => setDatasource(v as DatasourceKey)}>
                <SelectTrigger className="h-9 w-[180px]">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="snowflake">Snowflake</SelectItem>
                  <SelectItem value="databricks">Databricks</SelectItem>
                  <SelectItem value="bigquery">BigQuery</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1">
              <Label className="text-xs text-muted-foreground">Table</Label>
              <Select value={tableName} onValueChange={(v) => setTableName(v)}>
                <SelectTrigger className="h-9 w-[280px]">
                  <SelectValue placeholder="Table" />
                </SelectTrigger>
                <SelectContent>
                  {tableOptions
                    .filter((t) => t.ds === datasource)
                    .map((t) => (
                      <SelectItem key={t.table} value={t.table}>
                        {t.table}
                      </SelectItem>
                    ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1">
              <Label className="text-xs text-muted-foreground">Metric</Label>
              <Select value={metricFilter} onValueChange={setMetricFilter}>
                <SelectTrigger className="h-9 w-[220px]">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All</SelectItem>
                  {Array.from(new Set((anomaliesQuery.data?.items ?? []).map((a) => String(a.metric ?? "")).filter(Boolean))).map((m) => (
                    <SelectItem key={m} value={m}>
                      {m}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <Button variant="secondary" size="sm" onClick={() => recomputeMut.mutate()} disabled={!tableName || recomputeMut.isPending}>
              Recompute
            </Button>
          </div>
        </header>

        <section className="grid min-h-0 flex-1 grid-cols-1 gap-3">
          <Card className="min-h-0">
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className="text-sm">Anomaly Stream</CardTitle>
            </CardHeader>
            <CardContent className="min-h-0 p-0">
              <div className="grid grid-cols-[220px_160px_120px_120px_120px_180px] gap-3 border-b px-4 py-2 text-xs text-muted-foreground">
                <div>Anomaly ID</div>
                <div>Metric</div>
                <div className="text-right">Value</div>
                <div className="text-right">Z</div>
                <div>Status</div>
                <div>Timestamp</div>
              </div>
              <ScrollArea className="h-[calc(100%-44px)]">
                <div className="divide-y">
                  {items.map((a) => (
                    <button
                      key={a.id}
                      type="button"
                      onClick={() => {
                        setSelected(a);
                        setOpen(true);
                      }}
                      className="grid w-full grid-cols-[220px_160px_120px_120px_120px_180px] items-center gap-3 px-4 py-2 text-left text-sm hover:bg-muted/40"
                    >
                      <div className="font-medium truncate">{a.id}</div>
                      <div className="text-muted-foreground truncate">{String(a.metric ?? "—")}</div>
                      <div className="text-right font-medium tabular-nums">{a.value ?? "—"}</div>
                      <div className="text-right text-muted-foreground tabular-nums">{typeof a.z_score === "number" ? a.z_score.toFixed(2) : "—"}</div>
                      <div className="text-muted-foreground">{String(a.status ?? "—")}</div>
                      <div className="text-muted-foreground tabular-nums">{String(a.created_at ?? "—")}</div>
                    </button>
                  ))}
                  {anomaliesQuery.isLoading && <div className="px-4 py-3 text-sm text-muted-foreground">Loading…</div>}
                  {!anomaliesQuery.isLoading && items.length === 0 && (
                    <div className="px-4 py-3 text-sm text-muted-foreground">No anomalies found for this table.</div>
                  )}
                </div>
              </ScrollArea>
            </CardContent>
          </Card>
        </section>

        <Sheet open={open} onOpenChange={setOpen}>
          <SheetContent side="right" className="w-[520px] sm:w-[560px]">
            <SheetHeader>
              <SheetTitle>{selected ? `Anomaly ${selected.id}` : "Anomaly Details"}</SheetTitle>
            </SheetHeader>

            <div className="mt-4 grid gap-4">
              <Card className="shadow-none">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm">Summary</CardTitle>
                </CardHeader>
                <CardContent className="space-y-2 text-sm">
                  <div className="flex items-center justify-between">
                    <span className="text-muted-foreground">Datasource</span>
                    <span className="font-medium">{datasource}</span>
                  </div>
                  <Separator />
                  <div className="flex items-center justify-between">
                    <span className="text-muted-foreground">Table</span>
                    <span className="font-medium">{tableName || parseTableName(selected?.pk)}</span>
                  </div>
                  <Separator />
                  <div className="flex items-center justify-between">
                    <span className="text-muted-foreground">Metric</span>
                    <span className="font-medium">{String(selected?.metric ?? "—")}</span>
                  </div>
                  <Separator />
                  <div className="flex items-center justify-between">
                    <span className="text-muted-foreground">Value</span>
                    <span className="font-medium tabular-nums">{selected?.value ?? "—"}</span>
                  </div>
                  <Separator />
                  <div className="flex items-center justify-between">
                    <span className="text-muted-foreground">Z-score</span>
                    <span className="font-medium tabular-nums">{typeof selected?.z_score === "number" ? selected.z_score.toFixed(2) : "—"}</span>
                  </div>
                  <Separator />
                  <div className="flex items-center justify-between">
                    <span className="text-muted-foreground">Status</span>
                    <span className="font-medium">{String(selected?.status ?? "—")}</span>
                  </div>
                </CardContent>
              </Card>

              <Card className="shadow-none">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm">Details</CardTitle>
                </CardHeader>
                <CardContent className="text-xs whitespace-pre-wrap text-muted-foreground">
                  {selected?.details_json ? selected.details_json : "—"}
                </CardContent>
              </Card>

              <div className="flex justify-end gap-2">
                <Button
                  variant="secondary"
                  onClick={() => selected && statusMut.mutate({ id: selected.id, status: "ack" })}
                  disabled={!selected}
                >
                  Acknowledge
                </Button>
                <Button onClick={() => selected && statusMut.mutate({ id: selected.id, status: "closed" })} disabled={!selected}>
                  Close
                </Button>
              </div>
            </div>
          </SheetContent>
        </Sheet>
      </div>
    </div>
  );
}
