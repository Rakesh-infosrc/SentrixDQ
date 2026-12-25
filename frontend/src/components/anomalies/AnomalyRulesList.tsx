import * as React from "react";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { Plus, Search, AlertCircle, CheckCircle, AlertTriangle, XCircle, Clock } from "lucide-react";
import { cn } from "@/lib/utils";
import type { AnomalyRule, AnomalyStatus, DatasourceType } from "@/lib/api-anomalies";

interface AnomalyRulesListProps {
  rules: AnomalyRule[];
  isLoading: boolean;
  selectedRuleId: string | null;
  onSelectRule: (ruleId: string) => void;
  onCreateRule: () => void;
  searchQuery: string;
  onSearchChange: (query: string) => void;
  statusFilter: AnomalyStatus | "ALL";
  onStatusFilterChange: (status: AnomalyStatus | "ALL") => void;
  datasourceFilter: DatasourceType | "ALL";
  onDatasourceFilterChange: (ds: DatasourceType | "ALL") => void;
  latestObservations: Map<string, { status: AnomalyStatus; value: number; ts: string | null }>;
}

const statusColors: Record<AnomalyStatus, string> = {
  OK: "bg-green-500/10 text-green-700 dark:text-green-400 border-green-500/20",
  WARN: "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20",
  ALERT: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20",
  SUPPRESSED: "bg-gray-500/10 text-gray-700 dark:text-gray-400 border-gray-500/20",
  ERROR: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/20 border-dashed",
  SKIPPED: "bg-gray-500/10 text-gray-700 dark:text-gray-400 border-gray-500/20",
};

const statusIcons: Record<AnomalyStatus, React.ReactNode> = {
  OK: <CheckCircle className="h-3 w-3" />,
  WARN: <AlertTriangle className="h-3 w-3" />,
  ALERT: <AlertCircle className="h-3 w-3" />,
  SUPPRESSED: <Clock className="h-3 w-3" />,
  ERROR: <XCircle className="h-3 w-3" />,
  SKIPPED: <Clock className="h-3 w-3" />,
};

