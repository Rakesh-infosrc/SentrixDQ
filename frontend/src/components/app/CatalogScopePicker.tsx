import * as React from "react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { cn } from "@/lib/utils";
import { Database, ChevronDown } from "lucide-react";
import { listDatabases, listSchemas, listTables } from "@/lib/api-integrations-connections";
import { useConnectionContext } from "@/contexts/ConnectionContext";

const WORKSPACE_CONNECTION_ID = "workspace-native";

type CatalogScopePickerProps = {
  className?: string;
  selectedTable: string | null;
  onSelectTable: (fqn: string | null) => void;
};

export function CatalogScopePicker({ className, selectedTable, onSelectTable }: CatalogScopePickerProps) {
  const { connections, activeConnectionId } = useConnectionContext();
  const [catalog, setCatalog] = React.useState<string>("");
  const [schema, setSchema] = React.useState<string>("");
  const [allCatalogs, setAllCatalogs] = React.useState<string[]>([]);
  const [allSchemas, setAllSchemas] = React.useState<string[]>([]);
  const [allTables, setAllTables] = React.useState<string[]>([]);
  const [loading, setLoading] = React.useState(false);

  const activeDbConn = React.useMemo(() => {
    const dbConns = connections.filter((c) => c.datasource === "databricks");
    const activeId = activeConnectionId.databricks?.[0];
    return (
      (activeId ? dbConns.find((c) => c.id === activeId) : undefined) ||
      dbConns.find((c) => c.id === WORKSPACE_CONNECTION_ID) ||
      dbConns[0]
    );
  }, [connections, activeConnectionId]);

  const targetConnId = activeDbConn?.id || WORKSPACE_CONNECTION_ID;
  const scopeEnabled = activeDbConn?.scope_enabled ?? true;
  const allowedDbs = React.useMemo(() => activeDbConn?.allowed_databases ?? [], [activeDbConn?.allowed_databases]);
  const allowedSchemas = React.useMemo(() => activeDbConn?.allowed_schemas ?? [], [activeDbConn?.allowed_schemas]);
  const allowedTables = React.useMemo(() => activeDbConn?.allowed_tables ?? [], [activeDbConn?.allowed_tables]);
  const hasExplicitScope = scopeEnabled && (allowedDbs.length > 0 || allowedSchemas.length > 0 || allowedTables.length > 0);

  const catalogs = React.useMemo(() => {
    if (!hasExplicitScope) return allCatalogs;
    const allowedCatalogSet = new Set<string>([
      ...allowedDbs.map((d) => d.toLowerCase()),
      ...allowedSchemas.map((s) => s.split(".")[0]?.toLowerCase() || "").filter(Boolean),
      ...allowedTables.map((t) => t.split(".")[0]?.toLowerCase() || "").filter(Boolean),
    ]);
    return allCatalogs.filter((c) => allowedCatalogSet.has(c.toLowerCase()));
  }, [allCatalogs, hasExplicitScope, allowedDbs, allowedSchemas, allowedTables]);

  const schemas = React.useMemo(() => {
    if (!catalog || !hasExplicitScope) return allSchemas;
    if (allowedDbs.some((d) => d.toLowerCase() === catalog.toLowerCase())) return allSchemas;
    const prefix = `${catalog.toLowerCase()}.`;
    const allowedSchemaSet = new Set<string>([
      ...allowedSchemas
        .filter((s) => s.toLowerCase().startsWith(prefix))
        .map((s) => s.split(".")[1]?.toLowerCase() || "")
        .filter(Boolean),
      ...allowedTables
        .filter((t) => t.toLowerCase().startsWith(prefix))
        .map((t) => t.split(".")[1]?.toLowerCase() || "")
        .filter(Boolean),
    ]);
    return allSchemas.filter((s) => allowedSchemaSet.has(s.toLowerCase()));
  }, [allSchemas, catalog, hasExplicitScope, allowedDbs, allowedSchemas, allowedTables]);

  const tables = React.useMemo(() => {
    if (!catalog || !schema || !hasExplicitScope) return allTables;
    const schKey = `${catalog.toLowerCase()}.${schema.toLowerCase()}`;
    if (
      allowedDbs.some((d) => d.toLowerCase() === catalog.toLowerCase()) ||
      allowedSchemas.some((s) => s.toLowerCase() === schKey)
    ) {
      return allTables;
    }
    const prefix = `${schKey}.`;
    const allowedLeafSet = new Set(
      allowedTables
        .filter((t) => t.toLowerCase().startsWith(prefix))
        .map((t) => t.split(".").slice(2).join(".").toLowerCase()),
    );
    return allTables.filter((t) => allowedLeafSet.has(t.toLowerCase()));
  }, [allTables, catalog, schema, hasExplicitScope, allowedDbs, allowedSchemas, allowedTables]);

  // Drop selectedTable automatically if it falls outside the currently configured scope
  React.useEffect(() => {
    if (!selectedTable || !hasExplicitScope) return;
    const parts = selectedTable.split(".").map((p) => p.toLowerCase());
    const cat = parts[0] ?? "";
    const sch = parts.length >= 2 ? `${parts[0]}.${parts[1]}` : "";
    const full = selectedTable.toLowerCase();
    const valid =
      allowedDbs.some((d) => d.toLowerCase() === cat) ||
      allowedSchemas.some((s) => s.toLowerCase() === sch) ||
      allowedTables.some((t) => t.toLowerCase() === full);
    if (!valid) {
      onSelectTable(null);
      setCatalog("");
      setSchema("");
    }
  }, [selectedTable, hasExplicitScope, allowedDbs, allowedSchemas, allowedTables, onSelectTable]);

  React.useEffect(() => {
    let cancelled = false;
    setLoading(true);
    void listDatabases("databricks", targetConnId)
      .then((res) => {
        if (cancelled) return;
        setAllCatalogs(res.databases || []);
      })
      .catch(() => {
        if (!cancelled) setAllCatalogs([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [targetConnId, allowedDbs.join(","), allowedSchemas.join(","), allowedTables.join(",")]);

  // Keep picker catalog synced to available scoped catalogs
  React.useEffect(() => {
    if (catalogs.length === 1 && catalog !== catalogs[0]) {
      setCatalog(catalogs[0]);
      setSchema("");
    } else if (catalog && catalogs.length > 0 && !catalogs.includes(catalog)) {
      setCatalog("");
      setSchema("");
    }
  }, [catalogs, catalog]);

  React.useEffect(() => {
    if (!catalog) {
      setAllSchemas([]);
      setSchema("");
      return;
    }
    let cancelled = false;
    void listSchemas("databricks", targetConnId, catalog)
      .then((res) => {
        if (cancelled) return;
        setAllSchemas(res.schemas || []);
      })
      .catch(() => {
        if (!cancelled) setAllSchemas([]);
      });
    return () => {
      cancelled = true;
    };
  }, [catalog, targetConnId]);

  React.useEffect(() => {
    if (schemas.length === 1 && schema !== schemas[0]) {
      setSchema(schemas[0]);
    } else if (schema && schemas.length > 0 && !schemas.includes(schema)) {
      setSchema("");
    }
  }, [schemas, schema]);

  React.useEffect(() => {
    if (!catalog || !schema) {
      setAllTables([]);
      return;
    }
    let cancelled = false;
    void listTables("databricks", targetConnId, catalog, schema)
      .then((res) => {
        if (cancelled) return;
        setAllTables(res.tables || []);
      })
      .catch(() => {
        if (!cancelled) setAllTables([]);
      });
    return () => {
      cancelled = true;
    };
  }, [catalog, schema, targetConnId]);

  const label = selectedTable
    ? selectedTable.split(".").slice(-2).join(".")
    : catalog && schema
      ? `${catalog}.${schema}`
      : catalog || "Browse Catalog";

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          className={cn(
            "h-8 gap-2 rounded-lg border-slate-200/60 hover:bg-slate-50 font-medium",
            selectedTable || catalog ? "bg-indigo-50 border-indigo-100 text-indigo-700" : "",
            className,
          )}
        >
          <Database className="h-3.5 w-3.5 shrink-0" style={{ color: "#16A34A" }} />
          <span className="text-[11px] font-bold max-w-[160px] truncate">{label}</span>
          <ChevronDown className="h-3 w-3 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-80 p-3 space-y-3" align="end">
        <div className="flex items-center justify-between">
          <div className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Unity Catalog</div>
          {selectedTable && (
            <button
              type="button"
              onClick={() => onSelectTable(null)}
              className="text-[11px] text-muted-foreground hover:text-foreground underline"
            >
              Clear
            </button>
          )}
        </div>
        <Select value={catalog} onValueChange={(v) => { setCatalog(v); setSchema(""); onSelectTable(null); }} disabled={loading}>
          <SelectTrigger className="h-8 text-xs">
            <SelectValue placeholder="Catalog" />
          </SelectTrigger>
          <SelectContent>
            {catalogs.map((c) => (
              <SelectItem key={c} value={c}>{c}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={schema} onValueChange={(v) => { setSchema(v); onSelectTable(null); }} disabled={!catalog}>
          <SelectTrigger className="h-8 text-xs">
            <SelectValue placeholder="Schema" />
          </SelectTrigger>
          <SelectContent>
            {schemas.map((s) => (
              <SelectItem key={s} value={s}>{s}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={selectedTable || ""}
          onValueChange={(fqn) => onSelectTable(fqn || null)}
          disabled={!schema}
        >
          <SelectTrigger className="h-8 text-xs">
            <SelectValue placeholder="Table" />
          </SelectTrigger>
          <SelectContent>
            {tables.map((t) => {
              const fqn = `${catalog}.${schema}.${t}`;
              return (
                <SelectItem key={fqn} value={fqn}>{t}</SelectItem>
              );
            })}
          </SelectContent>
        </Select>
      </PopoverContent>
    </Popover>
  );
}
