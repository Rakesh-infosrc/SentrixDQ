import * as React from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { ChevronDown, ChevronRight, Copy, Loader2, Plus, Trash2, CheckCircle2, XCircle, AlertCircle, MinusCircle, Info } from "lucide-react";
import { toast } from "@/hooks/use-toast";
import { cn } from "@/lib/utils";
import { useAuth } from "@/contexts/AuthContext";
import { useConnectionContext } from "@/contexts/ConnectionContext";
import { apiGet } from "@/lib/api";
import {
  type Connection,
  type Datasource,
  type ConnectionRemediation,
  type ConnectionStage,
  activateConnection,
  deactivateConnection,
  createConnection,
  deleteConnection,
  getScope,
  getVisibleTables,
  listDatabases,
  listSchemas,
  listTables,
  saveConnectionCredentials,
  saveScope,
  testConnection,
  updateConnection,
} from "@/lib/api-integrations-connections";
const DATASOURCE: Datasource = "databricks";

type CredentialFieldGuide = {
  title: string;
  steps: string[];
  example?: string;
};

type CredentialFieldConfig = {
  key: string;
  label: string;
  placeholder: string;
  type?: string;
  secret?: boolean;
  guide?: CredentialFieldGuide;
};

const CREDENTIAL_FIELDS: Record<
  string,
  { name: string; fields: CredentialFieldConfig[] }
> = {
  databricks: {
    name: "Databricks",
    fields: [
      {
        key: "host",
        label: "Workspace URL / Host",
        placeholder: "https://adb-xxxx.xx.azuredatabricks.net",
        guide: {
          title: "How to find Workspace URL / Host",
          steps: [
            "Open your Databricks Workspace in a browser.",
            "Copy the base URL from the address bar (remove everything after `.com` / `.net`).",
          ],
          example: "https://dbc-3ae3d30d-6c76.cloud.databricks.com",
        },
      },
      {
        key: "http_path",
        label: "HTTP Path",
        placeholder: "/sql/1.0/warehouses/...",
        guide: {
          title: "How to find SQL Warehouse HTTP Path",
          steps: [
            "In Databricks Sidebar → click SQL Warehouses.",
            "Select your target warehouse → open Connection details.",
            "Copy the HTTP Path value.",
          ],
          example: "/sql/1.0/warehouses/228906ca4562d7b7",
        },
      },
      {
        key: "token",
        label: "Token",
        placeholder: "dapi...",
        type: "password",
        secret: true,
        guide: {
          title: "How to generate a Personal Access Token",
          steps: [
            "In Databricks Account → click top-right Profile icon → Settings.",
            "Under User section → click Developer.",
            "Next to Access tokens click Manage → click Generate new token.",
          ],
          example: "dapi... (copy immediately after creation)",
        },
      },
    ],
  },
  aws_athena: {
    name: "AWS Athena / Glue",
    fields: [
      {
        key: "aws_region",
        label: "AWS Region",
        placeholder: "us-west-2",
        guide: {
          title: "AWS Region",
          steps: ["AWS Console → top-right Region selector → copy the region code hosting Athena/Glue."],
        },
      },
      {
        key: "s3_staging_dir",
        label: "S3 Staging Dir",
        placeholder: "s3://your-athena-staging/",
        guide: {
          title: "Athena Query Result Location",
          steps: ["AWS Athena → Settings → Manage → copy the S3 query result bucket path."],
        },
      },
      { key: "catalog_name", label: "Glue Catalog", placeholder: "AwsDataCatalog" },
      { key: "schema_name", label: "Default Database", placeholder: "dimension_sync" },
      {
        key: "aws_access_key_id",
        label: "AWS Access Key ID (optional if IAM role)",
        placeholder: "AKIA...",
        guide: {
          title: "AWS Access Key ID",
          steps: ["AWS Console → IAM → Users → Security credentials → Create access key."],
        },
      },
      {
        key: "aws_secret_access_key",
        label: "AWS Secret Access Key",
        placeholder: "...",
        type: "password",
        secret: true,
        guide: {
          title: "AWS Secret Access Key",
          steps: ["Download or copy the secret shown when creating your IAM Access Key."],
        },
      },
    ],
  },
  clickhouse: {
    name: "ClickHouse Cloud",
    fields: [
      {
        key: "host",
        label: "ClickHouse Host",
        placeholder: "xxxx.us-west-2.aws.clickhouse.cloud",
        guide: {
          title: "ClickHouse Host",
          steps: ["ClickHouse Cloud Console → Service → Connect → copy the HTTPS hostname."],
        },
      },
      { key: "port", label: "HTTPS Port", placeholder: "8443" },
      { key: "database", label: "Database", placeholder: "indicators" },
      { key: "username", label: "Username", placeholder: "default" },
      {
        key: "password",
        label: "Password",
        placeholder: "...",
        type: "password",
        secret: true,
        guide: {
          title: "ClickHouse Password",
          steps: ["ClickHouse Cloud Console → Service → Settings / Connect → reset or copy service password."],
        },
      },
    ],
  },
  postgresql: {
    name: "Aurora / RDS PostgreSQL",
    fields: [
      {
        key: "host",
        label: "Postgres Host",
        placeholder: "your-aurora.cluster-xxxx.us-west-2.rds.amazonaws.com",
        guide: {
          title: "Postgres Writer/Reader Endpoint",
          steps: ["AWS Console → RDS → Databases → select instance/cluster → Connectivity & security → Endpoint."],
        },
      },
      { key: "port", label: "Port", placeholder: "5432" },
      { key: "database", label: "Database", placeholder: "imports" },
      { key: "username", label: "Username", placeholder: "postgres" },
      {
        key: "password",
        label: "Password",
        placeholder: "...",
        type: "password",
        secret: true,
        guide: {
          title: "Postgres Password",
          steps: ["Use the database user password (stored encrypted; never returned by APIs)."],
        },
      },
      { key: "sslmode", label: "SSL Mode", placeholder: "require" },
    ],
  },
};

function statusBadge(status: string) {
  if (status === "connected") return <Badge variant="default">Connected</Badge>;
  if (status === "failed") return <Badge variant="destructive">Failed</Badge>;
  return <Badge variant="outline">Not Tested</Badge>;
}

function stageIcon(status: ConnectionStage["status"]) {
  if (status === "passed") return <CheckCircle2 className="h-3.5 w-3.5 text-green-600 shrink-0" />;
  if (status === "failed") return <XCircle className="h-3.5 w-3.5 text-destructive shrink-0" />;
  if (status === "warning") return <AlertCircle className="h-3.5 w-3.5 text-amber-500 shrink-0" />;
  if (status === "skipped") return <MinusCircle className="h-3.5 w-3.5 text-muted-foreground shrink-0" />;
  if (status === "running") return <Loader2 className="h-3.5 w-3.5 animate-spin text-primary shrink-0" />;
  return <div className="h-3.5 w-3.5 rounded-full border border-muted-foreground/40 shrink-0" />;
}

function VerificationStageList({ stages }: { stages: ConnectionStage[] }) {
  if (!stages.length) return null;
  return (
    <ul className="space-y-2 text-sm">
      {stages.map((stage) => (
        <li key={stage.id} className="flex items-start gap-2">
          {stageIcon(stage.status)}
          <div className="min-w-0">
            <div className="font-medium leading-tight">{stage.label}</div>
            {stage.detail ? (
              <div className="text-xs text-muted-foreground break-all">{stage.detail}</div>
            ) : null}
          </div>
        </li>
      ))}
    </ul>
  );
}

