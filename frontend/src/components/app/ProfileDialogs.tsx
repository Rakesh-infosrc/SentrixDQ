import * as React from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Copy,
  Database,
  ExternalLink,
  RefreshCw,
  RotateCcw,
  Server,
  Settings,
  ShieldCheck,
  Sparkles,
  Trash2,
  User as UserIcon,
} from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { apiGet } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { useConnectionContext } from "@/contexts/ConnectionContext";
import { toast } from "@/hooks/use-toast";

const SETTINGS_STORAGE_KEY = "sentrixdq_personal_settings_v1";

export interface PersonalSettings {
  defaultLandingPage: "/dashboard" | "/tables" | "/integrations" | "/alerts";
  autoRefreshIntervalSec: number;
  failedSampleLimit: number;
  compactDensity: boolean;
  showInlineSqlPreview: boolean;
  toastNotifications: boolean;
}

const DEFAULT_SETTINGS: PersonalSettings = {
  defaultLandingPage: "/dashboard",
  autoRefreshIntervalSec: 60,
  failedSampleLimit: 50,
  compactDensity: false,
  showInlineSqlPreview: true,
  toastNotifications: true,
};

export function loadPersonalSettings(): PersonalSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (!raw) return DEFAULT_SETTINGS;
    return { ...DEFAULT_SETTINGS, ...JSON.parse(raw) };
  } catch {
    return DEFAULT_SETTINGS;
  }
}

interface WorkspaceConfigResponse {
  native?: boolean;
  connection_id?: string;
  workspace_host?: string;
  warehouse_http_path?: string;
  unity_catalogs?: string[];
  default_catalog?: string;
  authenticated?: boolean;
  user_hint?: {
    username?: string;
    email?: string;
    name?: string;
  };
  connection?: {
    connection_name?: string;
    test_status?: string;
    last_tested_at?: string;
  };
}

