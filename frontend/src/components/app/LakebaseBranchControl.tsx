import * as React from "react";
import {
  GitBranch,
  Plus,
  ArrowUpRight,
  Trash2,
  CheckCircle2,
  AlertTriangle,
  ChevronDown,
  RefreshCcw,
  History,
  GitCompare,
} from "lucide-react";
import { toast } from "sonner";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ScrollArea } from "@/components/ui/scroll-area";
import { cn } from "@/lib/utils";
import { useLakebaseBranch } from "@/contexts/LakebaseBranchContext";
import {
  createLakebaseBranch,
  deleteLakebaseBranch,
  diffLakebaseBranch,
  getLakebaseAudit,
  promoteLakebaseBranch,
} from "@/lib/api-lakebase";

export function LakebaseBranchSwitcher() {
  const { activeBranch, setActiveBranch, branches, status, refreshBranches } = useLakebaseBranch();
  const [open, setOpen] = React.useState(false);
  const [forkOpen, setForkOpen] = React.useState(false);
  const [promoteOpen, setPromoteOpen] = React.useState(false);
  const [newBranchId, setNewBranchId] = React.useState("");
  const [ttlSeconds, setTtlSeconds] = React.useState("86400");
  const [busy, setBusy] = React.useState(false);

  const isProd = activeBranch === "production";
  const isOk = status?.status === "ok";

  const handleCreateBranch = async (e: React.FormEvent) => {
    e.preventDefault();
    const slug = newBranchId.trim().toLowerCase().replace(/[^a-z0-9-]+/g, "-");
    if (!slug) return;
    setBusy(true);
    try {
      await createLakebaseBranch({
        branch_id: slug,
        source_branch: "production",
        ttl_seconds: ttlSeconds === "none" ? null : Number(ttlSeconds),
      });
      toast.success(`Created Lakebase branch '${slug}' from production`);
      await refreshBranches();
      setActiveBranch(slug);
      setNewBranchId("");
      setForkOpen(false);
      setOpen(false);
    } catch (err: any) {
      toast.error(err?.message || "Failed to create Lakebase branch");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteBranch = async (branchId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    if (!window.confirm(`Delete Lakebase branch '${branchId}'?`)) return;
    try {
      await deleteLakebaseBranch(branchId);
      toast.success(`Deleted branch '${branchId}'`);
      if (activeBranch === branchId) {
        setActiveBranch("production");
      }
      await refreshBranches();
    } catch (err: any) {
      toast.error(err?.message || "Failed to delete branch");
    }
  };

  const fallbackBranches =
    branches.length > 0
      ? branches
      : [
          { name: "production", branch_id: "production", is_default: true, current_state: isOk ? "ACTIVE" : "READY" },
        ];

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            variant="outline"
            size="sm"
            className={cn(
              "h-8 rounded-full px-3 text-xs font-semibold gap-1.5 border transition-colors",
              isProd
                ? "bg-emerald-50/80 text-emerald-800 border-emerald-200 hover:bg-emerald-100/80"
                : "bg-amber-50/90 text-amber-900 border-amber-300 hover:bg-amber-100",
            )}
            title="Switch or fork Databricks Lakebase branch"
          >
            <GitBranch className={cn("h-3.5 w-3.5", isProd ? "text-emerald-600" : "text-amber-600")} />
            <span className="max-w-[110px] truncate">{activeBranch}</span>
            {status?.latency_ms != null && isOk && (
              <span className="hidden xl:inline text-[10px] opacity-70 font-normal">
                {Math.round(status.latency_ms)}ms
              </span>
            )}
            <ChevronDown className="h-3 w-3 opacity-60" />
          </Button>
        </PopoverTrigger>

        <PopoverContent align="end" className="w-80 p-0 rounded-2xl shadow-2xl border-slate-200/80">
          <div className="p-3 border-b bg-slate-50/80 flex items-center justify-between">
            <div>
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-600">
                Lakebase Branches
              </div>
              <div className="text-[11px] text-slate-500">
                {status?.project_id || "sentrixdq-control"} · {isOk ? "Connected" : status?.status || "Checking"}
              </div>
            </div>
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7 rounded-full"
              onClick={() => void refreshBranches()}
              title="Refresh branches"
            >
              <RefreshCcw className="h-3.5 w-3.5" />
            </Button>
          </div>

          <ScrollArea className="max-h-60 p-2">
            <div className="space-y-1">
              {fallbackBranches.map((b) => {
                const selected = b.branch_id === activeBranch;
                const protectedBranch = b.is_default || ["production", "main", "master"].includes(b.branch_id);
                return (
                  <div
                    key={b.branch_id}
                    role="button"
                    tabIndex={0}
                    onClick={() => {
                      setActiveBranch(b.branch_id);
                      setOpen(false);
                      toast.info(`Switched active Lakebase branch to '${b.branch_id}'`);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        setActiveBranch(b.branch_id);
                        setOpen(false);
                      }
                    }}
                    className={cn(
                      "flex items-center justify-between px-2.5 py-2 rounded-xl text-xs cursor-pointer transition-colors",
                      selected ? "bg-indigo-50 text-indigo-900 font-semibold" : "hover:bg-slate-100 text-slate-700",
                    )}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <GitBranch
                        className={cn(
                          "h-3.5 w-3.5 shrink-0",
                          protectedBranch ? "text-emerald-600" : "text-amber-600",
                        )}
                      />
                      <span className="truncate">{b.branch_id}</span>
                      {protectedBranch && (
                        <Badge variant="secondary" className="text-[9px] px-1.5 py-0">
                          Default
                        </Badge>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5">
                      {selected && <CheckCircle2 className="h-3.5 w-3.5 text-indigo-600" />}
                      {!protectedBranch && b.branch_id !== "testing" && (
                        <button
                          type="button"
                          onClick={(e) => void handleDeleteBranch(b.branch_id, e)}
                          className="p-1 text-slate-400 hover:text-rose-600 rounded"
                          title="Delete branch"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </ScrollArea>

          <div className="p-2.5 border-t bg-slate-50/60 flex items-center gap-2">
            <Button
              size="sm"
              className="flex-1 h-8 text-xs rounded-xl gap-1"
              onClick={() => {
                setOpen(false);
                setForkOpen(true);
              }}
            >
              <Plus className="h-3.5 w-3.5" />
              Fork Branch
            </Button>
            {!isProd && (
              <Button
                size="sm"
                variant="outline"
                className="flex-1 h-8 text-xs rounded-xl gap-1 border-amber-300 text-amber-900 hover:bg-amber-50"
                onClick={() => {
                  setOpen(false);
                  setPromoteOpen(true);
                }}
              >
                <GitCompare className="h-3.5 w-3.5" />
                Diff &amp; Promote
              </Button>
            )}
          </div>
        </PopoverContent>
      </Popover>

      {/* Fork New Lakebase Branch Dialog */}
      <Dialog open={forkOpen} onOpenChange={setForkOpen}>
        <DialogContent className="sm:max-w-md rounded-2xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <GitBranch className="h-4 w-4 text-indigo-600" />
              Fork Copy-on-Write Lakebase Branch
            </DialogTitle>
            <DialogDescription>
              Instantly create an isolated sandbox copy from <code>production</code> to test DQ rules and quality gates safely.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleCreateBranch} className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="new-branch-slug">Branch Name</Label>
              <Input
                id="new-branch-slug"
                placeholder="e.g. strict-iot-rules"
                value={newBranchId}
                onChange={(e) => setNewBranchId(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1.5">
              <Label>Auto-Expire (TTL)</Label>
              <Select value={ttlSeconds} onValueChange={setTtlSeconds}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="3600">1 hour</SelectItem>
                  <SelectItem value="86400">24 hours (Recommended)</SelectItem>
                  <SelectItem value="604800">7 days</SelectItem>
                  <SelectItem value="none">No expiration</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setForkOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={busy}>
                {busy ? "Creating..." : "Create Sandbox Branch"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <PromoteBranchDialog open={promoteOpen} onOpenChange={setPromoteOpen} />
    </>
  );
}

export function LakebaseSandboxBanner() {
  const { activeBranch, setActiveBranch } = useLakebaseBranch();
  const [promoteOpen, setPromoteOpen] = React.useState(false);

  if (activeBranch === "production") return null;

  return (
    <>
      <div className="bg-amber-50 border-b border-amber-200 px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-950">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
          <span>
            <strong>Sandbox Branch ({activeBranch})</strong> — Rule &amp; quality gate changes are isolated from{" "}
            <code>production</code>.
          </span>
        </div>
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="outline"
            className="h-7 text-xs bg-white border-amber-300 hover:bg-amber-100 gap-1"
            onClick={() => setPromoteOpen(true)}
          >
            <GitCompare className="h-3.5 w-3.5" />
            Compare &amp; Promote
          </Button>
          <Button
            size="sm"
            variant="ghost"
            className="h-7 text-xs text-amber-900 hover:bg-amber-100"
            onClick={() => setActiveBranch("production")}
          >
            Switch to production
          </Button>
        </div>
      </div>

      <PromoteBranchDialog open={promoteOpen} onOpenChange={setPromoteOpen} />
    </>
  );
}

export function LakebaseBranchManagerCard() {
  const { activeBranch, setActiveBranch, branches, status, refreshBranches } = useLakebaseBranch();
  const [promoteOpen, setPromoteOpen] = React.useState(false);

  const auditQuery = useQuery({
    queryKey: ["lakebase-audit-card"],
    queryFn: () => getLakebaseAudit(8),
    retry: false,
  });

  const isOk = status?.status === "ok";

  return (
    <div className="rounded-2xl border bg-white p-4 shadow-sm space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="h-9 w-9 rounded-xl bg-indigo-50 border border-indigo-100 flex items-center justify-center">
            <GitBranch className="h-4.5 w-4.5 text-indigo-600" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-slate-800">Databricks Lakebase Branching</h3>
            <p className="text-xs text-slate-500">
              {status?.project_id || "sentrixdq-control"} · {status?.database || "databricks_postgres"} ·{" "}
              {isOk ? (
                <span className="text-emerald-700 font-semibold">
                  Connected ({status?.latency_ms != null ? `${Math.round(status.latency_ms)} ms` : "ok"})
                </span>
              ) : (
                <span className="text-amber-700 font-semibold">{status?.status || "checking"}</span>
              )}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" className="h-8 text-xs rounded-full gap-1" onClick={() => void refreshBranches()}>
            <RefreshCcw className="h-3.5 w-3.5" />
            Refresh
          </Button>
          {activeBranch !== "production" && (
            <Button size="sm" className="h-8 text-xs rounded-full gap-1" onClick={() => setPromoteOpen(true)}>
              <GitCompare className="h-3.5 w-3.5" />
              Diff &amp; Promote
            </Button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="rounded-xl border bg-slate-50/70 p-3 space-y-2">
          <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
            Active Branches ({branches.length || 1})
          </div>
          <div className="space-y-1.5">
            {(branches.length > 0
              ? branches
              : [{ name: "production", branch_id: "production", is_default: true, current_state: isOk ? "ACTIVE" : "READY" }]
            ).map((b) => {
              const selected = b.branch_id === activeBranch;
              return (
                <div
                  key={b.branch_id}
                  onClick={() => {
                    setActiveBranch(b.branch_id);
                    toast.info(`Switched active branch to '${b.branch_id}'`);
                  }}
                  className={cn(
                    "flex items-center justify-between px-3 py-2 rounded-lg text-xs cursor-pointer border transition-colors",
                    selected ? "bg-white border-indigo-300 font-semibold text-indigo-950" : "bg-white/60 hover:bg-white border-slate-200/70",
                  )}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <GitBranch className={cn("h-3.5 w-3.5", b.branch_id === "production" ? "text-emerald-600" : "text-amber-600")} />
                    <span className="truncate">{b.branch_id}</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {b.current_state && (
                      <Badge variant="secondary" className="text-[9px]">
                        {b.current_state}
                      </Badge>
                    )}
                    {selected && <Badge className="text-[9px]">Active</Badge>}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="rounded-xl border bg-slate-50/70 p-3 space-y-2">
          <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
            Recent Branch Audit Log
          </div>
          <div className="space-y-1.5 max-h-40 overflow-y-auto text-xs">
            {(auditQuery.data?.items ?? []).length === 0 ? (
              <div className="text-muted-foreground py-3 text-center">No branch events recorded yet.</div>
            ) : (
              auditQuery.data!.items.map((a) => (
                <div key={a.audit_id} className="flex items-center justify-between gap-2 bg-white rounded-lg px-2.5 py-1.5 border border-slate-200/60">
                  <span className="truncate">
                    <strong>{a.action}</strong> ({a.source_branch} → {a.target_branch})
                  </span>
                  <span className="text-[10px] text-slate-400 shrink-0">{a.actor}</span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      <PromoteBranchDialog open={promoteOpen} onOpenChange={setPromoteOpen} />
    </div>
  );
}

function PromoteBranchDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
}) {
  const { activeBranch, setActiveBranch, refreshBranches } = useLakebaseBranch();
  const [promoting, setPromoting] = React.useState(false);

  const diffQuery = useQuery({
    queryKey: ["lakebase-diff", activeBranch],
    queryFn: () => diffLakebaseBranch(activeBranch, "production"),
    enabled: open && activeBranch !== "production",
    retry: false,
  });

  const auditQuery = useQuery({
    queryKey: ["lakebase-audit"],
    queryFn: () => getLakebaseAudit(10),
    enabled: open,
    retry: false,
  });

  const handlePromote = async () => {
    setPromoting(true);
    try {
      const res = await promoteLakebaseBranch(activeBranch, "production");
      toast.success(
        `Promoted '${activeBranch}' -> production (${res.promoted_tables} tables, ${res.promoted_actions} policies)`,
      );
      setActiveBranch("production");
      await refreshBranches();
      onOpenChange(false);
    } catch (err: any) {
      toast.error(err?.message || "Failed to promote branch");
    } finally {
      setPromoting(false);
    }
  };

  const diff = diffQuery.data;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl rounded-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <GitCompare className="h-4 w-4 text-indigo-600" />
            Branch Diff &amp; Promote: <code>{activeBranch}</code> → <code>production</code>
          </DialogTitle>
          <DialogDescription>
            Review rule and policy differences before promoting validated changes into production.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {diffQuery.isLoading ? (
            <div className="text-xs text-muted-foreground py-4">Calculating branch diff...</div>
          ) : diffQuery.isError ? (
            <div className="text-xs text-rose-600 bg-rose-50 border border-rose-200 rounded-xl p-3">
              Could not compute diff: {(diffQuery.error as Error)?.message}
            </div>
          ) : !diff?.has_changes ? (
            <div className="text-xs text-slate-600 bg-slate-50 border rounded-xl p-4">
              No rule or gate differences detected yet between <code>{activeBranch}</code> and <code>production</code>.
              Modify or add a rule/gate on this branch first, then review here.
            </div>
          ) : (
            <ScrollArea className="max-h-56 pr-2">
              <div className="space-y-2">
                {diff.table_diffs.map((td) => (
                  <div key={`${td.datasource}:${td.table_name}`} className="border rounded-xl p-3 text-xs space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold">{td.table_name}</span>
                      <Badge variant="outline">{td.change_type}</Badge>
                    </div>
                    <div className="text-muted-foreground">
                      +{td.added_rules.length} added · ~{td.modified_rules.length} modified · -{td.removed_rules.length} removed
                    </div>
                  </div>
                ))}
                {diff.action_diffs.map((ad) => (
                  <div key={ad.action_id} className="border rounded-xl p-3 text-xs flex items-center justify-between">
                    <span>Gate / Alert: <strong>{ad.name || ad.action_id}</strong></span>
                    <Badge variant="outline">{ad.change_type}</Badge>
                  </div>
                ))}
              </div>
            </ScrollArea>
          )}

          <div className="border-t pt-3">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700 mb-2">
              <History className="h-3.5 w-3.5 text-slate-500" />
              Recent Branch Audit Log
            </div>
            <ScrollArea className="max-h-28">
              <div className="space-y-1 text-[11px] text-slate-600">
                {(auditQuery.data?.items ?? []).length === 0 ? (
                  <div className="text-muted-foreground">No branch audit entries yet.</div>
                ) : (
                  auditQuery.data!.items.map((a) => (
                    <div key={a.audit_id} className="flex items-center justify-between gap-2 py-1 border-b last:border-b-0">
                      <span className="truncate">
                        <strong>{a.action}</strong> ({a.source_branch} → {a.target_branch}) by {a.actor}
                      </span>
                      <span className="text-[10px] text-slate-400 shrink-0">{a.created_at?.slice(0, 19)}</span>
                    </div>
                  ))
                )}
              </div>
            </ScrollArea>
          </div>
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Close
          </Button>
          <Button
            type="button"
            disabled={promoting || !diff?.has_changes}
            onClick={() => void handlePromote()}
            className="gap-1.5"
          >
            <ArrowUpRight className="h-3.5 w-3.5" />
            {promoting ? "Promoting..." : "Promote to Production"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
