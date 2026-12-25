import * as React from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { toast } from "@/hooks/use-toast";
import { cn } from "@/lib/utils";
import {
  activateConnection,
  deactivateConnection,
  getLookerStudioOAuthStatus,
  listConnectionDashboards,
  saveConnectionCredentials,
  saveScope,
  startLookerStudioOAuth,
  testConnection,
  updateConnection,
  type Connection,
} from "@/lib/api-integrations-connections";
import {
  BI_CREDENTIAL_FIELDS,
  type BiDatasource,
  BI_TOOL_LABELS,
  isComingSoonBiTool,
} from "@/features/integrations/config";
import { ChevronRight, Copy, ExternalLink, LayoutDashboard, RefreshCcw } from "lucide-react";

type Props = {
  biTool: BiDatasource;
  connection: Connection;
  step: number;
  setStep: (n: number) => void;
  onRefresh: () => void;
};

export function BiToolSetupStepper({ biTool, connection, step, setStep, onRefresh }: Props) {
  const credDef = BI_CREDENTIAL_FIELDS[biTool];
  const comingSoon = isComingSoonBiTool(biTool);
  const isStudio = biTool === "bi_looker_studio";

  const [details, setDetails] = React.useState({
    connection_name: connection.connection_name,
    description: connection.description ?? "",
    owner_team: connection.owner_team ?? "",
  });
  const [credForm, setCredForm] = React.useState<Record<string, string>>({});
  const [testLoading, setTestLoading] = React.useState(false);
  const [testResult, setTestResult] = React.useState<{ status: string; message: string } | null>(null);
  const [dashboards, setDashboards] = React.useState<{ label: string; value: string }[]>([]);
  const [dashboardsLoading, setDashboardsLoading] = React.useState(false);
  const [dashboardError, setDashboardError] = React.useState<string | null>(null);
  const [allowedDashboards, setAllowedDashboards] = React.useState<string[]>(connection.allowed_dashboards ?? []);
  const [studioOAuth, setStudioOAuth] = React.useState<{
    connected: boolean;
    configured: boolean;
    redirect_uri: string;
  } | null>(null);
  const [studioOAuthLoading, setStudioOAuthLoading] = React.useState(false);
  const [showStudioAdvanced, setShowStudioAdvanced] = React.useState(false);
  const steps = [
    { n: 1, label: "Connection & credentials" },
    { n: 2, label: "Test connection" },
    { n: 3, label: "Dashboard scope" },
    { n: 4, label: "Save & activate" },
  ];

  const canTest = connection.test_status === "connected" || testResult?.status === "success";

  React.useEffect(() => {
    setDetails({
      connection_name: connection.connection_name,
      description: connection.description ?? "",
      owner_team: connection.owner_team ?? "",
    });
    setAllowedDashboards(connection.allowed_dashboards ?? []);
    setDashboards([]);
    setTestResult(null);
  }, [connection.id]);

  const refreshStudioOAuthStatus = React.useCallback(async () => {
    if (!isStudio || !connection.id) return;
    try {
      const st = await getLookerStudioOAuthStatus(connection.id, biTool);
      setStudioOAuth(st);
    } catch {
      setStudioOAuth(null);
    }
  }, [isStudio, connection.id, biTool]);

  React.useEffect(() => {
    if (isStudio && step >= 1) void refreshStudioOAuthStatus();
  }, [isStudio, step, connection.id, refreshStudioOAuthStatus]);

  // Load full dashboard catalog when opening scope step (not only pre-selected items).
  React.useEffect(() => {
    if (step === 3 && !comingSoon && canTest && !dashboardsLoading) {
      void fetchDashboards();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- fetch when entering step 3 / connection changes
  }, [step, connection.id, comingSoon, canTest]);

  const selectedDashboardKeys = React.useMemo(() => {
    const keys = new Set<string>();
    for (const id of allowedDashboards) {
      const k = String(id).trim().toLowerCase();
      if (k) keys.add(k);
    }
    return keys;
  }, [allowedDashboards]);

  const isDashboardSelected = (d: { label: string; value: string }) => {
    const value = (d.value || "").trim().toLowerCase();
    const label = (d.label || "").trim().toLowerCase();
    return selectedDashboardKeys.has(value) || (label ? selectedDashboardKeys.has(label) : false);
  };

  React.useEffect(() => {
    if (!isStudio) return;
    const onFocus = () => void refreshStudioOAuthStatus();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [isStudio, refreshStudioOAuthStatus]);

  async function handleSaveDraft() {
    await updateConnection(biTool, connection.id, {
      connection_name: details.connection_name,
      description: details.description || undefined,
      owner_team: details.owner_team || undefined,
    });
    const payload: Record<string, string> = {};
    credDef.fields.forEach((f) => {
      const v = (credForm[f.key] ?? "").trim();
      if (v && v !== "••••••••") payload[f.key] = v;
    });
    if (Object.keys(payload).length) {
      await saveConnectionCredentials(biTool, connection.id, { payload });
    }
    toast({ title: "Saved" });
    onRefresh();
  }

  async function handleTest() {
    setTestLoading(true);
    setTestResult(null);
    try {
      await handleSaveDraft();
      const res = await testConnection(biTool, connection.id, { payload: {} });
      setTestResult({ status: res.status, message: res.message });
      if (res.status === "success") toast({ title: "Connection OK", description: res.message });
      else toast({ title: "Test failed", description: res.message, variant: "destructive" });
      onRefresh();
    } catch (e) {
      toast({ title: "Test failed", description: String(e), variant: "destructive" });
    } finally {
      setTestLoading(false);
    }
  }

  async function fetchDashboards() {
    setDashboardsLoading(true);
    setDashboardError(null);
    try {
      const res = await listConnectionDashboards(biTool, connection.id, 90000);
      const items = (res.dashboards || []).map((d) => ({
        label: d.label || d.title || d.value,
        value: d.value || d.id,
      }));
      setDashboards(items);
      if (res.error) setDashboardError(res.error);
      if (!items.length && !res.error) {
        setDashboardError("No dashboards returned. Check credentials and API access.");
      }
    } catch (e) {
      setDashboardError(String(e));
    } finally {
      setDashboardsLoading(false);
    }
  }

  async function handleSaveScope() {
    await saveScope(biTool, connection.id, {
      scope_enabled: allowedDashboards.length > 0,
      allowed_databases: [],
      allowed_schemas: [],
      allowed_dashboards: allowedDashboards,
    });
    toast({ title: "Dashboard scope saved" });
    onRefresh();
  }

  async function handleConnectLookerStudio() {
    setStudioOAuthLoading(true);
    try {
      const res = await startLookerStudioOAuth(connection.id, {
        oauth_client_id: credForm.looker_studio_oauth_client_id,
        oauth_client_secret: credForm.looker_studio_oauth_client_secret,
      }, biTool);
      window.open(res.authorization_url, "_blank", "noopener,noreferrer");
      toast({ title: "Google sign-in opened", description: "Complete auth in the new tab, then return here." });
    } catch (e) {
      toast({ title: "OAuth failed", description: String(e), variant: "destructive" });
    } finally {
      setStudioOAuthLoading(false);
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      <div className="shrink-0 border-b px-4 py-2 flex flex-wrap gap-2">
        {steps.map((s) => (
          <Button
            key={s.n}
            variant={step === s.n ? "secondary" : "ghost"}
            size="sm"
            onClick={() => setStep(s.n)}
          >
            {s.n}. {s.label}
          </Button>
        ))}
      </div>
      <ScrollArea className="flex-1 min-h-0 p-4">
        {comingSoon && (
          <p className="text-sm text-amber-700 dark:text-amber-400 mb-3 rounded-md border border-amber-200 bg-amber-50 dark:bg-amber-950/30 p-3">
            {BI_TOOL_LABELS[biTool]} dashboard discovery is coming soon. You can save credentials now.
          </p>
        )}

        <Collapsible open={step === 1} onOpenChange={(o) => o && setStep(1)}>
          <Card className="mb-3">
            <CollapsibleTrigger asChild>
              <CardHeader className="cursor-pointer flex flex-row items-center justify-between pb-2">
                <CardTitle className="text-sm">1. {BI_TOOL_LABELS[biTool]} — credentials</CardTitle>
                <ChevronRight className={cn("h-4 w-4", step === 1 && "rotate-90")} />
              </CardHeader>
            </CollapsibleTrigger>
            <CollapsibleContent>
              <CardContent className="space-y-3 pt-0">
                <div className="grid gap-2 sm:grid-cols-2">
                  <div>
                    <Label className="text-xs">Connection name</Label>
                    <Input
                      value={details.connection_name}
                      onChange={(e) => setDetails((p) => ({ ...p, connection_name: e.target.value }))}
                    />
                  </div>
                  <div>
                    <Label className="text-xs">Owner team (optional)</Label>
                    <Input
                      value={details.owner_team}
                      onChange={(e) => setDetails((p) => ({ ...p, owner_team: e.target.value }))}
                    />
                  </div>
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  {credDef.fields.map((f) => (
                    <div key={f.key} className={f.key.includes("url") || f.key === "host" ? "sm:col-span-2" : ""}>
                      <Label className="text-xs">{f.label}</Label>
                      <Input
                        type={f.type === "password" ? "password" : "text"}
                        placeholder={f.placeholder}
                        value={credForm[f.key] ?? ""}
                        onChange={(e) => setCredForm((p) => ({ ...p, [f.key]: e.target.value }))}
                      />
                    </div>
                  ))}
                </div>
                {isStudio && (
                  <div className="rounded-md border p-3 space-y-2 bg-muted/20">
                    <p className="text-xs text-muted-foreground">
                      Enable <strong>Data Studio API</strong> in GCP, add OAuth redirect URI, then connect Google.
                    </p>
                    {studioOAuth?.redirect_uri && (
                      <div className="flex gap-2 items-start rounded border bg-background p-2">
                        <code className="text-[10px] break-all flex-1">{studioOAuth.redirect_uri}</code>
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          className="h-7 w-7"
                          onClick={() => {
                            navigator.clipboard.writeText(studioOAuth.redirect_uri);
                            toast({ title: "Copied redirect URI" });
                          }}
                        >
                          <Copy className="h-3 w-3" />
                        </Button>
                      </div>
                    )}
                    {studioOAuth?.connected && <Badge>Google connected</Badge>}
                    <Button type="button" size="sm" className="gap-2" onClick={handleConnectLookerStudio} disabled={studioOAuthLoading}>
                      <ExternalLink className="h-3.5 w-3.5" />
                      {studioOAuthLoading ? "Opening…" : "Connect with Google (new tab)"}
                    </Button>
                    <Button type="button" variant="link" size="sm" className="h-auto p-0 text-xs" onClick={() => setShowStudioAdvanced((v) => !v)}>
                      {showStudioAdvanced ? "Hide" : "Advanced: paste refresh token"}
                    </Button>
                    {showStudioAdvanced && (
                      <Input
                        type="password"
                        placeholder="Refresh token"
                        value={credForm.looker_studio_refresh_token ?? ""}
                        onChange={(e) => setCredForm((p) => ({ ...p, looker_studio_refresh_token: e.target.value }))}
                      />
                    )}
                  </div>
                )}
                <Button size="sm" onClick={handleSaveDraft}>
                  Save
                </Button>
                <Button size="sm" variant="outline" onClick={() => setStep(2)}>
                  Next: Test
                </Button>
              </CardContent>
            </CollapsibleContent>
          </Card>
        </Collapsible>

        <Collapsible open={step === 2} onOpenChange={(o) => o && setStep(2)}>
          <Card className="mb-3">
            <CollapsibleTrigger asChild>
              <CardHeader className="cursor-pointer flex flex-row items-center justify-between pb-2">
                <CardTitle className="text-sm">2. Test connection</CardTitle>
                <ChevronRight className={cn("h-4 w-4", step === 2 && "rotate-90")} />
              </CardHeader>
            </CollapsibleTrigger>
            <CollapsibleContent>
              <CardContent className="space-y-3 pt-0">
                {testResult && (
                  <p className={cn("text-sm", testResult.status === "success" ? "text-emerald-600" : "text-destructive")}>
                    {testResult.message}
                  </p>
                )}
                <div className="flex gap-2">
                  <Button size="sm" onClick={handleTest} disabled={testLoading}>
                    {testLoading ? "Testing…" : "Test connection"}
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setStep(1)}>
                    Back
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setStep(3)} disabled={!canTest}>
                    Next: Dashboards
                  </Button>
                </div>
              </CardContent>
            </CollapsibleContent>
          </Card>
        </Collapsible>

        <Collapsible open={step === 3} onOpenChange={(o) => o && setStep(3)}>
          <Card className="mb-3">
            <CollapsibleTrigger asChild>
              <CardHeader className="cursor-pointer flex flex-row items-center justify-between pb-2">
                <CardTitle className="text-sm">3. Dashboard scope</CardTitle>
                <ChevronRight className={cn("h-4 w-4", step === 3 && "rotate-90")} />
              </CardHeader>
            </CollapsibleTrigger>
            <CollapsibleContent>
              <CardContent className="space-y-3 pt-0">
                <Button size="sm" onClick={fetchDashboards} disabled={dashboardsLoading || comingSoon}>
                  {dashboardsLoading ? "Loading…" : "Fetch dashboards"}
                </Button>
                {dashboardError && <p className="text-xs text-destructive">{dashboardError}</p>}
                <div className="rounded-md border min-h-[160px] p-3">
                  {dashboardsLoading ? (
                    <div className="flex flex-col items-center py-8 text-muted-foreground">
                      <RefreshCcw className="h-6 w-6 animate-spin mb-2" />
                      <p className="text-sm">Fetching dashboards…</p>
                    </div>
                  ) : dashboards.length === 0 ? (
                    <div className="flex flex-col items-center py-8 text-muted-foreground text-center">
                      <LayoutDashboard className="h-8 w-8 opacity-20 mb-2" />
                      <p className="text-sm">No dashboards loaded</p>
                    </div>
                  ) : (
                    <ScrollArea className="h-[220px]">
                      <div className="space-y-1">
                        {dashboards.map((d) => (
                          <label key={d.value} className="flex items-center gap-2 p-2 rounded border text-sm cursor-pointer hover:bg-muted/30">
                            <input
                              type="checkbox"
                              checked={isDashboardSelected(d)}
                              onChange={() =>
                                setAllowedDashboards((prev) => {
                                  const key = d.value;
                                  const norm = key.trim().toLowerCase();
                                  const has = prev.some(
                                    (x) => x.trim().toLowerCase() === norm || x.trim().toLowerCase() === (d.label || "").trim().toLowerCase()
                                  );
                                  if (has) {
                                    return prev.filter(
                                      (x) =>
                                        x.trim().toLowerCase() !== norm &&
                                        x.trim().toLowerCase() !== (d.label || "").trim().toLowerCase()
                                    );
                                  }
                                  return [...prev, key];
                                })
                              }
                            />
                            <span className="truncate">{d.label}</span>
                          </label>
                        ))}
                      </div>
                    </ScrollArea>
                  )}
                </div>
                <p className="text-xs text-muted-foreground">
                  {dashboards.length > 0
                    ? `Selected: ${allowedDashboards.length} of ${dashboards.length} dashboard${dashboards.length === 1 ? "" : "s"}`
                    : `Selected: ${allowedDashboards.length} (fetch dashboards to see full list)`}
                </p>
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" onClick={handleSaveScope}>
                    Save scope
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setStep(2)}>
                    Back
                  </Button>
                  <Button size="sm" onClick={() => setStep(4)}>
                    Next: Activate
                  </Button>
                </div>
              </CardContent>
            </CollapsibleContent>
          </Card>
        </Collapsible>

        <Collapsible open={step === 4} onOpenChange={(o) => o && setStep(4)}>
          <Card>
            <CollapsibleTrigger asChild>
              <CardHeader className="cursor-pointer flex flex-row items-center justify-between pb-2">
                <CardTitle className="text-sm">4. Save & activate</CardTitle>
                <ChevronRight className={cn("h-4 w-4", step === 4 && "rotate-90")} />
              </CardHeader>
            </CollapsibleTrigger>
            <CollapsibleContent>
              <CardContent className="space-y-3 pt-0">
                <p className="text-sm">
                  <strong>{connection.connection_name}</strong> — {BI_TOOL_LABELS[biTool]}
                </p>
                <div className="flex gap-2 flex-wrap">
                  <Button
                    size="sm"
                    disabled={connection.is_active}
                    onClick={async () => {
                      await activateConnection(biTool, connection.id);
                      onRefresh();
                      toast({ title: "BI connection activated" });
                    }}
                  >
                    Activate
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={!connection.is_active}
                    onClick={async () => {
                      await deactivateConnection(biTool, connection.id);
                      onRefresh();
                      toast({ title: "Deactivated" });
                    }}
                  >
                    Deactivate
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setStep(3)}>
                    Back
                  </Button>
                </div>
              </CardContent>
            </CollapsibleContent>
          </Card>
        </Collapsible>
      </ScrollArea>
    </div>
  );
}