export function WorkspaceProfileDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const navigate = useNavigate();
  const { user, isWorkspaceNative } = useAuth();
  const { connections, refreshConnections } = useConnectionContext();
  const [refreshing, setRefreshing] = React.useState(false);

  const workspaceQuery = useQuery({
    queryKey: ["workspace_profile_dialog"],
    queryFn: () => apiGet<WorkspaceConfigResponse>("/workspace/config", 12_000),
    enabled: open,
    staleTime: 30_000,
  });

  const ws = workspaceQuery.data;
  const displayName =
    ws?.user_hint?.name || ws?.user_hint?.username || user?.username || "Workspace User";
  const displayEmail = ws?.user_hint?.email || ws?.user_hint?.username || "—";
  const catalogs = ws?.unity_catalogs ?? [];

  const handleCopy = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast({ title: `${label} copied`, description: text });
    } catch {
      toast({ title: "Copy failed", variant: "destructive" });
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await Promise.all([workspaceQuery.refetch(), refreshConnections("databricks")]);
      toast({ title: "Workspace profile refreshed" });
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="w-[calc(100vw-2rem)] sm:max-w-lg rounded-2xl overflow-hidden">
        <DialogHeader className="min-w-0 pr-6">
          <DialogTitle className="flex items-center gap-2 text-lg">
            <ShieldCheck className="h-5 w-5 text-sky-600 shrink-0" />
            Workspace Profile
          </DialogTitle>
          <DialogDescription>
            Active Databricks identity, SQL warehouse runtime, and Unity Catalog scope.
          </DialogDescription>
        </DialogHeader>

        <div className="min-w-0 space-y-4 text-sm">
          {/* Identity Summary */}
          <div className="min-w-0 rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2 min-w-0">
              <div className="flex items-center gap-2 min-w-0 flex-1">
                <UserIcon className="h-4 w-4 text-indigo-600 shrink-0" />
                <span className="font-semibold text-slate-900 truncate">{displayName}</span>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                <Badge variant="secondary" className="text-[10px] uppercase">
                  {user?.role || "USER"}
                </Badge>
                <Badge
                  className={
                    isWorkspaceNative || ws?.native
                      ? "bg-emerald-100 text-emerald-700 hover:bg-emerald-100 text-[10px]"
                      : "bg-slate-100 text-slate-700 hover:bg-slate-100 text-[10px]"
                  }
                >
                  {isWorkspaceNative || ws?.native ? "OBO Workspace Auth" : "Standard Auth"}
                </Badge>
              </div>
            </div>
            <div className="text-xs text-slate-500 truncate">
              Workspace email: <span className="font-medium text-slate-700">{displayEmail}</span>
            </div>
          </div>

          {/* Connection & Warehouse */}
          <div className="min-w-0 space-y-2.5">
            <div className="flex items-center justify-between gap-4 text-xs min-w-0">
              <span className="text-slate-500 flex items-center gap-1.5 shrink-0">
                <Server className="h-3.5 w-3.5 text-amber-500 shrink-0" />
                Workspace Host
              </span>
              {ws?.workspace_host ? (
                <button
                  type="button"
                  onClick={() => handleCopy(ws.workspace_host!, "Workspace host")}
                  className="inline-flex items-center justify-end gap-1.5 font-mono text-[11px] text-slate-800 hover:text-sky-600 min-w-0 flex-1"
                  title="Copy workspace host"
                >
                  <span className="truncate">{ws.workspace_host}</span>
                  <Copy className="h-3 w-3 shrink-0" />
                </button>
              ) : (
                <span className="text-slate-400">Not configured</span>
              )}
            </div>

            <div className="flex items-center justify-between gap-4 text-xs min-w-0">
              <span className="text-slate-500 shrink-0">SQL Warehouse Path</span>
              {ws?.warehouse_http_path ? (
                <button
                  type="button"
                  onClick={() => handleCopy(ws.warehouse_http_path!, "Warehouse HTTP path")}
                  className="inline-flex items-center justify-end gap-1.5 font-mono text-[11px] text-slate-800 hover:text-sky-600 min-w-0 flex-1"
                  title="Copy HTTP path"
                >
                  <span className="truncate">{ws.warehouse_http_path}</span>
                  <Copy className="h-3 w-3 shrink-0" />
                </button>
              ) : (
                <span className="text-slate-400">—</span>
              )}
            </div>

            <div className="flex items-center justify-between gap-4 text-xs min-w-0">
              <span className="text-slate-500 flex items-center gap-1.5 shrink-0">
                <Database className="h-3.5 w-3.5 text-green-600 shrink-0" />
                Control Catalog
              </span>
              <span className="font-mono text-[11px] font-semibold text-slate-800 truncate">
                {ws?.default_catalog || "dq_bootstrap"}
              </span>
            </div>

            <div className="flex items-center justify-between gap-4 text-xs min-w-0">
              <span className="text-slate-500 shrink-0">Configured Connections</span>
              <span className="inline-flex items-center gap-1 font-medium text-slate-800 shrink-0">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                {connections.length} active
              </span>
            </div>
          </div>

          <Separator />

          {/* Detected Catalogs */}
          <div className="min-w-0 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-700">
                Accessible Unity Catalogs ({catalogs.length})
              </span>
              <Button
                variant="ghost"
                size="sm"
                className="h-7 px-2 text-xs gap-1 shrink-0"
                onClick={handleRefresh}
                disabled={refreshing || workspaceQuery.isFetching}
              >
                <RefreshCw className={`h-3 w-3 ${refreshing ? "animate-spin" : ""}`} />
                Refresh
              </Button>
            </div>
            {workspaceQuery.isLoading ? (
              <div className="text-xs text-slate-400 py-1">Loading workspace catalogs...</div>
            ) : catalogs.length > 0 ? (
              <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto pr-1 min-w-0">
                {catalogs.map((cat) => (
                  <Badge
                    key={cat}
                    variant="outline"
                    className="text-[11px] font-mono bg-white max-w-full truncate"
                    title={cat}
                  >
                    {cat}
                  </Badge>
                ))}
              </div>
            ) : (
              <div className="text-xs text-slate-400">
                No Unity Catalogs detected yet. Open Integrations to verify connection.
              </div>
            )}
          </div>
        </div>

        <DialogFooter className="gap-2 sm:justify-between pt-1">
          <Button
            variant="outline"
            size="sm"
            className="gap-1.5"
            onClick={() => {
              onOpenChange(false);
              navigate("/integrations");
            }}
          >
            <ExternalLink className="h-3.5 w-3.5" />
            Manage Integrations
          </Button>
          <Button size="sm" onClick={() => onOpenChange(false)}>
            Done
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function PersonalSettingsDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const [settings, setSettings] = React.useState<PersonalSettings>(() => loadPersonalSettings());

  React.useEffect(() => {
    if (open) {
      setSettings(loadPersonalSettings());
    }
  }, [open]);

  const handleSave = () => {
    try {
      localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(settings));
      toast({
        title: "Personal settings saved",
        description: "Your preferences have been updated for this workspace.",
      });
      onOpenChange(false);
    } catch {
      toast({ title: "Failed to save settings", variant: "destructive" });
    }
  };

  const handleClearCache = async () => {
    queryClient.clear();
    await queryClient.invalidateQueries();
    toast({
      title: "Local query cache cleared",
      description: "Fresh metadata and metrics will be fetched from Databricks.",
    });
  };

  const handleResetDefaults = () => {
    setSettings(DEFAULT_SETTINGS);
    localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(DEFAULT_SETTINGS));
    toast({ title: "Settings reset to defaults" });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md rounded-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-lg">
            <Settings className="h-5 w-5 text-indigo-600" />
            Personal Settings
          </DialogTitle>
          <DialogDescription>
            Customize your SentrixDQ workspace behavior and manage local browser cache.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4 py-1 text-sm">
          <div className="grid grid-cols-2 items-center gap-3">
            <Label htmlFor="pref-landing" className="text-xs font-medium text-slate-700">
              Default Landing Page
            </Label>
            <Select
              value={settings.defaultLandingPage}
              onValueChange={(v) =>
                setSettings((s) => ({
                  ...s,
                  defaultLandingPage: v as PersonalSettings["defaultLandingPage"],
                }))
              }
            >
              <SelectTrigger id="pref-landing" className="h-8 text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="/dashboard">Dashboard</SelectItem>
                <SelectItem value="/tables">Asset Catalog</SelectItem>
                <SelectItem value="/alerts">Alerts &amp; Gates</SelectItem>
                <SelectItem value="/integrations">Integrations</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="grid grid-cols-2 items-center gap-3">
            <Label htmlFor="pref-refresh" className="text-xs font-medium text-slate-700">
              Auto-Refresh Interval
            </Label>
            <Select
              value={String(settings.autoRefreshIntervalSec)}
              onValueChange={(v) =>
                setSettings((s) => ({ ...s, autoRefreshIntervalSec: Number(v) }))
              }
            >
              <SelectTrigger id="pref-refresh" className="h-8 text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="0">Manual only</SelectItem>
                <SelectItem value="30">Every 30 seconds</SelectItem>
                <SelectItem value="60">Every 1 minute</SelectItem>
                <SelectItem value="300">Every 5 minutes</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="grid grid-cols-2 items-center gap-3">
            <Label htmlFor="pref-rows" className="text-xs font-medium text-slate-700">
              Failed Sample Limit
            </Label>
            <Select
              value={String(settings.failedSampleLimit)}
              onValueChange={(v) =>
                setSettings((s) => ({ ...s, failedSampleLimit: Number(v) }))
              }
            >
              <SelectTrigger id="pref-rows" className="h-8 text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="25">25 rows</SelectItem>
                <SelectItem value="50">50 rows</SelectItem>
                <SelectItem value="100">100 rows</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <Separator />

          <div className="flex items-center justify-between">
            <div className="space-y-0.5">
              <Label className="text-xs font-medium text-slate-700">Inline SQL Preview</Label>
              <p className="text-[11px] text-slate-400">Show compiled SQL inside rule details</p>
            </div>
            <Switch
              checked={settings.showInlineSqlPreview}
              onCheckedChange={(checked) =>
                setSettings((s) => ({ ...s, showInlineSqlPreview: checked }))
              }
            />
          </div>

          <div className="flex items-center justify-between">
            <div className="space-y-0.5">
              <Label className="text-xs font-medium text-slate-700">Action Notifications</Label>
              <p className="text-[11px] text-slate-400">Show toast alerts for rule &amp; sync actions</p>
            </div>
            <Switch
              checked={settings.toastNotifications}
              onCheckedChange={(checked) =>
                setSettings((s) => ({ ...s, toastNotifications: checked }))
              }
            />
          </div>

          <Separator />

          <div className="flex items-center justify-between gap-2 pt-1">
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 text-xs gap-1.5"
              onClick={handleClearCache}
            >
              <Trash2 className="h-3.5 w-3.5 text-rose-500" />
              Clear Query Cache
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-8 text-xs gap-1.5 text-slate-500"
              onClick={handleResetDefaults}
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset Defaults
            </Button>
          </div>
        </div>

        <DialogFooter className="gap-2">
          <Button variant="outline" size="sm" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button size="sm" className="gap-1.5" onClick={handleSave}>
            <Sparkles className="h-3.5 w-3.5" />
            Save Settings
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
