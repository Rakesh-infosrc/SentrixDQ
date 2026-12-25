import * as React from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useAuth } from "@/contexts/AuthContext";
import { UserManagement } from "@/components/app/UserManagement";
import { Monitor, Activity, Users, RefreshCw } from "lucide-react";

type ApiCall = {
  timestamp: string;
  method: string;
  path: string;
  query_params: string;
  status_code: number | null;
  duration_ms: number;
  client_ip: string;
  error: string | null;
};

type ApiCallsResp = {
  total: number;
  limit: number;
  calls: ApiCall[];
};

export default function Settings() {
  const { isAdmin, isSuperAdmin } = useAuth();

  const diag = useQuery({
    queryKey: ["admin_diagnostics"],
    queryFn: () => apiGet<Record<string, unknown>>("/admin/diagnostics"),
    staleTime: 5_000,
    enabled: isSuperAdmin,
  });

  const apiCalls = useQuery({
    queryKey: ["admin_api_calls"],
    queryFn: () => apiGet<ApiCallsResp>("/admin/api-calls?limit=200"),
    staleTime: 2_000,
    refetchInterval: 3_000, // Auto-refresh every 3 seconds
    enabled: isSuperAdmin,
  });

  return (
    <main className="h-full overflow-hidden">
      <div className="flex h-full flex-col gap-6 p-8">
        <header className="flex items-center justify-between gap-4 border-b pb-6">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-foreground">Settings</h1>
            <p className="text-sm text-muted-foreground">Operational diagnostics, audit logs and user management</p>
          </div>
          <Button
            variant="outline"
            size="sm"
            className="h-9 px-4"
            onClick={() => {
              diag.refetch();
              apiCalls.refetch();
            }}
            disabled={diag.isFetching || apiCalls.isFetching}
          >
            <RefreshCw className={cn("h-4 w-4 mr-2", (diag.isFetching || apiCalls.isFetching) && "animate-spin")} />
            Refresh Data
          </Button>
        </header>

        <section className="min-h-0 flex-1">
          <Tabs defaultValue="api-calls" className="flex h-full flex-col">
            <div className="mb-6 flex justify-start">
              <TabsList className="bg-muted/50 p-1 rounded-lg h-10 w-auto gap-1">
                <TabsTrigger
                  value="api-calls"
                  className="data-[state=active]:bg-background data-[state=active]:shadow-sm rounded-md px-6 text-xs font-semibold h-8"
                >
                  <Activity className="h-3.5 w-3.5 mr-2" /> API Calls
                </TabsTrigger>
                <TabsTrigger
                  value="diagnostics"
                  className="data-[state=active]:bg-background data-[state=active]:shadow-sm rounded-md px-6 text-xs font-semibold h-8"
                >
                  <Monitor className="h-3.5 w-3.5 mr-2" /> Diagnostics
                </TabsTrigger>
                {isAdmin && (
                  <TabsTrigger
                    value="users"
                    className="data-[state=active]:bg-background data-[state=active]:shadow-sm rounded-md px-6 text-xs font-semibold h-8"
                  >
                    <Users className="h-3.5 w-3.5 mr-2" /> Users
                  </TabsTrigger>
                )}
              </TabsList>
            </div>

            <TabsContent value="api-calls" className="min-h-0 flex-1 mt-0">
              <Card className="h-full min-h-0 shadow-sm border-border/60 bg-white">
                <CardHeader className="py-4 border-b border-border/40">
                  <CardTitle className="text-sm font-semibold text-foreground">Recent API Calls ({apiCalls.data?.total ?? 0})</CardTitle>
                </CardHeader>
                <CardContent className="min-h-0 p-0">
                  <ScrollArea className="h-[calc(100%-1px)]">
                    {apiCalls.isLoading && <div className="p-8 text-sm text-muted-foreground flex items-center justify-center gap-2"><RefreshCw className="h-4 w-4 animate-spin" /> Loading API calls…</div>}
                    {apiCalls.isError && (
                      <div className="p-8 text-sm text-destructive bg-destructive/5 text-center">
                        Failed to load API calls. Ensure the backend is running.
                      </div>
                    )}
                    {apiCalls.data && (
                      <div className="min-w-[800px]">
                        <div className="grid grid-cols-[180px_80px_1fr_100px_100px_120px] gap-2 border-b bg-muted/30 px-4 py-2 text-[10px] font-bold uppercase tracking-wider text-muted-foreground sticky top-0 z-10 backdrop-blur-md">
                          <div>Timestamp</div>
                          <div>Method</div>
                          <div>Path</div>
                          <div>Status</div>
                          <div>Duration</div>
                          <div>Client IP</div>
                        </div>
                        <div className="divide-y divide-border/40">
                          {apiCalls.data.calls.map((call, idx) => (
                            <div
                              key={idx}
                              className={cn(
                                "grid grid-cols-[180px_80px_1fr_100px_100px_120px] gap-2 px-4 py-2.5 text-xs transition-colors items-center",
                                call.error || (call.status_code && call.status_code >= 400)
                                  ? "bg-red-50 text-red-900"
                                  : "hover:bg-muted/30 text-foreground/80"
                              )}
                            >
                              <div className="text-muted-foreground/70 font-mono tabular-nums">
                                {new Date(call.timestamp).toLocaleTimeString()}
                              </div>
                              <div className="font-bold text-foreground/90">{call.method}</div>
                              <div className="truncate font-mono text-[11px] text-muted-foreground">
                                {call.path}
                                {call.query_params && (
                                  <span className="text-primary/70">?{call.query_params}</span>
                                )}
                              </div>
                              <div className={cn(
                                "font-semibold",
                                call.status_code && call.status_code >= 400 ? "text-red-600" : "text-emerald-600"
                              )}>
                                {call.status_code ?? (call.error ? "ERROR" : "—")}
                              </div>
                              <div className="text-muted-foreground/70 tabular-nums">
                                {call.duration_ms.toFixed(0)}ms
                              </div>
                              <div className="text-muted-foreground/70 font-mono">{call.client_ip}</div>
                            </div>
                          ))}
                        </div>
                        {apiCalls.data.calls.length === 0 && (
                          <div className="py-20 text-center text-sm text-muted-foreground">
                            No API calls recorded yet.
                          </div>
                        )}
                      </div>
                    )}
                  </ScrollArea>
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="diagnostics" className="min-h-0 flex-1 mt-0">
              <Card className="h-full min-h-0 shadow-sm border-border/60 bg-white">
                <CardHeader className="py-4 border-b border-border/40">
                  <CardTitle className="text-sm font-semibold text-foreground">System Diagnostics</CardTitle>
                </CardHeader>
                <CardContent className="min-h-0 p-4">
                  <ScrollArea className="h-full">
                    {diag.isLoading && <div className="text-sm text-muted-foreground flex items-center gap-2"><RefreshCw className="h-4 w-4 animate-spin" /> Loading…</div>}
                    {diag.isError && (
                      <div className="text-sm text-destructive py-4">
                        Failed to load diagnostics. Ensure the backend is running.
                      </div>
                    )}
                    {diag.data && (
                      <pre className="rounded-xl border bg-slate-50 p-6 text-xs font-mono text-slate-800 leading-relaxed shadow-inner overflow-auto">
                        {JSON.stringify(diag.data, null, 2)}
                      </pre>
                    )}
                  </ScrollArea>
                </CardContent>
              </Card>
            </TabsContent>

            {isAdmin && (
              <TabsContent value="users" className="mt-0 flex min-h-0 flex-1 flex-col overflow-hidden">
                <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-1">
                  <UserManagement />
                </div>
              </TabsContent>
            )}
          </Tabs>
        </section>
      </div>
    </main>
  );
}