const DATABRICKS_VERIFY_STAGES: ConnectionStage[] = [
  { id: "credentials", label: "SQL warehouse connection", status: "running" },
  { id: "s3_format", label: "S3 path format", status: "pending" },
  { id: "external_location", label: "External location covers S3 path", status: "pending" },
  { id: "storage_probe", label: "Storage access probe", status: "pending" },
  { id: "provision", label: "DQ backend provisioning", status: "pending" },
  { id: "storage_confirm", label: "Confirm Delta tables on custom S3", status: "pending" },
];


const WORKSPACE_CONNECTION_ID = "workspace-native";

function ConnectionScopeTree({
  datasource,
  connection,
  active,
  onRefresh,
  onPreviewVisibleTables,
  footerActions,
}: {
  datasource: Datasource;
  connection: Connection;
  active: boolean;
  onRefresh: () => void;
  onPreviewVisibleTables?: () => void;
  footerActions?: React.ReactNode;
}) {
  const queryClient = useQueryClient();
  const { selectedTable, setSelectedTable, refreshConnections } = useConnectionContext();
  const [scopeEnabled, setScopeEnabled] = React.useState(connection.scope_enabled ?? true);
  const [allowedDatabases, setAllowedDatabases] = React.useState<string[]>(connection.allowed_databases ?? []);
  const [allowedSchemas, setAllowedSchemas] = React.useState<string[]>(connection.allowed_schemas ?? []);
  const [allowedTables, setAllowedTables] = React.useState<string[]>(connection.allowed_tables ?? []);
  const [scopeSearch, setScopeSearch] = React.useState("");
  const [databases, setDatabases] = React.useState<string[]>([]);
  const [schemasByDb, setSchemasByDb] = React.useState<Record<string, string[]>>({});
  const [tablesBySchema, setTablesBySchema] = React.useState<Record<string, string[]>>({});
  const [expandedDbs, setExpandedDbs] = React.useState<Set<string>>(new Set());
  const [expandedSchemas, setExpandedSchemas] = React.useState<Set<string>>(new Set());
  const [scopeLoading, setScopeLoading] = React.useState(false);
  const [scopeDatabasesLoading, setScopeDatabasesLoading] = React.useState(false);
  const [scopeError, setScopeError] = React.useState<string | null>(null);
  const [loadingSchemasFor, setLoadingSchemasFor] = React.useState<string | null>(null);
  const [loadingTablesFor, setLoadingTablesFor] = React.useState<string | null>(null);

  React.useEffect(() => {
    setScopeEnabled(connection.scope_enabled ?? true);
    setAllowedDatabases(connection.allowed_databases ?? []);
    setAllowedSchemas(connection.allowed_schemas ?? []);
    setAllowedTables(connection.allowed_tables ?? []);
  }, [connection.id, connection.scope_enabled, connection.allowed_databases, connection.allowed_schemas, connection.allowed_tables]);

  React.useEffect(() => {
    setDatabases([]);
    setSchemasByDb({});
    setTablesBySchema({});
    setExpandedDbs(new Set());
    setExpandedSchemas(new Set());
    setScopeError(null);
  }, [connection.id]);

  React.useEffect(() => {
    if (!active || !connection.id) return;
    let cancelled = false;
    setScopeDatabasesLoading(true);
    setScopeError(null);

    void Promise.allSettled([
      listDatabases(datasource, connection.id),
      getScope(datasource, connection.id),
    ]).then(([dbResult, scopeResult]) => {
      if (cancelled) return;
      const liveDbs = dbResult.status === "fulfilled" ? (dbResult.value.databases ?? []) : null;
      const liveDbSet = liveDbs ? new Set(liveDbs.map((d) => d.toLowerCase())) : null;

      if (scopeResult.status === "fulfilled" && scopeResult.value) {
        const rawDbs = scopeResult.value.allowed_databases ?? [];
        const rawSchemas = scopeResult.value.allowed_schemas ?? [];
        const rawTables = scopeResult.value.allowed_tables ?? [];
        setScopeEnabled(scopeResult.value.scope_enabled ?? true);
        setAllowedDatabases(
          liveDbSet ? rawDbs.filter((d) => liveDbSet.has(d.toLowerCase())) : rawDbs,
        );
        setAllowedSchemas(
          liveDbSet
            ? rawSchemas.filter((s) => liveDbSet.has(String(s).split(".")[0]?.toLowerCase() ?? ""))
            : rawSchemas,
        );
        setAllowedTables(
          liveDbSet
            ? rawTables.filter((t) => liveDbSet.has(String(t).split(".")[0]?.toLowerCase() ?? ""))
            : rawTables,
        );
      }
      if (liveDbs) {
        setDatabases(liveDbs);
        setSchemasByDb({});
        setTablesBySchema({});
      } else {
        setDatabases([]);
        setScopeError(String(dbResult.status === "rejected" ? dbResult.reason : "Failed to load catalogs"));
      }
    }).finally(() => {
      if (!cancelled) setScopeDatabasesLoading(false);
    });

    return () => {
      cancelled = true;
    };
  }, [active, connection.id, datasource]);

  const loadSchemasForDb = React.useCallback(async (db: string) => {
    setLoadingSchemasFor(db);
    setScopeError(null);
    try {
      const res = await listSchemas(datasource, connection.id, db);
      setSchemasByDb((prev) => ({ ...prev, [db]: res.schemas ?? [] }));
    } catch (e) {
      setSchemasByDb((prev) => ({ ...prev, [db]: [] }));
      setScopeError(String(e));
    } finally {
      setLoadingSchemasFor(null);
    }
  }, [datasource, connection.id]);

  const loadTablesForSchema = React.useCallback(async (db: string, schema: string) => {
    const key = `${db}.${schema}`;
    setLoadingTablesFor(key);
    try {
      const res = await listTables(datasource, connection.id, db, schema);
      setTablesBySchema((prev) => ({ ...prev, [key]: res.tables ?? [] }));
    } catch {
      setTablesBySchema((prev) => ({ ...prev, [key]: [] }));
    } finally {
      setLoadingTablesFor(null);
    }
  }, [datasource, connection.id]);

  const toggleDbExpanded = (db: string) => {
    setExpandedDbs((prev) => {
      const next = new Set(prev);
      if (next.has(db)) next.delete(db);
      else next.add(db);
      return next;
    });
    if (!schemasByDb[db]) void loadSchemasForDb(db);
  };

  const toggleSchemaExpanded = (db: string, schema: string) => {
    const key = `${db}.${schema}`;
    setExpandedSchemas((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
    if (!tablesBySchema[key]) void loadTablesForSchema(db, schema);
  };

  const handleSaveScope = async () => {
    setScopeLoading(true);
    try {
      const liveDbSet = databases.length ? new Set(databases.map((d) => d.toLowerCase())) : null;
      const cleanDatabases = liveDbSet
        ? allowedDatabases.filter((d) => liveDbSet.has(d.toLowerCase()))
        : allowedDatabases;
      const cleanSchemas = liveDbSet
        ? allowedSchemas.filter((s) => liveDbSet.has(String(s).split(".")[0]?.toLowerCase() ?? ""))
        : allowedSchemas;
      const cleanTables = liveDbSet
        ? allowedTables.filter((t) => liveDbSet.has(String(t).split(".")[0]?.toLowerCase() ?? ""))
        : allowedTables;

      setAllowedDatabases(cleanDatabases);
      setAllowedSchemas(cleanSchemas);
      setAllowedTables(cleanTables);

      await saveScope(datasource, connection.id, {
        scope_enabled: scopeEnabled,
        allowed_databases: cleanDatabases,
        allowed_schemas: cleanSchemas,
        allowed_tables: cleanTables,
        allowed_dashboards: [],
      });

      try {
        sessionStorage.removeItem("dq_visible_tables_cache_v1");
        sessionStorage.removeItem("dq_catalog_tables_cache_v1");
        sessionStorage.removeItem("dq_configured_tables_cache_v1");
        localStorage.removeItem("dq_connections_cache_v1");
        localStorage.removeItem("dq_connections_cache_ts_v1");
      } catch {
        /* ignore storage errors */
      }

      if (selectedTable && scopeEnabled) {
        const parts = selectedTable.split(".").map((p) => p.toLowerCase());
        const cat = parts[0] ?? "";
        const sch = parts.length >= 2 ? `${parts[0]}.${parts[1]}` : "";
        const tbl = selectedTable.toLowerCase();
        const hasAnyScope = cleanDatabases.length > 0 || cleanSchemas.length > 0 || cleanTables.length > 0;
        const inScope =
          !hasAnyScope ||
          cleanDatabases.some((d) => d.toLowerCase() === cat) ||
          cleanSchemas.some((s) => s.toLowerCase() === sch) ||
          cleanTables.some((t) => t.toLowerCase() === tbl);
        if (!inScope) {
          setSelectedTable(null);
        }
      }

      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["visible_tables"] }),
        queryClient.invalidateQueries({ queryKey: ["catalog_tables"] }),
        queryClient.invalidateQueries({ queryKey: ["catalog-summary"] }),
        queryClient.invalidateQueries({ queryKey: ["tables_list"] }),
        queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] }),
        refreshConnections(datasource),
      ]);
      onRefresh();
      toast({
        title: "Scope saved",
        description: "Asset Catalog and header scope now reflect your selected catalogs, schemas, and tables.",
      });
    } catch (e) {
      toast({ title: "Scope save failed", description: String(e), variant: "destructive" });
    } finally {
      setScopeLoading(false);
    }
  };

  const tableLeaf = (table: string) => {
    const parts = String(table || "").split(".").filter(Boolean);
    return parts.length >= 3 ? parts[parts.length - 1] : String(table || "");
  };
  const tableFqn = (db: string, schema: string, table: string) => `${db}.${schema}.${tableLeaf(table)}`;

  const isDbInScope = (db: string) => allowedDatabases.includes(db);
  const isSchemaInScope = (db: string, schema: string) =>
    isDbInScope(db) || allowedSchemas.includes(`${db}.${schema}`);
  const isTableInScope = (db: string, schema: string, table: string) =>
    isDbInScope(db) ||
    isSchemaInScope(db, schema) ||
    allowedTables.includes(tableFqn(db, schema, table));

  const toggleDb = (db: string) => {
    if (allowedDatabases.includes(db)) {
      setAllowedDatabases((prev) => prev.filter((x) => x !== db));
    } else {
      setAllowedDatabases((prev) => [...prev, db]);
      setAllowedSchemas((prev) => prev.filter((key) => !key.startsWith(`${db}.`)));
      setAllowedTables((prev) => prev.filter((fqn) => !fqn.startsWith(`${db}.`)));
    }
  };

  const toggleSchema = (db: string, schema: string) => {
    const key = `${db}.${schema}`;
    if (isSchemaInScope(db, schema)) {
      setAllowedDatabases((prev) => prev.filter((x) => x !== db));
      setAllowedSchemas((prev) => prev.filter((x) => x !== key));
      setAllowedTables((prev) => prev.filter((fqn) => !fqn.startsWith(`${key}.`)));
    } else {
      setAllowedDatabases((prev) => prev.filter((x) => x !== db));
      setAllowedSchemas((prev) => [...prev.filter((x) => x !== key), key]);
      setAllowedTables((prev) => prev.filter((fqn) => !fqn.startsWith(`${key}.`)));
    }
  };

  const toggleTable = (db: string, schema: string, table: string) => {
    const fqn = tableFqn(db, schema, table);
    if (isTableInScope(db, schema, table)) {
      setAllowedDatabases((prev) => prev.filter((x) => x !== db));
      setAllowedSchemas((prev) => prev.filter((x) => x !== `${db}.${schema}`));
      setAllowedTables((prev) => prev.filter((x) => x !== fqn));
    } else {
      setAllowedDatabases((prev) => prev.filter((x) => x !== db));
      setAllowedSchemas((prev) => prev.filter((x) => x !== `${db}.${schema}`));
      setAllowedTables((prev) => [...prev.filter((x) => x !== fqn), fqn]);
    }
  };

  const filteredDbs = scopeSearch.trim()
    ? databases.filter((d) => d.toLowerCase().includes(scopeSearch.toLowerCase()))
    : databases;

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <Switch checked={scopeEnabled} onCheckedChange={setScopeEnabled} />
        <Label>Enable scoped visibility</Label>
      </div>
      <p className="text-xs text-muted-foreground">
        Select catalogs/databases (all tables), schemas (all tables in schema), or individual tables. Only selected items appear in Asset Catalog and rules.
      </p>
      <Input
        placeholder="Search catalog, schema, or table"
        value={scopeSearch}
        onChange={(e) => setScopeSearch(e.target.value)}
        className="max-w-xs"
      />
      <ScrollArea className="border rounded-md p-2 h-[320px]">
        {scopeError && (
          <div className="bg-destructive/10 border border-destructive/20 rounded p-2 mb-2">
            <p className="text-[10px] text-destructive flex items-center gap-1">
              <span className="font-bold">Discovery Error:</span> {scopeError}
            </p>
          </div>
        )}
        {scopeDatabasesLoading ? (
          <p className="text-xs text-muted-foreground py-2">Loading catalogs...</p>
        ) : filteredDbs.length === 0 ? (
          <p className="text-xs text-muted-foreground py-2">
            {scopeError ? "Failed to list catalogs. Check permissions." : "No catalogs found."}
          </p>
        ) : (
          <ul className="space-y-0.5 list-none">
            {filteredDbs.map((db) => {
              const dbExpanded = expandedDbs.has(db);
              const schemas = schemasByDb[db] ?? [];
              const schemasLoading = loadingSchemasFor === db;
              return (
                <li key={db}>
                  <div className="flex items-center gap-2 py-1.5">
                    <button type="button" className="p-0.5 shrink-0" onClick={() => toggleDbExpanded(db)} aria-label={dbExpanded ? "Collapse" : "Expand"}>
                      <ChevronRight className={cn("h-4 w-4", dbExpanded && "rotate-90")} />
                    </button>
                    <input type="checkbox" checked={isDbInScope(db)} onChange={() => toggleDb(db)} className="shrink-0" />
                    <span className="text-sm font-medium">{db}</span>
                    {schemasLoading && <span className="text-xs text-muted-foreground">Loading...</span>}
                  </div>
                  {dbExpanded && (
                    <ul className="list-none pl-6 space-y-0.5 border-l border-muted ml-2">
                      {schemasLoading ? (
                        <li className="py-1 text-xs text-muted-foreground">Loading schemas...</li>
                      ) : schemas.length === 0 ? (
                        <li className="py-1 text-xs text-muted-foreground">No schemas found</li>
                      ) : (
                        schemas.map((sch) => {
                          const key = `${db}.${sch}`;
                          const schemaExpanded = expandedSchemas.has(key);
                          const tables = tablesBySchema[key] ?? [];
                          const tablesLoading = loadingTablesFor === key;
                          return (
                            <li key={key}>
                              <div className="flex items-center gap-2 py-1">
                                <button type="button" className="p-0.5 shrink-0" onClick={() => toggleSchemaExpanded(db, sch)} aria-label={schemaExpanded ? "Collapse" : "Expand"}>
                                  <ChevronRight className={cn("h-4 w-4", schemaExpanded && "rotate-90")} />
                                </button>
                                <input type="checkbox" checked={isSchemaInScope(db, sch)} onChange={() => toggleSchema(db, sch)} className="shrink-0" />
                                <span className="text-sm">{sch}</span>
                                {tablesLoading && <span className="text-xs text-muted-foreground">Loading tables...</span>}
                              </div>
                              {schemaExpanded && (
                                <ul className="list-none pl-6 border-l border-muted ml-2 py-1 space-y-0.5">
                                  {tablesLoading ? (
                                    <li className="text-xs text-muted-foreground">Loading tables...</li>
                                  ) : tables.length === 0 ? (
                                    <li className="text-xs text-muted-foreground">No tables</li>
                                  ) : (
                                    tables.map((t) => (
                                      <li key={t} className="text-xs flex items-center gap-2 py-0.5">
                                        <span className="w-4 shrink-0" aria-hidden />
                                        <input
                                          type="checkbox"
                                          checked={isTableInScope(db, sch, t)}
                                          onChange={() => toggleTable(db, sch, t)}
                                          className="shrink-0"
                                        />
                                        <span className={isTableInScope(db, sch, t) ? "text-foreground" : "text-muted-foreground"}>{t}</span>
                                      </li>
                                    ))
                                  )}
                                </ul>
                              )}
                            </li>
                          );
                        })
                      )}
                    </ul>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </ScrollArea>
      <p className="text-xs text-muted-foreground">
        Allowed: {allowedDatabases.length} database(s) · {allowedSchemas.length} schema(s) · {allowedTables.length} table(s)
      </p>
      <div className="flex gap-2 flex-wrap">
        <Button size="sm" onClick={handleSaveScope} disabled={scopeLoading}>
          {scopeLoading ? "Saving..." : "Save Scope"}
        </Button>
        {(allowedDatabases.length > 0 || allowedSchemas.length > 0 || allowedTables.length > 0) && (
          <Button
            size="sm"
            variant="outline"
            disabled={scopeLoading}
            onClick={() => {
              setAllowedDatabases([]);
              setAllowedSchemas([]);
              setAllowedTables([]);
            }}
          >
            Clear All
          </Button>
        )}
        {onPreviewVisibleTables ? (
          <Button size="sm" variant="outline" onClick={onPreviewVisibleTables}>
            Preview visible tables
          </Button>
        ) : null}
      </div>
      {footerActions}
    </div>
  );
}

function WorkspaceNativeIntegrations() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { connections, refreshConnections, setActiveConnectionId } = useConnectionContext();
  const [context, setContext] = React.useState<Record<string, unknown> | null>(null);
  const [hasTriggered, setHasTriggered] = React.useState(false);
  const [isConnecting, setIsConnecting] = React.useState(false);
  const [connectError, setConnectError] = React.useState<string | null>(null);

  const handleConnectWorkspace = async () => {
    setHasTriggered(true);
    setIsConnecting(true);
    setConnectError(null);
    try {
      const ctxData = await apiGet<Record<string, unknown>>("/workspace/context", 20_000);
      setContext(ctxData);
      setActiveConnectionId("databricks", WORKSPACE_CONNECTION_ID);
      if (ctxData?.connection) {
        const wsConn = ctxData.connection as Connection;
        queryClient.setQueryData<{ datasource: string; connections: Connection[] }>(
          ["integrations-connections", "databricks"],
          (old) => {
            const prev = old?.connections ?? [];
            const exists = prev.some((c) => c.id === wsConn.id);
            return {
              datasource: "databricks",
              connections: exists
                ? prev.map((c) => (c.id === wsConn.id ? wsConn : c))
                : [...prev, wsConn],
            };
          },
        );
      }
      void refreshConnections("databricks");
    } catch (err) {
      setContext(null);
      setConnectError(err instanceof Error ? err.message : "Failed to connect workspace identity.");
    } finally {
      setIsConnecting(false);
    }
  };

  const conn =
    (context?.connection as Connection | undefined) ??
    connections.find((c) => c.id === WORKSPACE_CONNECTION_ID);
  const catalogs = (context?.unity_catalogs as string[]) ?? [];
  const isConnected = hasTriggered && conn?.test_status === "connected" && !connectError;

  return (
    <div className="container max-w-4xl py-8 space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Databricks Workspace</h1>
        <p className="text-muted-foreground mt-1">
          Connect using your Databricks workspace identity, then choose which catalogs, schemas, and tables to monitor.
        </p>
      </div>
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-4 space-y-0">
          <CardTitle className="flex items-center gap-2">
            {isConnecting ? (
              <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
            ) : isConnected ? (
              <CheckCircle2 className="h-5 w-5 text-green-600" />
            ) : connectError ? (
              <XCircle className="h-5 w-5 text-destructive" />
            ) : (
              <AlertCircle className="h-5 w-5 text-muted-foreground" />
            )}
            Workspace connection
          </CardTitle>
          <Button onClick={handleConnectWorkspace} disabled={isConnecting}>
            {isConnecting ? (
              <>
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                Connecting...
              </>
            ) : hasTriggered ? (
              "Refresh Workspace Connection"
            ) : (
              "Connect Workspace Identity"
            )}
          </Button>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {!hasTriggered ? (
            <p className="text-muted-foreground">
              Click <strong>Connect Workspace Identity</strong> to verify your workspace connection and select which catalogs, schemas, and tables to include.
            </p>
          ) : null}
          {isConnecting ? <Skeleton className="h-20 w-full" /> : null}
          {connectError ? (
            <Alert variant="destructive">
              <AlertTitle>Workspace connection failed</AlertTitle>
              <AlertDescription>{connectError}</AlertDescription>
            </Alert>
          ) : null}
          {hasTriggered && !isConnecting && conn ? (
            <>
              <div><span className="font-medium">Connection:</span> {conn.connection_name}</div>
              <div><span className="font-medium">Status:</span> {statusBadge(conn.test_status || "connected")}</div>
              {conn.catalog_name ? (
                <div><span className="font-medium">Control catalog:</span> {conn.catalog_name}</div>
              ) : null}
            </>
          ) : null}
          {hasTriggered && typeof context?.workspace_host === "string" ? (
            <div><span className="font-medium">Workspace:</span> {context.workspace_host}</div>
          ) : null}
          {user ? (
            <div><span className="font-medium">Signed in as:</span> {user.username} ({user.role})</div>
          ) : null}
          {hasTriggered && catalogs.length ? (
            <div>
              <span className="font-medium">Unity Catalogs detected:</span>
              <div className="flex flex-wrap gap-1 mt-2">
                {catalogs.slice(0, 12).map((c) => (
                  <Badge key={c} variant="secondary">{c}</Badge>
                ))}
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>

      {isConnected && conn ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Select Catalog, Schema &amp; Tables</CardTitle>
          </CardHeader>
          <CardContent>
            <ConnectionScopeTree
              datasource="databricks"
              connection={conn}
              active={isConnected}
              onRefresh={() => {
                void refreshConnections("databricks");
              }}
              footerActions={
                <div className="flex gap-2 pt-2">
                  <Button size="sm" variant="outline" onClick={() => navigate("/tables")}>
                    Open Asset Catalog
                  </Button>
                </div>
              }
            />
          </CardContent>
        </Card>
      ) : null}

      <Alert>
        <AlertTitle>{isConnected ? "Select Scope to Continue" : "Workspace Identity Standby"}</AlertTitle>
        <AlertDescription>
          {isConnected
            ? "Choose the specific catalogs, schemas, or tables above and click Save Scope so Asset Catalog only shows the data assets you selected."
            : "Click Connect Workspace Identity above to verify your workspace connection, or switch to Manual Connection to enter warehouse credentials directly."}
        </AlertDescription>
      </Alert>
    </div>
  );
}

function IntegrationsLegacy() {
  const [datasource, setDatasource] = React.useState<Datasource>(DATASOURCE);
  const [connectionId, setConnectionId] = React.useState<string | null>(null);
  const [pendingConnection, setPendingConnection] = React.useState<Connection | null>(null);
  const [step, setStep] = React.useState(1);
  const [deleteTarget, setDeleteTarget] = React.useState<{ id: string; name: string } | null>(null);
  const [deleteConfirmStep, setDeleteConfirmStep] = React.useState<1 | 2>(1);
  const [previewOpen, setPreviewOpen] = React.useState(false);
  const [previewTables, setPreviewTables] = React.useState<Array<{ table_name?: string; catalog?: string; database?: string; schema?: string; name?: string }>>([]);
  const { setActiveConnectionId, refreshConnections, connections: allConnections, isLoading: listLoading, isRefreshing: listRefreshing, isError: listError } = useConnectionContext();

  const queryClient = useQueryClient();
  const connections = React.useMemo(() => {
    const filtered = allConnections.filter((c) => (c.datasource || "").toLowerCase() === datasource);
    if (
      pendingConnection &&
      (pendingConnection.datasource || "").toLowerCase() === datasource &&
      !filtered.some((c) => c.id === pendingConnection.id)
    ) {
      return [...filtered, pendingConnection];
    }
    return filtered;
  }, [allConnections, datasource, pendingConnection]);

  const selected = connectionId
    ? connections.find((c) => c.id === connectionId) ??
      (pendingConnection?.id === connectionId ? pendingConnection : null)
    : null;

  React.useEffect(() => {
    if (pendingConnection && allConnections.some((c) => c.id === pendingConnection.id)) {
      setPendingConnection(null);
    }
  }, [allConnections, pendingConnection]);

  React.useEffect(() => {
    if (
      connectionId &&
      !listLoading &&
      !listRefreshing &&
      !connections.find((c) => c.id === connectionId)
    ) {
      setConnectionId(null);
    }
  }, [connections, connectionId, listLoading, listRefreshing]);

  const upsertCachedConnection = React.useCallback(
    (conn: Connection) => {
      setPendingConnection(conn);
      queryClient.setQueryData<{ datasource: string; connections: Connection[] }>(
        ["integrations-connections", datasource],
        (old) => {
          const prev = old?.connections ?? [];
          if (prev.some((c) => c.id === conn.id)) return old ?? { datasource, connections: prev };
          return { datasource, connections: [...prev, conn] };
        },
      );
    },
    [datasource, queryClient],
  );

  const handleNewConnection = async () => {
    try {
      const conn = await createConnection(datasource, {
        connection_name: `New ${CREDENTIAL_FIELDS[datasource].name}`,
        environment: "DEV",
      });
      upsertCachedConnection(conn);
      setConnectionId(conn.id);
      setStep(1);
      void refreshConnections(datasource);
      toast({ title: "Connection created", description: "Configure details and test." });
    } catch (e) {
      toast({ title: "Failed to create connection", description: String(e), variant: "destructive" });
    }
  };

  const handleDuplicate = async (conn: Connection) => {
    try {
      const created = await createConnection(datasource, {
        connection_name: `${conn.connection_name} (copy)`,
        environment: conn.environment,
        region: conn.region ?? undefined,
        description: conn.description ?? undefined,
      });
      upsertCachedConnection(created);
      setConnectionId(created.id);
      setStep(1);
      void refreshConnections(datasource);
      toast({ title: "Duplicated", description: "Configure credentials for the new connection." });
    } catch (e) {
      toast({ title: "Duplicate failed", description: String(e), variant: "destructive" });
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await deleteConnection(datasource, id);
      if (pendingConnection?.id === id) setPendingConnection(null);
      queryClient.setQueryData<{ datasource: string; connections: Connection[] }>(
        ["integrations-connections", datasource],
        (old) => {
          if (!old?.connections) return old;
          return { ...old, connections: old.connections.filter((c) => c.id !== id) };
        },
      );
      void refreshConnections(datasource);
      if (connectionId === id) setConnectionId(connections.find((c) => c.id !== id)?.id ?? null);
      setDeleteTarget(null);
      setDeleteConfirmStep(1);
      toast({ title: "Connection deleted" });
    } catch (e) {
      toast({ title: "Delete failed", description: String(e), variant: "destructive" });
    }
  };

  const handlePreviewVisibleTables = async () => {
    if (!selected) return;
    try {
      const res = await getVisibleTables(datasource, selected.id);
      setPreviewTables(res.tables ?? []);
      setPreviewOpen(true);
    } catch (e) {
      toast({ title: "Failed to load tables", description: String(e), variant: "destructive" });
    }
  };

  return (
    <main className="flex h-[calc(100vh-4.5rem)] min-h-0 w-full gap-4 overflow-hidden">
      {/* LEFT: Connections */}
      <div className="flex w-80 shrink-0 flex-col bento-card overflow-hidden">
        <div className="shrink-0 border-b border-slate-100 p-4 space-y-2.5 bg-gradient-to-br from-sky-50/60 via-white to-white">
          <h1 className="text-base font-bold tracking-tight text-slate-900">Connections</h1>
          <Select value={datasource} onValueChange={(v) => { setDatasource(v as Datasource); setConnectionId(null); setStep(1); }}>
            <SelectTrigger className="h-8 text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="databricks">Databricks SQL Warehouse</SelectItem>
              <SelectItem value="aws_athena">AWS Athena / Glue Catalog</SelectItem>
              <SelectItem value="clickhouse">ClickHouse Cloud</SelectItem>
              <SelectItem value="postgresql">Aurora / RDS PostgreSQL</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div className="flex flex-col flex-1 min-h-0">
          <div className="flex gap-1 p-2">
            <Button size="sm" onClick={handleNewConnection} className="flex-1">
              <Plus className="h-4 w-4 mr-1" /> New
            </Button>
          </div>
          <ScrollArea className="flex-1 min-h-0">
            {listError && connections.length === 0 ? (
              <div className="p-3 space-y-2">
                <Alert variant="destructive">
                  <AlertTitle>Could not load connections</AlertTitle>
                  <AlertDescription className="text-xs">
                    The API did not respond in time. Ensure the backend is running (
                    <code className="text-[10px]">uvicorn app.main:app --port 8002</code>
                    ) and wait for &quot;Application startup complete&quot;, then retry.
                  </AlertDescription>
                </Alert>
                <Button size="sm" variant="outline" className="w-full" onClick={() => void refreshConnections()}>
                  Retry
                </Button>
              </div>
            ) : listLoading && connections.length === 0 ? (
              <div className="p-3 text-sm text-muted-foreground">Loading…</div>
            ) : (
              <div className="divide-y">
                {listRefreshing && (
                  <div className="px-3 py-2 text-xs text-muted-foreground flex items-center gap-2">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    Refreshing connections…
                  </div>
                )}
                {connections.map((c) => (
                  <div
                    key={c.id}
                    className={cn(
                      "flex flex-col gap-1 p-3 cursor-pointer hover:bg-muted/50",
                      selected?.id === c.id && "bg-muted/70",
                    )}
                    onClick={() => {
                      setConnectionId(c.id);
                      setStep(1);
                    }}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-medium truncate">{c.connection_name}</span>
                    </div>
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      {statusBadge(c.test_status)}
                      <div className="flex gap-1">
                        <Button
                          size="icon"
                          variant="ghost"
                          className="h-7 w-7"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleDuplicate(c);
                          }}
                        >
                          <Copy className="h-3 w-3" />
                        </Button>
                        <Button
                          size="icon"
                          variant="ghost"
                          className="h-7 w-7"
                          onClick={(e) => {
                            e.stopPropagation();
                            setDeleteConfirmStep(1);
                            setDeleteTarget({ id: c.id, name: c.connection_name });
                          }}
                        >
                          <Trash2 className="h-3 w-3" />
                        </Button>
                      </div>
                    </div>
                    {c.last_tested_at && (
                      <p className="text-xs text-muted-foreground">
                        Last tested: {new Date(c.last_tested_at).toLocaleString()}
                      </p>
                    )}
                  </div>
                ))}
                {connections.length === 0 && (
                  <div className="p-4 text-sm text-muted-foreground">No connections. Click &quot;New&quot; to add one.</div>
                )}
              </div>
            )}
          </ScrollArea>
        </div>
      </div>

      {/* RIGHT: Connection Setup Stepper */}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden bg-background">
        {selected ? (
          <ConnectionSetupStepper
            datasource={datasource}
            connection={selected}
            step={step}
            setStep={setStep}
            onRefresh={() => {
              void refreshConnections(datasource);
            }}
            onPreviewVisibleTables={handlePreviewVisibleTables}
            onActivate={(connId) => setActiveConnectionId(datasource, connId)}
          />
        ) : (
          <div className="flex flex-1 items-center justify-center text-muted-foreground">
            Select or create a connection
          </div>
        )}
      </div>

      <AlertDialog
        open={!!deleteTarget}
        onOpenChange={(open) => {
          if (!open) {
            setDeleteTarget(null);
            setDeleteConfirmStep(1);
          }
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {deleteConfirmStep === 1 ? "Delete connection?" : "Are you sure you want to delete?"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {deleteConfirmStep === 1
                ? `This will remove "${deleteTarget?.name}". Credentials stored in Secrets Manager are not removed.`
                : `Please confirm again: permanently delete "${deleteTarget?.name}"? Existing rules and schedules for this connection may stop working. This action cannot be undone.`}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            {deleteConfirmStep === 1 ? (
              <Button
                variant="destructive"
                onClick={() => setDeleteConfirmStep(2)}
              >
                Delete
              </Button>
            ) : (
              <AlertDialogAction
                onClick={() => deleteTarget && handleDelete(deleteTarget.id)}
                className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              >
                Yes, Delete Permanently
              </AlertDialogAction>
            )}
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <Sheet open={previewOpen} onOpenChange={setPreviewOpen}>
        <SheetContent className="w-full sm:max-w-md overflow-hidden flex flex-col">
          <SheetHeader>
            <SheetTitle>Visible tables</SheetTitle>
          </SheetHeader>
          <ScrollArea className="flex-1 mt-4">
            <ul className="space-y-1 text-sm">
              {previewTables.map((t, i) => (
                <li key={i}>{t.table_name ?? [t.catalog ?? t.database, t.schema, t.name].filter(Boolean).join(".")}</li>
              ))}
            </ul>
            {previewTables.length === 0 && <p className="text-muted-foreground">No tables or scope not configured.</p>}
          </ScrollArea>
        </SheetContent>
      </Sheet>
    </main>
  );
}

function ConnectionSetupStepper({
  datasource,
  connection,
  step,
  setStep,
  onRefresh,
  onPreviewVisibleTables,
  onActivate,
}: {
  datasource: Datasource;
  connection: Connection;
  step: number;
  setStep: (n: number) => void;
  onRefresh: () => void;
  onPreviewVisibleTables: () => void;
  onActivate: (connId: string | null) => void;
}) {
  const [details, setDetails] = React.useState({
    connection_name: connection.connection_name,
    region: connection.region ?? "",
    description: connection.description ?? "",
    owner_team: connection.owner_team ?? "",
    s3_root: connection.s3_root ?? "",
  });
  const [credForm, setCredForm] = React.useState<Record<string, string>>({});

  React.useEffect(() => {
    setDetails({
      connection_name: connection.connection_name,
      region: connection.region ?? "",
      description: connection.description ?? "",
      owner_team: connection.owner_team ?? "",
      s3_root: connection.s3_root ?? "",
    });
  }, [connection.id, connection.connection_name, connection.environment, connection.region, connection.description, connection.owner_team, connection.s3_root]);
  const [testLoading, setTestLoading] = React.useState(false);
  const [testResult, setTestResult] = React.useState<{
    status: string;
    message: string;
    latency_ms?: number;
    catalog_name?: string;
    s3_root?: string;
    provisioning_status?: "ready" | "failed" | "skipped";
    provisioning_message?: string;
    stages?: ConnectionStage[];
    remediation?: ConnectionRemediation;
  } | null>(null);
  const [liveStages, setLiveStages] = React.useState<ConnectionStage[]>([]);
  React.useEffect(() => {
    setStep(1);
  }, [connection.id]);
  const queryClient = useQueryClient();

  const steps = [
    { n: 1, label: "Connection Details" },
    { n: 2, label: datasource === "databricks" ? "Verify & Provision" : "Test Connection" },
    { n: 3, label: "Scope (DBs/Schemas/Tables)" },
    { n: 4, label: "Save & Activate" },
  ];


  const canProceedToScope = connection.test_status === "connected";

  const handleSaveDraft = async () => {
    try {
      const updated = await updateConnection(datasource, connection.id, {
        connection_name: details.connection_name,
        region: details.region || undefined,
        description: details.description || undefined,
        owner_team: details.owner_team || undefined,
        s3_root: datasource === "databricks" ? details.s3_root.trim() : undefined,
      });
      if (updated) {
        queryClient.setQueryData<{ datasource: string; connections: Connection[] }>(
          ["integrations-connections", datasource],
          (old) => {
            if (!old?.connections) return old;
            return {
              ...old,
              connections: old.connections.map((c) => (c.id === updated.id ? { ...c, ...updated } : c)),
            };
          },
        );
      }
      const payload: Record<string, string> = {};
      CREDENTIAL_FIELDS[datasource].fields.forEach((f) => {
        const v = (credForm[f.key] ?? "").trim();
        if (v && v !== "••••••••") payload[f.key] = v;
      });
      if (Object.keys(payload).length > 0) {
        await saveConnectionCredentials(datasource, connection.id, { payload });
      }
      onRefresh();
      toast({ title: "Draft saved" });
    } catch (e) {
      toast({ title: "Save failed", description: String(e), variant: "destructive" });
    }
  };

  const handleTest = async () => {
    setTestLoading(true);
    setTestResult(null);
    const isDatabricks = datasource === "databricks";
    if (isDatabricks) {
      const initial = DATABRICKS_VERIFY_STAGES.map((s) => ({
        ...s,
        status: s.id === "credentials" ? ("running" as const) : s.status,
      }));
      if (!details.s3_root.trim()) {
        initial[1] = { ...initial[1], status: "skipped", detail: "Using Databricks default storage" };
        initial[2] = { ...initial[2], status: "skipped" };
        initial[3] = { ...initial[3], status: "skipped" };
      }
      setLiveStages(initial);
      toast({
        title: "Verifying & provisioning backend",
        description:
          "Checking SQL warehouse, custom S3 storage (if configured), and creating the DQ Unity Catalog. This may take up to two minutes.",
      });
    }
    try {
      const payload: Record<string, string> = {};
      CREDENTIAL_FIELDS[datasource].fields.forEach((f) => {
        const v = (credForm[f.key] ?? "").trim();
        if (v && v !== "••••••••") payload[f.key] = v;
      });
      const result = await testConnection(datasource, connection.id, { payload: Object.keys(payload).length ? payload : {} });
      setLiveStages(result.stages ?? []);
      setTestResult({
        status: result.status,
        message: result.message,
        latency_ms: result.latency_ms ?? undefined,
        catalog_name: result.catalog_name,
        s3_root: result.s3_root,
        provisioning_status: result.provisioning_status,
        provisioning_message: result.provisioning_message,
        stages: result.stages,
        remediation: result.remediation,
      });
      if (result.status === "success") {
        const successDetail =
          result.provisioning_message ||
          (isDatabricks
            ? "Backend verified and provisioned in Databricks."
            : result.message);
        toast({
          title: result.provisioning_status === "failed" ? "Connected with setup warning" : "Backend ready",
          description: successDetail,
          variant: result.provisioning_status === "failed" ? "destructive" : "default",
        });
        onRefresh();
        if (result.status === "success" && result.provisioning_status === "ready") {
          onActivate(connection.id);
        }
      } else {
        toast({
          title: isDatabricks ? "Verification failed" : "Connection failed",
          description: result.remediation?.title || result.message,
          variant: "destructive",
        });
      }
    } catch (e) {
      setTestResult({ status: "failed", message: String(e) });
      toast({ title: "Test failed", description: String(e), variant: "destructive" });
    } finally {
      setTestLoading(false);
    }
  };

  return (
    <div className="flex h-full flex-col overflow-hidden bento-card">
      <div className="shrink-0 flex flex-wrap items-center gap-2 border-b border-slate-100 bg-slate-50/50 px-5 py-3">
        {steps.map((s) => (
          <Button
            key={s.n}
            variant={step === s.n ? "default" : "ghost"}
            size="sm"
            onClick={() => setStep(s.n)}
            disabled={s.n === 3 && !canProceedToScope}
            className="h-8 px-3.5 text-xs"
          >
            {s.n}. {s.label}
          </Button>
        ))}
      </div>
      <ScrollArea className="flex-1 min-h-0 px-4 py-3">
        {/* Step 1: Connection Details */}
        <Collapsible open={step === 1} onOpenChange={(o) => o && setStep(1)}>
          <Card className="mb-3">
            <CollapsibleTrigger asChild>
              <CardHeader className="cursor-pointer flex flex-row items-center justify-between space-y-0 pb-2">
                <CardTitle className="text-sm">1. Connection Details</CardTitle>
                <ChevronRight className={cn("h-4 w-4", step === 1 && "rotate-90")} />
              </CardHeader>
            </CollapsibleTrigger>
            <CollapsibleContent>
              <CardContent className="space-y-3 pt-0">
                <div className="grid gap-2 sm:grid-cols-2">
                  <div><Label>Connection Name</Label><Input value={details.connection_name} onChange={(e) => setDetails((d) => ({ ...d, connection_name: e.target.value }))} placeholder="e.g. DBX-SOURCE" /></div>
                  <div><Label>Region (optional)</Label><Input value={details.region} onChange={(e) => setDetails((d) => ({ ...d, region: e.target.value }))} placeholder="us-east-1" /></div>
                  <div><Label>Description / Owner team (optional)</Label><Input value={details.description || details.owner_team} onChange={(e) => setDetails((d) => ({ ...d, description: e.target.value }))} placeholder="Team or description" /></div>
                  {datasource === "databricks" && (
                    <div className="sm:col-span-2">
                      <Label>Custom S3 root (optional)</Label>
                      <Input
                        value={details.s3_root}
                        onChange={(e) => setDetails((d) => ({ ...d, s3_root: e.target.value }))}
                        placeholder="s3://your-bucket/sentrixdq/"
                      />
                      <p className="text-xs text-muted-foreground mt-1">
                        Unity Catalog managed location for DQ tables. Leave empty to use this workspace&apos;s
                        default Databricks-managed storage (no custom S3 setup required).
                      </p>
                    </div>
                  )}
                </div>
                <Accordion type="single" collapsible>
                  <AccordionItem value="creds" className="border rounded-md">
                    <AccordionTrigger className="px-3 py-2 text-sm">Credentials</AccordionTrigger>
                    <AccordionContent className="px-3 pb-3 grid gap-2.5">
                      {CREDENTIAL_FIELDS[datasource].fields.map((f) => (
                        <div key={f.key} className="grid gap-1">
                          <div className="flex items-center justify-between gap-2">
                            <Label className="text-xs">{f.label}</Label>
                            {f.guide ? (
                              <Popover>
                                <PopoverTrigger asChild>
                                  <button
                                    type="button"
                                    aria-label={`Guide for ${f.label}`}
                                    title={`How to get ${f.label}`}
                                    className="inline-flex h-5 w-5 items-center justify-center rounded-full border border-slate-300 text-slate-500 hover:border-sky-500 hover:bg-sky-50 hover:text-sky-600 transition-colors focus:outline-none focus:ring-2 focus:ring-sky-400"
                                  >
                                    <Info className="h-3 w-3" />
                                  </button>
                                </PopoverTrigger>
                                <PopoverContent align="end" className="w-80 p-3.5 text-xs space-y-2 shadow-lg">
                                  <div className="font-semibold text-slate-900 flex items-center gap-1.5">
                                    <Info className="h-3.5 w-3.5 text-sky-600 shrink-0" />
                                    {f.guide.title}
                                  </div>
                                  <ol className="list-decimal pl-4 space-y-1 text-slate-600">
                                    {f.guide.steps.map((s, idx) => (
                                      <li key={idx}>{s}</li>
                                    ))}
                                  </ol>
                                  {f.guide.example ? (
                                    <div className="rounded bg-slate-100 px-2 py-1 font-mono text-[11px] text-slate-700 break-all">
                                      Example: {f.guide.example}
                                    </div>
                                  ) : null}
                                </PopoverContent>
                              </Popover>
                            ) : null}
                          </div>
                          <Input
                            type={f.type ?? "text"}
                            placeholder={f.placeholder}
                            value={credForm[f.key] ?? ""}
                            onChange={(e) => setCredForm((p) => ({ ...p, [f.key]: e.target.value }))}
                          />
                        </div>
                      ))}
                    </AccordionContent>
                  </AccordionItem>
                </Accordion>
                <div className="flex gap-2">
                  <Button variant="outline" size="sm" onClick={handleSaveDraft}>Save Draft</Button>
                  <Button size="sm" onClick={() => setStep(2)}>
                    {datasource === "databricks" ? "Next: Verify & Provision" : "Next: Test Connection"}
                  </Button>
                </div>
              </CardContent>
            </CollapsibleContent>
          </Card>
        </Collapsible>

        {/* Step 2: Verify / Test */}
        <Collapsible open={step === 2} onOpenChange={(o) => o && setStep(2)}>
          <Card className="mb-3">
            <CollapsibleTrigger asChild>
              <CardHeader className="cursor-pointer flex flex-row items-center justify-between space-y-0 pb-2">
                <CardTitle className="text-sm">
                  {datasource === "databricks" ? "2. Verify & Provision Backend" : "2. Test Connection"}
                </CardTitle>
                <ChevronRight className={cn("h-4 w-4", step === 2 && "rotate-90")} />
              </CardHeader>
            </CollapsibleTrigger>
            <CollapsibleContent>
              <CardContent className="pt-0 space-y-3">
                {datasource === "databricks" && details.s3_root.trim() && (
                  <p className="text-xs text-muted-foreground">
                    Custom storage: <span className="font-mono">{details.s3_root.trim()}</span>
                  </p>
                )}
                <Button onClick={handleTest} disabled={testLoading}>
                  {testLoading ? (
                    <>
                      <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                      {datasource === "databricks" ? "Verifying…" : "Testing…"}
                    </>
                  ) : (
                    datasource === "databricks" ? "Verify & provision backend" : "Test Connection"
                  )}
                </Button>
                {(testLoading || liveStages.length > 0) && datasource === "databricks" && (
                  <div className="rounded-md border p-3">
                    <p className="text-xs font-medium mb-2">Verification stages</p>
                    <VerificationStageList stages={testLoading ? liveStages : (testResult?.stages ?? liveStages)} />
                  </div>
                )}
                {testLoading && datasource === "databricks" && (
                  <Alert>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    <div>
                      <AlertTitle>Verifying & provisioning backend</AlertTitle>
                      <AlertDescription className="space-y-1">
                        <p>Please wait while we:</p>
                        <ul className="list-disc pl-5 text-sm">
                          <li>Verify SQL warehouse credentials</li>
                          {details.s3_root.trim() ? (
                            <>
                              <li>Validate S3 path and external location</li>
                              <li>Probe storage access with a temporary catalog</li>
                            </>
                          ) : null}
                          <li>Create the DQ Unity Catalog, schemas, and tables</li>
                        </ul>
                        <p className="text-muted-foreground pt-1">This usually takes 30–120 seconds. Do not close this panel.</p>
                      </AlertDescription>
                    </div>
                  </Alert>
                )}
                {testLoading && datasource !== "databricks" && (
                  <Alert>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    <div>
                      <AlertTitle>Testing connection</AlertTitle>
                      <AlertDescription>Verifying credentials and network access…</AlertDescription>
                    </div>
                  </Alert>
                )}
                {testResult && (
                  <div className={cn("rounded-md border p-3 text-sm space-y-2", testResult.status === "success" && testResult.provisioning_status !== "failed" ? "border-green-200 bg-green-50 dark:border-green-800 dark:bg-green-950/30" : testResult.status === "success" ? "border-amber-200 bg-amber-50 dark:border-amber-800 dark:bg-amber-950/30" : "border-destructive/50 bg-destructive/10")}>
                    {testResult.status === "success" ? (
                      <>
                        <p>
                          {datasource === "databricks" ? "Backend verified" : "Connected"}
                          {testResult.latency_ms != null ? ` (${testResult.latency_ms} ms)` : ""}. Step 3 (Scope) is now enabled.
                        </p>
                        {testResult.s3_root && (
                          <p className="text-xs text-muted-foreground">
                            Storage: <span className="font-mono">{testResult.s3_root}</span>
                          </p>
                        )}
                        {testResult.catalog_name && (
                          <p className="text-xs text-muted-foreground">
                            DQ catalog: <span className="font-mono">{testResult.catalog_name}</span>
                          </p>
                        )}
                        {testResult.provisioning_message && (
                          <p className={cn("text-xs", testResult.provisioning_status === "failed" ? "text-destructive" : "text-muted-foreground")}>
                            {testResult.provisioning_message}
                          </p>
                        )}
                      </>
                    ) : (
                      <p>Failed: {testResult.message}</p>
                    )}
                  </div>
                )}
                {testResult?.remediation && (
                  <Alert variant="destructive">
                    <AlertCircle className="h-4 w-4" />
                    <div>
                      <AlertTitle>{testResult.remediation.title}</AlertTitle>
                      <AlertDescription>
                        <ol className="list-decimal pl-5 space-y-1 mt-2 text-sm">
                          {testResult.remediation.steps.map((stepText, i) => (
                            <li key={i}>{stepText}</li>
                          ))}
                        </ol>
                      </AlertDescription>
                    </div>
                  </Alert>
                )}
                <Collapsible>
                  <CollapsibleTrigger className="text-xs text-muted-foreground flex items-center gap-1"><ChevronDown className="h-3 w-3" /> Diagnostics</CollapsibleTrigger>
                  <CollapsibleContent className="pt-1 text-xs text-muted-foreground">Connection type: {datasource}. Test query: SELECT 1.</CollapsibleContent>
                </Collapsible>
                <Button size="sm" variant="outline" onClick={() => setStep(1)}>Back</Button>
                <Button size="sm" onClick={() => setStep(3)} disabled={!canProceedToScope}>Next: Scope</Button>
              </CardContent>
            </CollapsibleContent>
          </Card>
        </Collapsible>

        {/* Step 3: Scope */}
        <Collapsible open={step === 3} onOpenChange={(o) => o && setStep(3)}>
          <Card className="mb-3">
            <CollapsibleTrigger asChild>
              <CardHeader className="cursor-pointer flex flex-row items-center justify-between space-y-0 pb-2">
                <CardTitle className="text-sm">3. Scope (Databases, Schemas & Tables)</CardTitle>
                <ChevronRight className={cn("h-4 w-4", step === 3 && "rotate-90")} />
              </CardHeader>
            </CollapsibleTrigger>
            <CollapsibleContent>
              <CardContent className="pt-0">
                <ConnectionScopeTree
                  datasource={datasource}
                  connection={connection}
                  active={step === 3 && canProceedToScope}
                  onRefresh={onRefresh}
                  onPreviewVisibleTables={onPreviewVisibleTables}
                  footerActions={
                    <div className="flex gap-2">
                      <Button size="sm" variant="outline" onClick={() => setStep(2)}>Back</Button>
                      <Button size="sm" onClick={() => setStep(4)}>Next: Save & Activate</Button>
                    </div>
                  }
                />
              </CardContent>
            </CollapsibleContent>
          </Card>
        </Collapsible>

        {/* Step 4: Save & Activate */}
        <Collapsible open={step === 4} onOpenChange={(o) => o && setStep(4)}>

          <Card className="mb-3">
            <CollapsibleTrigger asChild>
              <CardHeader className="cursor-pointer flex flex-row items-center justify-between space-y-0 pb-2">
                <CardTitle className="text-sm">4. Save & Activate</CardTitle>
                <ChevronRight className={cn("h-4 w-4", step === 4 && "rotate-90")} />
              </CardHeader>
            </CollapsibleTrigger>

            <CollapsibleContent>
              <CardContent className="pt-0 space-y-3">
                <div className="rounded-md border p-3 text-sm space-y-1">
                  <p><strong>{connection.connection_name}</strong></p>
                  <p>Last tested: {connection.test_status} {connection.last_tested_at ? new Date(connection.last_tested_at).toLocaleString() : ""}</p>
                  <p>Allowed DBs: {connection.allowed_databases?.length ?? 0} · Schemas: {connection.allowed_schemas?.length ?? 0} · Tables: {connection.allowed_tables?.length ?? 0}</p>
                </div>
                <div className="flex gap-2">
                  <Button size="sm" onClick={async () => { await activateConnection(datasource, connection.id); onActivate(connection.id); onRefresh(); toast({ title: "Connection activated" }); }} disabled={connection.is_active}>Activate</Button>
                  <Button size="sm" variant="outline" onClick={async () => { await deactivateConnection(datasource, connection.id); onActivate(null); onRefresh(); toast({ title: "Connection deactivated" }); }} disabled={!connection.is_active}>Deactivate</Button>
                  <Button size="sm" variant="outline" onClick={() => setStep(3)}>Back</Button>
                </div>
              </CardContent>
            </CollapsibleContent>
          </Card>
        </Collapsible>
      </ScrollArea>
    </div>
  );
}

export default function Integrations() {
  const { isWorkspaceNative } = useAuth();
  const [connectionMode, setConnectionMode] = React.useState<
    "workspace" | "manual"
  >("workspace");

  if (!isWorkspaceNative) {
    return <IntegrationsLegacy />;
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold">Databricks Connection</h2>
        <p className="text-sm text-muted-foreground mt-1">
          Choose how SentrixDQ connects to your Databricks workspace.
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        <Button
          variant={connectionMode === "workspace" ? "default" : "outline"}
          onClick={() => setConnectionMode("workspace")}
        >
          Workspace Identity
        </Button>

        <Button
          variant={connectionMode === "manual" ? "default" : "outline"}
          onClick={() => setConnectionMode("manual")}
        >
          Manual Connection
        </Button>
      </div>

      {connectionMode === "workspace" ? (
        <WorkspaceNativeIntegrations />
      ) : (
        <IntegrationsLegacy />
      )}
    </div>
  );
}
