import * as React from "react";
import { Badge } from "@/components/ui/badge";
import {
  type ColumnMetadata,
  inferSqlParameterBindings,
  type DynamicSqlMeta,
} from "@/lib/dynamicRuleSqlMeta";

type Props = {
  sql: string | undefined;
  metaRaw: unknown;
  columnMetadata?: ColumnMetadata[];
};

const SOURCE_LABEL: Record<string, string> = {
  column: "Table column",
  expression: "Expression",
  schema: "Saved schema",
  default: "Default",
};

function metaValueToObject(value: unknown): DynamicSqlMeta {
  if (Array.isArray(value)) {
    const out: DynamicSqlMeta = {};
    for (const el of value) {
      if (el && typeof el === "object" && "key" in el && (el as { key: string }).key) {
        out[String((el as { key: string }).key)] = String((el as { value?: unknown }).value ?? "");
      }
    }
    return out;
  }
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>).map(([k, v]) => [
        k,
        v === null || v === undefined ? "" : String(v),
      ]),
    );
  }
  return {};
}

export function DynamicSqlParameterHints({ sql, metaRaw, columnMetadata }: Props) {
  const metaObj = React.useMemo(() => metaValueToObject(metaRaw), [metaRaw]);
  const bindings = React.useMemo(
    () => inferSqlParameterBindings(sql, metaObj, columnMetadata),
    [sql, metaObj, columnMetadata],
  );

  if (!bindings.length) return null;

  const unmatched = bindings.filter((b) => b.source === "default" && b.parameterType === "string" && !b.configuredValue);

  return (
    <div className="rounded-md border border-primary/20 bg-primary/5 p-3 space-y-2 text-xs">
      <p className="font-medium text-foreground">SQL parameters (types inferred automatically)</p>
      <p className="text-muted-foreground">
        Name placeholders like table columns (e.g. <code className="font-mono text-[10px]">{`{{order_date}}`}</code>) so
        types match the warehouse. Add only the value in Additional Settings (e.g.{" "}
        <code className="font-mono text-[10px]">current_date</code> for date columns).
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="text-muted-foreground border-b">
              <th className="py-1 pr-2 font-medium">Placeholder</th>
              <th className="py-1 pr-2 font-medium">Type</th>
              <th className="py-1 pr-2 font-medium">Source</th>
              <th className="py-1 font-medium">Value / hint</th>
            </tr>
          </thead>
          <tbody>
            {bindings.map((b) => (
              <tr key={b.placeholder} className="border-b border-border/50 last:border-0">
                <td className="py-1.5 pr-2 font-mono text-[11px]">{`{{${b.placeholder}}}`}</td>
                <td className="py-1.5 pr-2">
                  <Badge variant="secondary" className="text-[10px] font-mono uppercase">
                    {b.parameterType}
                  </Badge>
                  {b.warehouseType ? (
                    <span className="block text-[10px] text-muted-foreground mt-0.5">({b.warehouseType})</span>
                  ) : null}
                </td>
                <td className="py-1.5 pr-2 text-muted-foreground">
                  {SOURCE_LABEL[b.source] ?? b.source}
                  {b.matchedColumn && b.matchedColumn !== b.placeholder ? (
                    <span className="block text-[10px]">→ {b.matchedColumn}</span>
                  ) : null}
                </td>
                <td className="py-1.5">
                  {b.configuredValue ? (
                    <code className="font-mono text-[10px]">{b.configuredValue}</code>
                  ) : b.suggestedValue ? (
                    <span className="text-amber-700 dark:text-amber-400">
                      Suggested: <code className="font-mono text-[10px]">{b.suggestedValue}</code>
                    </span>
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {unmatched.length > 0 ? (
        <p className="text-amber-700 dark:text-amber-400">
          {unmatched.map((b) => `{{${b.placeholder}}}`).join(", ")} did not match a table column — rename the
          placeholder to the column name (e.g. <code className="font-mono text-[10px]">order_date</code>).
        </p>
      ) : null}
    </div>
  );
}
