import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { cn } from "@/lib/utils";
import { Database, ChevronDown, RefreshCcw, Bell, LayoutGrid, Settings, ShieldCheck, LogOut } from "lucide-react";
import * as React from "react";
import { useLocation, Link } from "react-router-dom";
import { getUserDisplayName, useAuth } from "@/contexts/AuthContext";
import { useConnectionContext, type Datasource } from "@/contexts/ConnectionContext";
import { isConnectionAllowed } from "@/lib/auth-utils";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { GlobalSearch } from "@/components/dashboard/GlobalSearch";
import { DATABRICKS_ONLY_DEMO } from "@/lib/demo-config";
import { CatalogScopePicker } from "@/components/app/CatalogScopePicker";
import { LakebaseBranchSwitcher } from "@/components/app/LakebaseBranchControl";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { BellMicroIcon, RefreshMicroIcon } from "@/components/icons/CustomIcons";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";

const WorkspaceProfileDialog = React.lazy(() =>
  import("@/components/app/ProfileDialogs").then((m) => ({ default: m.WorkspaceProfileDialog })),
);
const PersonalSettingsDialog = React.lazy(() =>
  import("@/components/app/ProfileDialogs").then((m) => ({ default: m.PersonalSettingsDialog })),
);

export function AppHeader({ className }: { className?: string }) {
  const location = useLocation();
  const { user, logout, isSuperAdmin, isWorkspaceNative } = useAuth();
  const ctx = useConnectionContext();
  
  // Safety checks for context
  const connections = React.useMemo(() => ctx?.connections || [], [ctx?.connections]);
  const activeConnectionId = ctx?.activeConnectionId || {};
  const toggleConnectionId = ctx?.toggleConnectionId || (() => {});
  const isLoading = ctx?.isLoading || false;
  const refreshConnections = ctx?.refreshConnections || (async () => {});

  const currentPath = location.pathname;
  const [connSearch, setConnSearch] = React.useState("");
  const [profileOpen, setProfileOpen] = React.useState(false);
  const [settingsOpen, setSettingsOpen] = React.useState(false);

  const selectedTable = ctx?.selectedTable ?? null;
  const setSelectedTable = ctx?.setSelectedTable ?? (() => {});

  const recentAlertsQuery = useQuery({
    queryKey: ["header_alert_events"],
    queryFn: () =>
      apiGet<{
        items: Array<{
          event_id: string;
          action_name: string;
          table_name: string;
          status: string;
          reason: string;
          timestamp: string;
        }>;
      }>("/actions/events?limit=8"),
    refetchInterval: 60_000,
    retry: false,
  });
  const recentEvents = recentAlertsQuery.data?.items ?? [];
  const alertBadgeCount = recentEvents.filter((e) => e.status === "FIRED" || e.status === "FAILED").length;

  const filteredConnections = React.useMemo(() => {
    if (!user) return [];
    return connections.filter((c) =>
      isConnectionAllowed(
        {
          allowedDatasources: user.allowedDatasources || [],
          allowedConnections: user.allowedConnections || [],
          allowedTables: user.allowedTables || [],
        },
        c.datasource || "",
        c.connection_name,
        c.id,
        isSuperAdmin,
      ),
    );
  }, [connections, user, isSuperAdmin]);

  const activeCount = Object.values(activeConnectionId).reduce((sum, ids) => sum + (ids?.length || 0), 0);

  const groupedConnections = React.useMemo(() => {
    const groups: Record<string, typeof filteredConnections> = {};
    for (const c of filteredConnections) {
      if (connSearch && !c.connection_name.toLowerCase().includes(connSearch.toLowerCase())) continue;
      const ds = (c.datasource || "UNKNOWN").toUpperCase();
      if (!groups[ds]) groups[ds] = [];
      groups[ds].push(c);
    }
    return groups;
  }, [filteredConnections, connSearch]);

  const getPageTitle = () => {
    switch (currentPath) {
      case "/":
      case "/dashboard":
        return "Command Center";
      case "/tables":
        return "Asset Catalog";
      case "/alerts":
        return "Alerts & Quality Gates";
      case "/governance":
        return "Governance, RBAC & Audit";
      case "/integrations":
        return "Integrations";
      default:
        return "SentrixDQ";
    }
  };

  return (
    <header className={cn(
        "h-14 flex items-center justify-between px-5 border-b border-slate-200/60 bg-white/80 backdrop-blur-xl sticky top-0 z-30 transition-all",
        className
    )}>
      <div className="flex items-center gap-3">
        <SidebarTrigger className="h-8 w-8 text-slate-600 hover:bg-slate-100 rounded-full" />
        <div className="h-4 w-[1px] bg-slate-200 hidden md:block" />
        <h1 className="text-sm font-bold tracking-tight text-slate-900 hidden md:block">{getPageTitle()}</h1>
      </div>

      <div className="flex-1 max-w-md mx-4 hidden lg:block">
        <GlobalSearch />
      </div>

      <div className="flex items-center gap-2">
        {isWorkspaceNative ? (
          <CatalogScopePicker
            selectedTable={selectedTable}
            onSelectTable={setSelectedTable}
          />
        ) : (
        <Popover>
          <PopoverTrigger asChild>
            <Button 
                variant="outline" 
                size="sm" 
                className={cn(
                    "h-8 gap-2 rounded-full border-slate-200/80 hover:bg-slate-50 font-medium transition-all px-3.5",
                    activeCount > 0 ? "bg-sky-50 border-sky-200 text-slate-900 hover:bg-sky-100/80" : ""
                )}
            >
              <Database className="h-3.5 w-3.5 text-sky-600" />
              <span className="text-[11px] font-bold">
                {activeCount === 0 ? "Select Scope" : `${activeCount} Active`}
              </span>
              <ChevronDown className="h-3 w-3 opacity-50" />
            </Button>
          </PopoverTrigger>
          <PopoverContent className="w-72 p-0 rounded-2xl shadow-2xl border-slate-200/70" align="end">
            <div className="p-3 border-b bg-slate-50/50">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[10px] font-black uppercase tracking-widest text-slate-500">Active Scope</span>
                <Button variant="ghost" size="icon" className="h-5 w-5" onClick={refreshConnections} disabled={isLoading}>
                  <RefreshMicroIcon className="h-3.5 w-3.5" spinning={isLoading} />
                </Button>
              </div>
              <Input
                placeholder="Search connections..."
                className="h-8 text-xs bg-white rounded-lg"
                value={connSearch}
                onChange={(e) => setConnSearch(e.target.value)}
              />
            </div>
            <ScrollArea className="h-64">
              <div className="p-2">
                {Object.entries(groupedConnections).map(([ds, conns]) => (
                  <div key={ds} className="mb-4 last:mb-0">
                    <div className="px-2 py-1 text-[9px] font-bold text-slate-400 uppercase tracking-widest">{ds}</div>
                    <div className="space-y-1 mt-1">
                      {conns.map((c) => {
                        const isActive = activeConnectionId[ds.toLowerCase() as Datasource]?.includes(c.id);
                        return (
                          <div
                            key={c.id}
                            className={cn(
                              "flex items-center gap-3 p-2 rounded-lg cursor-pointer transition-colors",
                              isActive ? "bg-indigo-50/50" : "hover:bg-slate-50"
                            )}
                            onClick={() => toggleConnectionId(ds.toLowerCase() as Datasource, c.id)}
                          >
                            <Checkbox 
                                checked={!!isActive} 
                                className="h-3.5 w-3.5 border-slate-300 data-[state=checked]:bg-indigo-600 data-[state=checked]:border-indigo-600" 
                            />
                            <div className="flex flex-col min-w-0">
                              <span className={cn("text-xs font-medium truncate", isActive ? "text-indigo-700" : "text-slate-600")}>
                                {c.connection_name}
                              </span>
                              <span className="text-[9px] text-slate-400 truncate uppercase tracking-tighter">{c.id}</span>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            </ScrollArea>
          </PopoverContent>
        </Popover>
        )}

        <div className="h-4 w-[1px] bg-slate-200 mx-1" />

        <LakebaseBranchSwitcher />

        <Popover>
          <PopoverTrigger asChild>
            <Button variant="ghost" size="icon" className="h-9 w-9 text-slate-600 hover:text-slate-900 hover:bg-slate-100 rounded-full relative" title="Alerts & Quality Gate Events">
              <BellMicroIcon className="h-4.5 w-4.5" active={alertBadgeCount > 0} />
              {alertBadgeCount > 0 && (
                <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-rose-500 text-[9px] font-bold text-white flex items-center justify-center">
                  {alertBadgeCount}
                </span>
              )}
            </Button>
          </PopoverTrigger>
          <PopoverContent className="w-80 p-0 rounded-2xl shadow-2xl border-slate-200/70" align="end">
            <div className="p-3 border-b bg-slate-50/70 flex items-center justify-between">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-600">Recent Alerts &amp; Gates</span>
              <Link to="/alerts" className="text-[11px] font-semibold text-sky-600 hover:underline">
                Manage All
              </Link>
            </div>
            <ScrollArea className="max-h-64">
              {recentEvents.length === 0 ? (
                <div className="p-4 text-xs text-muted-foreground text-center">No alert events recorded yet.</div>
              ) : (
                <div className="divide-y">
                  {recentEvents.map((ev) => (
                    <div key={ev.event_id} className="p-2.5 text-xs space-y-0.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold truncate">{ev.action_name}</span>
                        <Badge variant={ev.status === "FIRED" ? "default" : ev.status === "FAILED" ? "destructive" : "secondary"} className="text-[9px]">
                          {ev.status}
                        </Badge>
                      </div>
                      <div className="text-[11px] text-muted-foreground truncate">{ev.table_name} — {ev.reason}</div>
                    </div>
                  ))}
                </div>
              )}
            </ScrollArea>
          </PopoverContent>
        </Popover>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" className="h-8 w-8 rounded-full p-0 border border-slate-200">
              <Avatar className="h-full w-full">
                <AvatarFallback className="bg-indigo-50 text-indigo-600 text-[10px] font-black uppercase">
                  {getUserDisplayName(user).substring(0, 2) || "US"}
                </AvatarFallback>
              </Avatar>
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-56 rounded-xl shadow-2xl border-border/40">
            <DropdownMenuLabel>
                <div className="flex flex-col">
                    <span className="text-sm font-bold text-slate-800">{getUserDisplayName(user)}</span>
                    <span className="text-[10px] text-slate-500 uppercase tracking-widest">{user?.role}</span>
                </div>
            </DropdownMenuLabel>
            {(user?.myApplications?.length ?? 0) > 0 && !DATABRICKS_ONLY_DEMO ? (
              <>
                <DropdownMenuLabel className="text-[10px] text-slate-500 uppercase tracking-widest font-bold pt-1">
                  My applications
                </DropdownMenuLabel>
                {user!.myApplications!.slice(0, 10).map((a) => (
                  <DropdownMenuItem key={a.app_id} asChild className="cursor-pointer">
                    <Link
                      to={`/applications/${encodeURIComponent(a.app_id)}`}
                      className="flex w-full items-center gap-2"
                    >
                      <LayoutGrid className="h-3.5 w-3.5 shrink-0 text-indigo-500" />
                      <span className="truncate text-sm">{a.name}</span>
                    </Link>
                  </DropdownMenuItem>
                ))}
              </>
            ) : null}
            <DropdownMenuSeparator />
            <DropdownMenuItem
              className="gap-2 cursor-pointer focus:bg-slate-50"
              asChild
            >
              <Link to="/governance" className="flex w-full items-center gap-2">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                <span>Governance &amp; RBAC</span>
              </Link>
            </DropdownMenuItem>
            <DropdownMenuItem
              className="gap-2 cursor-pointer focus:bg-slate-50"
              onSelect={() => setProfileOpen(true)}
            >
              <LayoutGrid className="h-3.5 w-3.5 text-sky-600" />
              <span>Workspace Profile</span>
            </DropdownMenuItem>
            <DropdownMenuItem
              className="gap-2 cursor-pointer focus:bg-slate-50"
              onSelect={() => setSettingsOpen(true)}
            >
              <Settings className="h-3.5 w-3.5 text-indigo-600" />
              <span>Personal Settings</span>
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem
              className="text-red-600 gap-2 cursor-pointer focus:bg-red-50 focus:text-red-600"
              onSelect={() => {
                void logout();
              }}
            >
              <LogOut className="h-3.5 w-3.5" />
              <span>Logout Session</span>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {(profileOpen || settingsOpen) && (
        <React.Suspense fallback={null}>
          {profileOpen && (
            <WorkspaceProfileDialog open={profileOpen} onOpenChange={setProfileOpen} />
          )}
          {settingsOpen && (
            <PersonalSettingsDialog open={settingsOpen} onOpenChange={setSettingsOpen} />
          )}
        </React.Suspense>
      )}
    </header>
  );
}
