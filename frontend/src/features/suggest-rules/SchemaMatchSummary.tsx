import { CheckCircle2, AlertTriangle } from "lucide-react";
import type { SchemaMatchPayload } from "./types";

type Props = {
  schema: SchemaMatchPayload;
};

export function SchemaMatchSummary({ schema }: Props) {
  return (
    <div className="rounded-lg border bg-muted/20 p-4 space-y-4">
      <div>
        <h4 className="text-sm font-semibold">Schema validation</h4>
        <p className="text-xs text-muted-foreground mt-0.5">
          Table columns found: {schema.table_column_count} · File columns found: {schema.file_column_count} ·
          Matched: {schema.matched_columns.length} · Missing from table: {schema.missing_columns.length}
        </p>
      </div>

      {schema.matched_columns.length > 0 && (
        <div>
          <div className="text-xs font-semibold text-emerald-800 dark:text-emerald-300 mb-2 flex items-center gap-1.5">
            <CheckCircle2 className="h-3.5 w-3.5" />
            Matched
          </div>
          <ul className="flex flex-wrap gap-1.5">
            {schema.matched_columns.map((col) => (
              <li
                key={col}
                className="text-xs rounded-md border border-emerald-200 bg-emerald-50 text-emerald-900 px-2 py-1 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-100"
              >
                {col}
              </li>
            ))}
          </ul>
        </div>
      )}

      {schema.missing_columns.length > 0 && (
        <div>
          <div className="text-xs font-semibold text-amber-800 dark:text-amber-300 mb-2 flex items-center gap-1.5">
            <AlertTriangle className="h-3.5 w-3.5" />
            Missing from table (rules not generated)
          </div>
          <ul className="flex flex-wrap gap-1.5">
            {schema.missing_columns.map((col) => (
              <li
                key={col}
                className="text-xs rounded-md border border-amber-200 bg-amber-50 text-amber-900 px-2 py-1 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100"
              >
                {col}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
