import * as React from "react";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import { cn } from "@/lib/utils";
import type { AnomalyObservation, AnomalyStatus } from "@/lib/api-anomalies";
import { format } from "date-fns";

interface ObservationsTableProps {
  observations: AnomalyObservation[];
  onRowClick?: (obs: AnomalyObservation) => void;
}

const statusColors: Record<AnomalyStatus, string> = {
  OK: "bg-green-500/10 text-green-700 dark:text-green-400 border-green-500/20",
  WARN: "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20",
  ALERT: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20",
  SUPPRESSED: "bg-gray-500/10 text-gray-700 dark:text-gray-400 border-gray-500/20",
  ERROR: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20 border-dashed",
  SKIPPED: "bg-slate-500/10 text-slate-700 dark:text-slate-400 border-slate-500/20",
};

export function ObservationsTable({ observations, onRowClick }: ObservationsTableProps) {
  return (
    <ScrollArea className="h-[300px]">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="w-[140px]">Timestamp</TableHead>
            <TableHead className="text-right">Value</TableHead>
            <TableHead className="w-[100px]">Status</TableHead>
            <TableHead className="text-right w-[100px]">Deviation %</TableHead>
            <TableHead className="w-[140px]">Reason</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {observations.length === 0 ? (
            <TableRow>
              <TableCell colSpan={5} className="text-center text-sm text-muted-foreground">
                No observations
              </TableCell>
            </TableRow>
          ) : (
            observations.map((obs) => (
              <TableRow
                key={obs.observation_id || obs.execution_ts}
                className={cn(onRowClick && "cursor-pointer hover:bg-muted/50")}
                onClick={() => onRowClick && onRowClick(obs)}
              >
                <TableCell className="text-xs">
                  {format(new Date(obs.execution_ts), "MMM d, HH:mm")}
                </TableCell>
                <TableCell className="text-right font-medium tabular-nums">{obs.observed_value.toFixed(2)}</TableCell>
                <TableCell>
                  <Badge variant="outline" className={cn("text-xs", statusColors[obs.status])}>
                    {obs.status}
                  </Badge>
                </TableCell>
                <TableCell className="text-right tabular-nums text-xs">
                  {obs.deviation_pct !== null && obs.deviation_pct !== undefined
                    ? `${obs.deviation_pct > 0 ? "+" : ""}${obs.deviation_pct.toFixed(1)}%`
                    : "N/A"}
                </TableCell>
                <TableCell className={cn("text-xs truncate max-w-[140px]", obs.status === "ERROR" ? "text-red-500 font-medium" : "text-muted-foreground")} title={obs.reason_code}>
                  {obs.reason_code}
                </TableCell>
              </TableRow>
            ))
          )}
        </TableBody>
      </Table>
    </ScrollArea>
  );
}
