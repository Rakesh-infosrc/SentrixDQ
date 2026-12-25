import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { AlertTriangle } from "lucide-react";
import type { SchemaMatchPayload } from "./types";
import { formatMatchScore } from "./schema-utils";

type Props = {
  schema: SchemaMatchPayload;
};

export function MatchScoreCard({ schema }: Props) {
  const pct = formatMatchScore(schema.match_score);

  return (
    <div className="space-y-3">
      <div className="rounded-lg border bg-card p-4 flex items-center justify-between gap-4">
        <div>
          <div className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
            Column match score
          </div>
          <div className="text-3xl font-bold tabular-nums mt-1">{pct}</div>
          <p className="text-xs text-muted-foreground mt-1">
            {schema.matched_columns.length} of {schema.file_column_count} file column
            {schema.file_column_count !== 1 ? "s" : ""} exist on the selected table
          </p>
        </div>
        <div
          className="h-14 w-14 rounded-full border-4 flex items-center justify-center text-xs font-bold shrink-0"
          style={{
            borderColor: schema.low_match_warning
              ? "hsl(var(--destructive) / 0.4)"
              : "hsl(142 76% 36% / 0.5)",
          }}
          aria-hidden
        >
          {pct}
        </div>
      </div>

      {schema.low_match_warning && (
        <Alert variant="default" className="border-amber-200 bg-amber-50 text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100">
          <AlertTriangle className="h-4 w-4" />
          <AlertTitle>Low column match</AlertTitle>
          <AlertDescription>
            The uploaded file does not appear to match the selected table schema. Verify table
            selection or upload the correct file. You can still review matched-column rules below.
          </AlertDescription>
        </Alert>
      )}
    </div>
  );
}
