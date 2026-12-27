import * as React from "react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { cn } from "@/lib/utils";
import { Database, ChevronDown } from "lucide-react";
import { listDatabases, listSchemas, listTables } from "@/lib/api-integrations-connections";

const WORKSPACE_CONNECTION_ID = "workspace-native";

type CatalogScopePickerProps = {
  className?: string;
  selectedTable: string | null;
  onSelectTable: (fqn: string | null) => void;
};

export function CatalogScopePicker({ className, selectedTable, onSelectTable }: CatalogScopePickerProps) {
  const [catalog, setCatalog] = React.useState<string>("");
  const [schema, setSchema] = React.useState<string>("");
  const [catalogs, setCatalogs] = React.useState<string[]>([]);
  const [schemas, setSchemas] = React.useState<string[]>([]);
  const [tables, setTables] = React.useState<string[]>([]);
  const [loading, setLoading] = React.useState(false);

  React.useEffect(() => {
    let cancelled = false;
    setLoading(true);
    void listDatabases("databricks", WORKSPACE_CONNECTION_ID)
      .then((res) => {
        if (cancelled) return;
        const names = res.databases || [];
        setCatalogs(names);
        if (names.length === 1) setCatalog(names[0]);
      })
      .catch(() => {
        if (!cancelled) setCatalogs([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  React.useEffect(() => {
    if (!catalog) {
      setSchemas([]);
      setSchema("");
      return;
    }
    let cancelled = false;
    void listSchemas("databricks", WORKSPACE_CONNECTION_ID, catalog)
      .then((res) => {
        if (cancelled) return;
        const names = res.schemas || [];
        setSchemas(names);
      })
      .catch(() => {
        if (!cancelled) setSchemas([]);
      });
    return () => {
      cancelled = true;
    };
  }, [catalog]);

  React.useEffect(() => {
    if (!catalog || !schema) {
      setTables([]);
      return;
    }
    let cancelled = false;
    void listTables("databricks", WORKSPACE_CONNECTION_ID, catalog, schema)
      .then((res) => {
        if (cancelled) return;
        const names = res.tables || [];
        setTables(names);
      })
      .catch(() => {
        if (!cancelled) setTables([]);
      });
    return () => {
      cancelled = true;
    };
  }, [catalog, schema]);

  const label = selectedTable
    ? selectedTable.split(".").slice(-2).join(".")
    : catalog && schema
      ? `${catalog}.${schema}`
      : "Browse Catalog";

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          className={cn(
            "h-8 gap-2 rounded-lg border-slate-200/60 hover:bg-slate-50 font-medium",
            selectedTable ? "bg-indigo-50 border-indigo-100 text-indigo-700" : "",
            className,
          )}
        >
          <Database className="h-3.5 w-3.5 shrink-0" style={{ color: "#16A34A" }} />
          <span className="text-[11px] font-bold max-w-[140px] truncate">{label}</span>
          <ChevronDown className="h-3 w-3 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-80 p-3 space-y-3" align="end">
        <div className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Unity Catalog</div>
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
