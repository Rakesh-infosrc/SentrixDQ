import * as React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { LakebaseBranchManagerCard } from "@/components/app/LakebaseBranchControl";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { toast } from "@/hooks/use-toast";
import { apiDelete, apiGet, apiPatchJson, apiPostJson } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import {
  CheckCircle2,
  History,
  KeyRound,
  Lock,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Users,
  XCircle,
} from "lucide-react";

type AdminUserItem = {
  user_id: string;
  username: string;
  email: string;
  name: string;
  role: "SUPER_ADMIN" | "ADMIN" | "USER";
  is_active: boolean;
  allowed_datasources: string[];
  allowed_connections: string[];
  allowed_tables: string[];
};

type AccessRequestItem = {
  request_id: string;
  user_id: string;
  username: string;
  requested_scope: {
    datasource?: string;
    connection_id?: string | null;
    catalog?: string | null;
    schema?: string | null;
    table?: string | null;
  };
  status: string;
  reason?: string | null;
  created_at: string;
  reviewed_by?: string | null;
};

type AccessReviewGrant = {
  grant: {
    grant_id: string;
    user_id: string;
    granted_by: string;
    scope: Record<string, unknown>;
    expires_at?: string | null;
    is_active: boolean;
  };
  user: { username: string; user_id: string };
};

type AuditLogItem = {
  audit_id?: string;
  username: string;
  action: string;
  object_type: string;
  object_id: string;
  details: string;
  timestamp: string;
};

