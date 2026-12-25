import { useMemo, useState } from "react";
import { LayoutDashboard, RefreshCcw, ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import type { Connection } from "@/lib/api-integrations-connections";
import { BI_TOOL_LABELS, type BiDatasource } from "@/features/integrations/config";

export type BiConnPair = { datasource: BiDatasource; connectionId: string };

type Props = {
  connections: Connection[];
  activePairs: BiConnPair[];
  onToggle: (datasource: BiDatasource, connectionId: string) => void;
  onRefresh?: () => void;
  isLoading?: boolean;
};

export function BiConnectionScopePicker({
  connections,
  activePairs,
  onToggle,
  onRefresh,
  isLoading,
}: Props) {
  const [search, setSearch] = useState("");

  const grouped = useMemo(() => {
    const q = search.trim().toLowerCase();
    const byDs: Record<string, Connection[]> = {};
    for (const c of connections) {
      const ds = (c.datasource || "").toLowerCase();
      if (!ds.startsWith("bi_")) continue;
      if (q && !c.connection_name.toLowerCase().includes(q) && !c.id.toLowerCase().includes(q)) {
        continue;
      }
      if (!byDs[ds]) byDs[ds] = [];
      byDs[ds].push(c);
    }
    return byDs;
  }, [connections, search]);

  const activeCount = activePairs.length;

  const isActive = (ds: BiDatasource, id: string) =>
    activePairs.some((p) => p.datasource === ds && p.connectionId === id);

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          className={cn(
            "h-8 gap-2 rounded-lg border-slate-200/60 text-[10px] font-bold uppercase tracking-wider",
            activeCount > 0 && "bg-indigo-50 border-indigo-100 text-indigo-700"
          )}
        >
          <LayoutDashboard className="h-3.5 w-3.5" />
          {activeCount === 0 ? "Select BI sources" : `${activeCount} BI source${activeCount === 1 ? "" : "s"}`}
          <ChevronDown className="h-3 w-3 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-80 p-0 rounded-xl shadow-2xl border-border/40" align="start">
        <div className="p-3 border-b bg-slate-50/50">
          <div className="flex items-center justify-between mb-2">
            <span className="text-[10px] font-black uppercase tracking-widest text-slate-500">
              Dashboard connections
            </span>
            {onRefresh && (
              <Button
                variant="ghost"
                size="icon"
                className="h-5 w-5"
                onClick={onRefresh}
                disabled={isLoading}
              >
                <RefreshCcw className={cn("h-3 w-3", isLoading && "animate-spin")} />
              </Button>
            )}
          </div>
          <Input
            placeholder="Search BI connections..."
            className="h-8 text-xs bg-white rounded-lg"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <ScrollArea className="h-56">
          <div className="p-2">
            {Object.keys(grouped).length === 0 ? (
              <p className="px-2 py-6 text-center text-[11px] text-slate-400 font-medium">
                No BI tool connections found. Add one under Integrations → BI Tools.
              </p>
            ) : (
              Object.entries(grouped).map(([ds, conns]) => (
                <div key={ds} className="mb-3 last:mb-0">
                  <div className="px-2 py-1 text-[9px] font-bold text-slate-400 uppercase tracking-widest">
                    {BI_TOOL_LABELS[ds as BiDatasource] || ds}
                  </div>
                  <div className="space-y-1 mt-1">
                    {conns.map((c) => {
                      const biDs = ds as BiDatasource;
                      const checked = isActive(biDs, c.id);
                      return (
                        <div
                          key={c.id}
                          className={cn(
                            "flex items-center gap-3 p-2 rounded-lg cursor-pointer transition-colors",
                            checked ? "bg-indigo-50/50" : "hover:bg-slate-50"
                          )}
                          onClick={() => onToggle(biDs, c.id)}
                        >
                          <Checkbox
                            checked={checked}
                            className="h-3.5 w-3.5 border-slate-300 data-[state=checked]:bg-indigo-600 data-[state=checked]:border-indigo-600"
                          />
                          <div className="flex flex-col min-w-0">
                            <span
                              className={cn(
                                "text-xs font-medium truncate",
                                checked ? "text-indigo-700" : "text-slate-600"
                              )}
                            >
                              {c.connection_name}
                            </span>
                            <span className="text-[9px] text-slate-400 truncate uppercase tracking-tighter">
                              {c.id}
                            </span>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))
            )}
          </div>
        </ScrollArea>
      </PopoverContent>
    </Popover>
  );
}
