import * as React from "react";
import { useFormContext } from "react-hook-form";
import { Button } from "@/components/ui/button";
import { apiPostJson } from "@/lib/api";
import {
  type ColumnMetadata,
  enrichMetaWithSqlPlaceholders,
  extractMetaFromParams,
  metaToPreviewPayload,
} from "@/lib/dynamicRuleSqlMeta";
import { Loader2, Eye } from "lucide-react";
import { cn } from "@/lib/utils";

type PreviewResponse = {
  valid: boolean;
  resolved_sql?: string | null;
  resolved_parameters?: Record<string, unknown>;
  warnings?: string[];
  errors?: Array<{ code: string; message: string }>;
  metadata?: Record<string, unknown>;
};

type Props = {
  dialect: string;
  columnMetadata?: ColumnMetadata[];
};

export function DynamicSqlPreviewPanel({ dialect, columnMetadata }: Props) {
  const form = useFormContext();
  const sql = form.watch("params.sql") as string | undefined;
  const metaRaw = form.watch("params.meta") as Record<string, string> | undefined;

  const [loading, setLoading] = React.useState(false);
  const [preview, setPreview] = React.useState<PreviewResponse | null>(null);

  const hasTemplate = typeof sql === "string" && sql.includes("{{");

  async function runPreview() {
    const template = (sql || "").trim();
    if (!template) return;
    setLoading(true);
    setPreview(null);
    try {
      const paramsCopy: Record<string, unknown> = { meta: metaRaw ?? {} };
      let meta = extractMetaFromParams(paramsCopy);
      meta = enrichMetaWithSqlPlaceholders(meta, template, columnMetadata);
      const payloadMeta = metaToPreviewPayload(meta, template, columnMetadata);
      const body = {
        sql_template: template,
        parameters: {},
        dialect: dialect || "generic",
        timezone: payloadMeta.timezone || "UTC",
        ...payloadMeta,
      };
      const res = await apiPostJson<PreviewResponse>("/dq/rules/sql/preview", body);
      setPreview(res);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e);
      setPreview({ valid: false, errors: [{ code: "PREVIEW_FAILED", message: msg }] });
    } finally {
      setLoading(false);
    }
  }

  if (!hasTemplate) return null;

  return (
    <div className="rounded-lg border border-dashed border-primary/30 bg-primary/5 p-3 space-y-2 lg:col-span-2">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-medium text-foreground">Parameterized SQL preview</p>
        <Button type="button" variant="secondary" size="sm" onClick={runPreview} disabled={loading}>
          {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1" /> : <Eye className="h-3.5 w-3.5 mr-1" />}
          Preview resolved SQL
        </Button>
      </div>
      {preview ? (
        <div className="space-y-2 text-xs">
          {preview.valid ? (
            <p className="text-emerald-700 dark:text-emerald-400 font-medium">Validation passed</p>
          ) : (
            <p className="text-destructive font-medium">Validation failed</p>
          )}
          {preview.errors?.length ? (
            <ul className="list-disc pl-4 text-destructive space-y-0.5">
              {preview.errors.map((err, i) => (
                <li key={i}>
                  <span className="font-mono text-[10px]">{err.code}</span>: {err.message}
                </li>
              ))}
            </ul>
          ) : null}
          {preview.warnings?.length ? (
            <ul className="list-disc pl-4 text-amber-700 dark:text-amber-400 space-y-0.5">
              {preview.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          ) : null}
          {preview.resolved_sql ? (
            <pre
              className={cn(
                "max-h-40 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap break-all",
              )}
            >
              {preview.resolved_sql}
            </pre>
          ) : null}
          {preview.resolved_parameters && Object.keys(preview.resolved_parameters).length > 0 ? (
            <p className="text-muted-foreground">
              Resolved parameters:{" "}
              <code className="text-[10px]">{JSON.stringify(preview.resolved_parameters)}</code>
            </p>
          ) : null}
        </div>
      ) : (
        <p className="text-[11px] text-muted-foreground">
          Uses SQL template + Additional Settings (meta). Expressions like{" "}
          <code className="text-[10px]">current_date-1</code> resolve at run time.
        </p>
      )}
    </div>
  );
}
