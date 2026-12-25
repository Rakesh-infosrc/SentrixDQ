import * as React from "react";
import { Check, ChevronDown, Layers, RefreshCw } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
    Command,
    CommandEmpty,
    CommandGroup,
    CommandInput,
    CommandItem,
    CommandList,
} from "@/components/ui/command";
import {
    Popover,
    PopoverContent,
    PopoverTrigger,
} from "@/components/ui/popover";
import { Badge } from "@/components/ui/badge";
import { useConnectionContext, type Datasource } from "@/contexts/ConnectionContext";
import { useAuth } from "@/contexts/AuthContext";
import { isConnectionAllowed } from "@/lib/auth-utils";

export function MultiConnectionSelector() {
    const [open, setOpen] = React.useState(false);
    const { connections, activeConnectionId, toggleConnectionId, isLoading } = useConnectionContext();
    const { user, isSuperAdmin } = useAuth();

    const selectedCount = Object.values(activeConnectionId).reduce(
        (acc, ids) => acc + (ids?.length || 0),
        0
    );

    const groupedConnections = React.useMemo(() => {
        const groups: Record<string, typeof connections> = {};

        // Filter connections based on user scope
        const allowedLinks = connections.filter((c) =>
            isConnectionAllowed(
                {
                    allowedDatasources: user?.allowedDatasources || [],
                    allowedConnections: user?.allowedConnections || [],
                    allowedTables: user?.allowedTables || [],
                },
                c.datasource || "",
                c.connection_name,
                c.id,
                isSuperAdmin,
            ),
        );

        allowedLinks.forEach((c) => {
            const ds = (c.datasource || "unknown").toLowerCase();
            if (!groups[ds]) groups[ds] = [];
            groups[ds].push(c);
        });
        return groups;
    }, [connections, user, isSuperAdmin]);

    const dsOrder: Record<string, number> = {
        databricks: 1,
        snowflake: 2,
        bigquery: 3,
    };

    const sortedGroups = Object.entries(groupedConnections).sort(([a], [b]) => {
        return (dsOrder[a] || 99) - (dsOrder[b] || 99);
    });

    return (
        <Popover open={open} onOpenChange={setOpen}>
            <PopoverTrigger asChild>
                <Button
                    variant="outline"
                    role="combobox"
                    aria-expanded={open}
                    className="h-9 min-w-[200px] justify-between px-3 font-normal bg-background"
                >
                    <div className="flex items-center gap-2 overflow-hidden">
                        <Layers className="h-4 w-4 shrink-0 opacity-50 text-primary" />
                        <span className="truncate font-medium">
                            {selectedCount === 0
                                ? "Named Connections"
                                : `${selectedCount} Connection${selectedCount > 1 ? "s" : ""} Active`}
                        </span>
                    </div>
                    {isLoading ? (
                        <RefreshCw className="ml-2 h-3 w-3 animate-spin opacity-50" />
                    ) : (
                        <ChevronDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
                    )}
                </Button>
            </PopoverTrigger>
            <PopoverContent className="w-[320px] p-0" align="start">
                <Command className="border-none">
                    <CommandInput placeholder="Search connections..." className="h-9" />
                    <CommandList className="max-h-[400px]">
                        {isLoading ? (
                            <div className="flex h-20 items-center justify-center text-sm text-muted-foreground">
                                <RefreshCw className="mr-2 h-4 w-4 animate-spin" />
                                <span>Loading connections...</span>
                            </div>
                        ) : (
                            <>
                                <CommandEmpty>No connection found.</CommandEmpty>
                                {sortedGroups.map(([ds, conns]) => (
                                    <CommandGroup key={ds} heading={ds.toUpperCase()}>
                                        {conns.map((c) => {
                                            const isActive = activeConnectionId[ds as Datasource]?.includes(c.id);
                                            return (
                                                <CommandItem
                                                    key={c.id}
                                                    onSelect={() => toggleConnectionId(ds as Datasource, c.id)}
                                                    className="flex cursor-pointer items-center justify-between py-2"
                                                >
                                                    <div className="flex items-center gap-2 overflow-hidden">
                                                        <div
                                                            className={cn(
                                                                "flex h-4 w-4 shrink-0 items-center justify-center rounded-sm border border-primary transition-colors",
                                                                isActive ? "bg-primary text-primary-foreground" : "bg-transparent opacity-40"
                                                            )}
                                                        >
                                                            {isActive && <Check className="h-3 w-3" />}
                                                        </div>
                                                        <span className={cn(
                                                            "truncate text-sm",
                                                            isActive ? "font-medium text-foreground" : "text-muted-foreground"
                                                        )}>
                                                            {c.connection_name}
                                                        </span>
                                                    </div>
                                                    {c.test_status === "connected" && (
                                                        <div className="h-1.5 w-1.5 rounded-full bg-green-500 shadow-[0_0_8px_rgba(34,197,94,0.6)]" title="Connected" />
                                                    )}
                                                </CommandItem>
                                            );
                                        })}
                                    </CommandGroup>
                                ))}
                            </>
                        )}
                    </CommandList>
                </Command>
            </PopoverContent>
        </Popover>
    );
}