export function AnomalyRulesList({
  rules,
  isLoading,
  selectedRuleId,
  onSelectRule,
  onCreateRule,
  searchQuery,
  onSearchChange,
  statusFilter,
  onStatusFilterChange,
  datasourceFilter,
  onDatasourceFilterChange,
  latestObservations,
}: AnomalyRulesListProps) {
  const filteredRules = React.useMemo(() => {
    return rules.filter((rule) => {
      const matchesSearch =
        rule.metric_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
        rule.anomaly_rule_id.toLowerCase().includes(searchQuery.toLowerCase());
      const matchesStatus = statusFilter === "ALL" || latestObservations.get(rule.anomaly_rule_id)?.status === statusFilter;
      const matchesDatasource = datasourceFilter === "ALL" || rule.datasource === datasourceFilter;
      return matchesSearch && matchesStatus && matchesDatasource;
    });
  }, [rules, searchQuery, statusFilter, datasourceFilter, latestObservations]);

  return (
    <div className="flex h-full flex-col border-r bg-card">
      <div className="border-b p-3 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold">Anomaly Rules</h2>
          <Button size="sm" onClick={onCreateRule}>
            <Plus className="h-4 w-4 mr-1" />
            New Rule
          </Button>
        </div>

        <div className="relative">
          <Search className="absolute left-2 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            placeholder="Search rules..."
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            className="pl-8 h-9"
          />
        </div>

        <div className="flex flex-wrap gap-1.5">
          <Button
            variant={statusFilter === "ALL" ? "default" : "outline"}
            size="sm"
            className="h-7 text-xs"
            onClick={() => onStatusFilterChange("ALL")}
          >
            All
          </Button>
          {(["OK", "WARN", "ALERT", "SUPPRESSED", "ERROR"] as const).map((status) => (
            <Button
              key={status}
              variant={statusFilter === status ? "default" : "outline"}
              size="sm"
              className="h-7 text-xs"
              onClick={() => onStatusFilterChange(status)}
            >
              {status}
            </Button>
          ))}
        </div>

        <div className="flex flex-wrap gap-1.5">
          <Button
            variant={datasourceFilter === "ALL" ? "default" : "outline"}
            size="sm"
            className="h-7 text-xs"
            onClick={() => onDatasourceFilterChange("ALL")}
          >
            All Sources
          </Button>
          {(["databricks", "snowflake", "bigquery"] as const).map((ds) => (
            <Button
              key={ds}
              variant={datasourceFilter === ds ? "default" : "outline"}
              size="sm"
              className="h-7 text-xs capitalize"
              onClick={() => onDatasourceFilterChange(ds)}
            >
              {ds}
            </Button>
          ))}
        </div>
      </div>

      <ScrollArea className="flex-1">
        <div className="divide-y">
          {isLoading ? (
            Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="p-3 space-y-2">
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-3 w-1/2" />
              </div>
            ))
          ) : filteredRules.length === 0 ? (
            <div className="p-8 text-center space-y-3">
              <div className="flex justify-center">
                <Search className="h-8 w-8 text-muted-foreground/40" />
              </div>
              <div className="space-y-1">
                <p className="text-sm font-medium text-foreground">No rules match your filters</p>
                <p className="text-xs text-muted-foreground">
                  Try adjusting your search or filters to find what you're looking for.
                </p>
              </div>
              {rules.length > 0 && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    onSearchChange("");
                    onStatusFilterChange("ALL");
                    onDatasourceFilterChange("ALL");
                  }}
                  className="mt-2 h-8 text-xs"
                >
                  Clear all filters
                </Button>
              )}
            </div>
          ) : (
            filteredRules.map((rule) => {
              const latest = latestObservations.get(rule.anomaly_rule_id);
              const isSelected = selectedRuleId === rule.anomaly_rule_id;
              return (
                <button
                  key={rule.anomaly_rule_id}
                  type="button"
                  onClick={() => onSelectRule(rule.anomaly_rule_id)}
                  className={cn(
                    "w-full p-3 text-left hover:bg-muted/50 transition-colors",
                    isSelected && "bg-muted border-l-2 border-l-primary"
                  )}
                >
                  <div className="flex items-start justify-between gap-2 mb-1">
                    <div className="flex-1 min-w-0">
                      <div className="font-medium text-sm truncate">{rule.metric_name}</div>
                      <div className="text-xs text-muted-foreground truncate">{rule.table_name}</div>
                    </div>
                    {latest && latest.status ? (
                      <Badge variant="outline" className={cn("text-xs shrink-0", statusColors[latest.status])}>
                        <span className="mr-1">{statusIcons[latest.status]}</span>
                        {latest.status}
                      </Badge>
                    ) : (
                      <Badge variant="outline" className="text-xs shrink-0 text-muted-foreground bg-muted/30">
                        <Clock className="h-3 w-3 mr-1" />
                        N/A
                      </Badge>
                    )}
                  </div>
                  <div className="flex items-center gap-2 text-xs text-muted-foreground mt-1">
                    <Badge variant="outline" className="text-xs capitalize">
                      {rule.datasource}
                    </Badge>
                    <span className="tabular-nums">
                      {rule.expected_min} - {rule.expected_max}
                    </span>
                    {latest && (
                      <>
                        <span className="text-muted-foreground">•</span>
                        <span className="tabular-nums font-medium">{latest.value.toFixed(2)}</span>
                      </>
                    )}
                  </div>
                  {latest?.ts && (
                    <div className="text-xs text-muted-foreground mt-1">
                      {new Date(latest.ts).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}
                    </div>
                  )}
                </button>
              );
            })
          )}
        </div>
      </ScrollArea>
    </div>
  );
}