export default function GovernanceAccess() {
  const { user, isSuperAdmin } = useAuth();
  const isAdminOrAbove = user?.role === "SUPER_ADMIN" || user?.role === "ADMIN" || isSuperAdmin;

  // Request access state
  const [reqConn, setReqConn] = React.useState("workspace-native");
  const [reqTable, setReqTable] = React.useState("");
  const [reqReason, setReqReason] = React.useState("");
  const [reqDays, setReqDays] = React.useState(7);

  // Create user state
  const [newUsername, setNewUsername] = React.useState("");
  const [newEmail, setNewEmail] = React.useState("");
  const [newName, setNewName] = React.useState("");
  const [newPassword, setNewPassword] = React.useState("");
  const [newRole, setNewRole] = React.useState<"USER" | "ADMIN" | "SUPER_ADMIN">("USER");
  const [newConnScope, setNewConnScope] = React.useState("workspace-native");
  const [newTableScope, setNewTableScope] = React.useState("*");
  const [auditSearch, setAuditSearch] = React.useState("");

  const explainQuery = useQuery({
    queryKey: ["rbac_explain_access"],
    queryFn: () =>
      apiGet<{
        username: string;
        role: string;
        direct_scopes: { connections: string[]; tables: string[]; dashboards: string[] };
        team_scopes: Array<{ team_name: string; connections: string[]; tables: string[] }>;
        granted_scopes: Array<{ grant_id: string; granted_by: string; scope: Record<string, unknown>; expires_at?: string }>;
      }>("/access/explain"),
  });

  const myRequestsQuery = useQuery({
    queryKey: ["rbac_my_requests"],
    queryFn: () => apiGet<AccessRequestItem[]>("/access/my-requests"),
  });

  const usersQuery = useQuery({
    queryKey: ["rbac_admin_users"],
    queryFn: () => apiGet<AdminUserItem[]>("/admin/users"),
    enabled: isAdminOrAbove,
  });

  const pendingRequestsQuery = useQuery({
    queryKey: ["rbac_pending_requests"],
    queryFn: () => apiGet<AccessRequestItem[]>("/access/requests?status=PENDING"),
    enabled: isAdminOrAbove,
  });

  const reviewsQuery = useQuery({
    queryKey: ["rbac_access_reviews"],
    queryFn: () => apiGet<AccessReviewGrant[]>("/access/reviews"),
    enabled: isAdminOrAbove,
  });

  const auditLogsQuery = useQuery({
    queryKey: ["rbac_admin_audit_logs"],
    queryFn: () => apiGet<{ items: AuditLogItem[]; count: number }>("/admin/audit-logs?limit=100"),
    enabled: isAdminOrAbove,
  });

  const requestMut = useMutation({
    mutationFn: () =>
      apiPostJson<AccessRequestItem>("/access/request", {
        requested_scope: {
          datasource: "databricks",
          connection_id: reqConn.trim() || "workspace-native",
          table: reqTable.trim() || "*",
        },
        reason: reqReason.trim() || undefined,
        duration_days: Number(reqDays) || 7,
      }),
    onSuccess: () => {
      setReqTable("");
      setReqReason("");
      void myRequestsQuery.refetch();
      void pendingRequestsQuery.refetch();
      toast({ title: "Access request submitted" });
    },
    onError: (e: unknown) => toast({ title: "Request failed", description: String(e), variant: "destructive" }),
  });

  const createUserMut = useMutation({
    mutationFn: () =>
      apiPostJson<AdminUserItem>("/admin/users", {
        username: newUsername.trim(),
        email: newEmail.trim(),
        name: newName.trim() || newUsername.trim(),
        password: newPassword,
        role: newRole,
        allowed_datasources: ["databricks"],
        allowed_connections: newConnScope.split(",").map((s) => s.trim()).filter(Boolean),
        allowed_tables: newTableScope.split(",").map((s) => s.trim()).filter(Boolean),
        allowed_dashboards: ["*"],
      }),
    onSuccess: (u) => {
      setNewUsername("");
      setNewEmail("");
      setNewName("");
      setNewPassword("");
      void usersQuery.refetch();
      void auditLogsQuery.refetch();
      toast({ title: "User created", description: `${u.username} (${u.role})` });
    },
    onError: (e: unknown) => toast({ title: "User creation failed", description: String(e), variant: "destructive" }),
  });

  const updateUserMut = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: Record<string, unknown> }) =>
      apiPatchJson<AdminUserItem>(`/admin/users/${id}`, payload),
    onSuccess: () => {
      void usersQuery.refetch();
      void auditLogsQuery.refetch();
      toast({ title: "User permissions updated" });
    },
    onError: (e: unknown) => toast({ title: "Update failed", description: String(e), variant: "destructive" }),
  });

  const reviewMut = useMutation({
    mutationFn: ({ id, status }: { id: string; status: "APPROVED" | "REJECTED" }) =>
      apiPostJson(`/access/requests/${id}/review`, { status }),
    onSuccess: () => {
      void pendingRequestsQuery.refetch();
      void reviewsQuery.refetch();
      void auditLogsQuery.refetch();
      toast({ title: "Access review saved" });
    },
    onError: (e: unknown) => toast({ title: "Review failed", description: String(e), variant: "destructive" }),
  });

  const revokeMut = useMutation({
    mutationFn: (grantIds: string[]) => apiPostJson("/access/reviews/revoke", grantIds),
    onSuccess: () => {
      void reviewsQuery.refetch();
      void explainQuery.refetch();
      void auditLogsQuery.refetch();
      toast({ title: "Grant revoked" });
    },
    onError: (e: unknown) => toast({ title: "Revoke failed", description: String(e), variant: "destructive" }),
  });

  const filteredAudit = React.useMemo(() => {
    const items = auditLogsQuery.data?.items ?? [];
    const q = auditSearch.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (i) =>
        i.action.toLowerCase().includes(q) ||
        i.username.toLowerCase().includes(q) ||
        i.object_type.toLowerCase().includes(q) ||
        i.object_id.toLowerCase().includes(q),
    );
  }, [auditLogsQuery.data, auditSearch]);

  return (
    <main className="container max-w-6xl py-6 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight flex items-center gap-2.5">
            <ShieldCheck className="h-7 w-7 text-indigo-600" />
            <span>Governance, RBAC &amp; Audit</span>
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Manage user roles, catalog and connection scopes, just-in-time access reviews, and security audit logs.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          className="rounded-full px-4 gap-2"
          onClick={() => {
            void explainQuery.refetch();
            void myRequestsQuery.refetch();
            if (isAdminOrAbove) {
              void usersQuery.refetch();
              void pendingRequestsQuery.refetch();
              void reviewsQuery.refetch();
              void auditLogsQuery.refetch();
            }
          }}
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </Button>
      </div>

      <Tabs defaultValue={isAdminOrAbove ? "users" : "access"} className="space-y-4">
        <TabsList className="bg-slate-100/90 p-1 rounded-full border border-slate-200/70">
          {isAdminOrAbove && (
            <TabsTrigger value="users" className="rounded-full px-4 text-xs font-semibold data-[state=active]:bg-slate-900 data-[state=active]:text-white">
              Users &amp; Roles
            </TabsTrigger>
          )}
          {isAdminOrAbove && (
            <TabsTrigger value="reviews" className="rounded-full px-4 text-xs font-semibold data-[state=active]:bg-slate-900 data-[state=active]:text-white">
              Access Reviews ({(pendingRequestsQuery.data ?? []).length})
            </TabsTrigger>
          )}
          <TabsTrigger value="access" className="rounded-full px-4 text-xs font-semibold data-[state=active]:bg-slate-900 data-[state=active]:text-white">
            My Effective Access
          </TabsTrigger>
          {isAdminOrAbove && (
            <TabsTrigger value="audit" className="rounded-full px-4 text-xs font-semibold data-[state=active]:bg-slate-900 data-[state=active]:text-white">
              Audit Logs
            </TabsTrigger>
          )}
        </TabsList>

        {isAdminOrAbove && (
          <TabsContent value="users" className="space-y-5">
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm flex items-center gap-2">
                  <Plus className="h-4 w-4 text-indigo-600" />
                  Create User &amp; Assign Scope
                </CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-1 md:grid-cols-4 gap-3">
                <div>
                  <Label className="text-xs">Username *</Label>
                  <Input value={newUsername} onChange={(e) => setNewUsername(e.target.value)} className="mt-1 h-8 text-xs" />
                </div>
                <div>
                  <Label className="text-xs">Email *</Label>
                  <Input value={newEmail} onChange={(e) => setNewEmail(e.target.value)} className="mt-1 h-8 text-xs" />
                </div>
                <div>
                  <Label className="text-xs">Full Name</Label>
                  <Input value={newName} onChange={(e) => setNewName(e.target.value)} className="mt-1 h-8 text-xs" />
                </div>
                <div>
                  <Label className="text-xs">Temporary Password *</Label>
                  <Input type="password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} className="mt-1 h-8 text-xs" />
                </div>
                <div>
                  <Label className="text-xs">Role</Label>
                  <Select value={newRole} onValueChange={(v) => setNewRole(v as "USER" | "ADMIN" | "SUPER_ADMIN")}>
                    <SelectTrigger className="mt-1 h-8 text-xs"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="USER">USER (Scoped Reader/Operator)</SelectItem>
                      {isSuperAdmin && <SelectItem value="ADMIN">ADMIN (Tenant Admin)</SelectItem>}
                      {isSuperAdmin && <SelectItem value="SUPER_ADMIN">SUPER_ADMIN</SelectItem>}
                    </SelectContent>
                  </Select>
                </div>
                <div>
                  <Label className="text-xs">Allowed Connections</Label>
                  <Input value={newConnScope} onChange={(e) => setNewConnScope(e.target.value)} className="mt-1 h-8 text-xs font-mono" />
                </div>
                <div>
                  <Label className="text-xs">Allowed Tables (pattern)</Label>
                  <Input value={newTableScope} onChange={(e) => setNewTableScope(e.target.value)} placeholder="wbd_catalog.*" className="mt-1 h-8 text-xs font-mono" />
                </div>
                <div className="flex items-end">
                  <Button
                    size="sm"
                    className="h-8 rounded-full px-4 text-xs w-full"
                    disabled={!newUsername.trim() || !newEmail.trim() || newPassword.length < 6 || createUserMut.isPending}
                    onClick={() => createUserMut.mutate()}
                  >
                    Create User
                  </Button>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm flex items-center gap-2">
                  <Users className="h-4 w-4 text-sky-600" />
                  Managed Users ({(usersQuery.data ?? []).length})
                </CardTitle>
              </CardHeader>
              <CardContent className="p-0">
                <div className="divide-y">
                  {(usersQuery.data ?? []).map((u) => (
                    <div key={u.user_id} className="p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs">
                      <div className="space-y-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-slate-900">{u.username}</span>
                          <Badge variant="outline" className="text-[10px]">{u.role}</Badge>
                          <Badge variant={u.is_active ? "secondary" : "destructive"} className="text-[10px]">
                            {u.is_active ? "Active" : "Disabled"}
                          </Badge>
                        </div>
                        <div className="text-[11px] text-muted-foreground font-mono truncate">
                          Connections: {(u.allowed_connections || []).join(", ") || "none"} · Tables: {(u.allowed_tables || []).join(", ") || "none"}
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        {isSuperAdmin && (
                          <Select
                            value={u.role}
                            onValueChange={(val) => updateUserMut.mutate({ id: u.user_id, payload: { role: val } })}
                          >
                            <SelectTrigger className="h-7 w-32 text-[11px]"><SelectValue /></SelectTrigger>
                            <SelectContent>
                              <SelectItem value="USER">USER</SelectItem>
                              <SelectItem value="ADMIN">ADMIN</SelectItem>
                              <SelectItem value="SUPER_ADMIN">SUPER_ADMIN</SelectItem>
                            </SelectContent>
                          </Select>
                        )}
                        <Switch
                          checked={u.is_active}
                          disabled={u.user_id === user?.userId}
                          onCheckedChange={(checked) => updateUserMut.mutate({ id: u.user_id, payload: { is_active: checked } })}
                        />
                        {isSuperAdmin && u.user_id !== user?.userId && (
                          <Button
                            size="icon"
                            variant="ghost"
                            className="h-7 w-7 text-destructive"
                            onClick={async () => {
                              await apiDelete(`/admin/users/${u.user_id}`);
                              void usersQuery.refetch();
                            }}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        )}
                      </div>
                    </div>
                  ))}
                  {(usersQuery.data ?? []).length === 0 && (
                    <div className="p-6 text-center text-xs text-muted-foreground">No managed user records found yet.</div>
                  )}
                </div>
              </CardContent>
            </Card>
          </TabsContent>
        )}

        {isAdminOrAbove && (
          <TabsContent value="reviews" className="space-y-5">
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm flex items-center gap-2">
                  <KeyRound className="h-4 w-4 text-amber-600" />
                  Pending Access Requests ({(pendingRequestsQuery.data ?? []).length})
                </CardTitle>
              </CardHeader>
              <CardContent className="divide-y">
                {(pendingRequestsQuery.data ?? []).length === 0 ? (
                  <div className="py-6 text-center text-xs text-muted-foreground">No pending access requests.</div>
                ) : (
                  (pendingRequestsQuery.data ?? []).map((r) => (
                    <div key={r.request_id} className="py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
                      <div>
                        <div className="font-semibold text-slate-900">{r.username} requesting {r.requested_scope?.table || "*"}</div>
                        <div className="text-[11px] text-muted-foreground">
                          Connection: {r.requested_scope?.connection_id || "any"} · {r.reason || "No justification provided"}
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <Button size="sm" variant="outline" className="h-7 text-xs gap-1 text-emerald-700" onClick={() => reviewMut.mutate({ id: r.request_id, status: "APPROVED" })}>
                          <CheckCircle2 className="h-3.5 w-3.5" /> Approve
                        </Button>
                        <Button size="sm" variant="outline" className="h-7 text-xs gap-1 text-red-700" onClick={() => reviewMut.mutate({ id: r.request_id, status: "REJECTED" })}>
                          <XCircle className="h-3.5 w-3.5" /> Reject
                        </Button>
                      </div>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm flex items-center gap-2">
                  <Lock className="h-4 w-4 text-sky-600" />
                  Active Granted Scopes ({(reviewsQuery.data ?? []).length})
                </CardTitle>
              </CardHeader>
              <CardContent className="divide-y">
                {(reviewsQuery.data ?? []).length === 0 ? (
                  <div className="py-6 text-center text-xs text-muted-foreground">No active temporary grants.</div>
                ) : (
                  (reviewsQuery.data ?? []).map((item) => (
                    <div key={item.grant.grant_id} className="py-3 flex items-center justify-between gap-3 text-xs">
                      <div>
                        <div className="font-semibold">{item.user.username} · {JSON.stringify(item.grant.scope)}</div>
                        <div className="text-[11px] text-muted-foreground">
                          Granted by {item.grant.granted_by}{item.grant.expires_at ? ` · Expires ${new Date(item.grant.expires_at).toLocaleString()}` : ""}
                        </div>
                      </div>
                      <Button size="sm" variant="destructive" className="h-7 text-xs" onClick={() => revokeMut.mutate([item.grant.grant_id])}>
                        Revoke
                      </Button>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>
          </TabsContent>
        )}

        <TabsContent value="access" className="space-y-5">
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm">My Effective Permissions</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold">User:</span>
                <span>{explainQuery.data?.username || user?.username}</span>
                <Badge variant="outline">{explainQuery.data?.role || user?.role}</Badge>
              </div>
              <div className="font-mono text-[11px] bg-slate-50 p-3 rounded-lg border space-y-1">
                <div>Connections: {(explainQuery.data?.direct_scopes?.connections ?? []).join(", ") || "none"}</div>
                <div>Tables: {(explainQuery.data?.direct_scopes?.tables ?? []).join(", ") || "none"}</div>
                <div>Active Grants: {(explainQuery.data?.granted_scopes ?? []).length}</div>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm">Request Scoped Access</CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-1 md:grid-cols-4 gap-3">
              <div>
                <Label className="text-xs">Connection ID</Label>
                <Input value={reqConn} onChange={(e) => setReqConn(e.target.value)} className="mt-1 h-8 text-xs font-mono" />
              </div>
              <div>
                <Label className="text-xs">Table / Pattern</Label>
                <Input value={reqTable} onChange={(e) => setReqTable(e.target.value)} placeholder="catalog.schema.table" className="mt-1 h-8 text-xs font-mono" />
              </div>
              <div>
                <Label className="text-xs">Reason</Label>
                <Input value={reqReason} onChange={(e) => setReqReason(e.target.value)} placeholder="Business justification" className="mt-1 h-8 text-xs" />
              </div>
              <div className="flex items-end gap-2">
                <Input type="number" min={1} max={90} value={reqDays} onChange={(e) => setReqDays(Number(e.target.value))} className="h-8 w-20 text-xs" />
                <Button size="sm" className="h-8 rounded-full px-4 text-xs flex-1" onClick={() => requestMut.mutate()} disabled={requestMut.isPending}>
                  Request
                </Button>
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        {isAdminOrAbove && (
          <TabsContent value="audit">
            <Card>
              <CardHeader className="pb-2 flex flex-row items-center justify-between gap-2">
                <CardTitle className="text-sm flex items-center gap-2">
                  <History className="h-4 w-4 text-sky-600" />
                  Governance &amp; Security Audit Trail ({filteredAudit.length})
                </CardTitle>
                <Input
                  value={auditSearch}
                  onChange={(e) => setAuditSearch(e.target.value)}
                  placeholder="Filter by user, action, object..."
                  className="h-8 w-64 text-xs"
                />
              </CardHeader>
              <CardContent className="divide-y max-h-[480px] overflow-y-auto">
                {filteredAudit.length === 0 ? (
                  <div className="py-8 text-center text-xs text-muted-foreground">No matching audit entries found.</div>
                ) : (
                  filteredAudit.map((row, idx) => (
                    <div key={`${row.audit_id || row.timestamp}-${idx}`} className="py-2.5 text-xs flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <Badge variant="outline" className="text-[10px] font-mono">{row.action}</Badge>
                          <span className="font-semibold">{row.object_type}: {row.object_id}</span>
                          <span className="text-muted-foreground">by {row.username}</span>
                        </div>
                        {row.details && <div className="text-[11px] text-muted-foreground truncate mt-0.5">{row.details}</div>}
                      </div>
                      <span className="text-[10px] text-muted-foreground shrink-0">
                        {row.timestamp ? new Date(row.timestamp).toLocaleString() : ""}
                      </span>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>
          </TabsContent>
        )}
      </Tabs>

      <LakebaseBranchManagerCard />
    </main>
  );
}
