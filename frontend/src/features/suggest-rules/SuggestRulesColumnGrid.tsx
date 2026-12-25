import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import type { ColumnMappingRow } from "./types";

type Props = {
  rows: ColumnMappingRow[];
};

const statusLabel: Record<ColumnMappingRow["status"], string> = {
  matched: "Matched",
  missing: "Missing from table",
  table_only: "Table only",
};

const statusVariant: Record<
  ColumnMappingRow["status"],
  "default" | "secondary" | "outline" | "destructive"
> = {
  matched: "default",
  missing: "destructive",
  table_only: "secondary",
};

export function SuggestRulesColumnGrid({ rows }: Props) {
  if (rows.length === 0) return null;

  return (
    <div className="rounded-lg border overflow-hidden">
      <div className="px-3 py-2 border-b bg-muted/30">
        <h4 className="text-sm font-semibold">Column mapping</h4>
        <p className="text-xs text-muted-foreground">File columns vs selected table metadata</p>
      </div>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="text-xs">File column</TableHead>
            <TableHead className="text-xs">Table column</TableHead>
            <TableHead className="text-xs w-[140px]">Status</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row, i) => (
            <TableRow key={`${row.fileColumn}-${row.tableColumn}-${i}`}>
              <TableCell className="text-xs font-mono">{row.fileColumn}</TableCell>
              <TableCell className="text-xs font-mono">{row.tableColumn ?? "—"}</TableCell>
              <TableCell>
                <Badge variant={statusVariant[row.status]} className="text-[10px]">
                  {statusLabel[row.status]}
                </Badge>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
