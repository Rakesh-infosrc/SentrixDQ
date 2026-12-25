import React, { useMemo, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiGet, apiPostJson, apiDelete, apiPatchJson } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';
import { UserPlus, Trash2, Shield, User as UserIcon, Loader2, Database, Key, X, RefreshCw, Pencil, LayoutDashboard, Search, Activity, AlertTriangle, Lock, ArrowUpRight, Users as UsersIcon, MoreVertical } from 'lucide-react';
import { toast } from 'sonner';
import { GranularScopeWizard } from './GranularScopeWizard';
import { useAuth } from '@/contexts/AuthContext';
import { cn } from '@/lib/utils';

interface AppUser {
    user_id: string;
    username: string;
    email: string;
    name: string;
    role: 'SUPER_ADMIN' | 'ADMIN' | 'USER';
    is_active: boolean;
    org_id?: string;
    managed_by?: string;
    created_at: string;
    last_login?: string;
    allowed_datasources: string[];
    allowed_connections?: string[];
    allowed_tables?: string[];
    allowed_dashboards?: string[];
    assigned_application_ids?: string[];
}

interface ApplicationLite {
    app_id: string;
    name: string;
    connection_id: string;
    application_owner_ids?: string[];
    application_member_ids?: string[];
}

function KpiCard({
    title,
    value,
    icon: Icon,
    subtitle,
    tone = 'slate',
    onClick,
}: {
    title: string;
    value: number;
    subtitle?: string;
    tone?: 'slate' | 'amber' | 'indigo' | 'rose';
    icon: any;
    onClick?: () => void;
}) {
    const toneCls = {
        slate: 'bg-white border-slate-200 hover:bg-slate-50',
        amber: 'bg-amber-50/60 border-amber-200 hover:bg-amber-50',
        indigo: 'bg-indigo-50/60 border-indigo-200 hover:bg-indigo-50',
        rose: 'bg-rose-50/60 border-rose-200 hover:bg-rose-50',
    }[tone];
    return (
        <button
            type="button"
            onClick={onClick}
            className={cn(
                'text-left rounded-2xl border p-3 transition-colors',
                toneCls,
                onClick ? 'cursor-pointer' : 'cursor-default'
            )}
        >
            <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                    <div className="text-[10px] font-black uppercase tracking-widest text-muted-foreground">{title}</div>
                    <div className="mt-1 text-2xl font-black text-slate-900">{value}</div>
                    {subtitle ? <div className="mt-0.5 text-xs text-slate-500 truncate">{subtitle}</div> : null}
                </div>
                <div className="h-9 w-9 rounded-2xl bg-slate-900/5 flex items-center justify-center">
                    <Icon className="h-4 w-4 text-slate-700" />
                </div>
            </div>
        </button>
    );
}

function TimelineItem({ icon: Icon, title, subtitle }: { icon: any; title: string; subtitle: string }) {
    return (
        <div className="flex items-start gap-3">
            <div className="mt-0.5 h-8 w-8 rounded-xl bg-slate-100 flex items-center justify-center">
                <Icon className="h-4 w-4 text-slate-700" />
            </div>
            <div className="min-w-0">
                <div className="text-sm font-semibold text-slate-900">{title}</div>
                <div className="text-xs text-slate-500 truncate">{subtitle}</div>
            </div>
        </div>
    );
}

export function UserManagement() {
    const { isSuperAdmin } = useAuth();
    const queryClient = useQueryClient();
    const [isCreateOpen, setIsCreateOpen] = useState(false);
    const [isEditOpen, setIsEditOpen] = useState(false);
    const [isScopeOpen, setIsScopeOpen] = useState(false);
    const [selectedUser, setSelectedUser] = useState<AppUser | null>(null);
    const [drawerOpen, setDrawerOpen] = useState(false);
    const [drawerUser, setDrawerUser] = useState<AppUser | null>(null);

    // Ops console filters
    const [queryText, setQueryText] = useState('');
    // Keep lightweight filters internally (search-first UI)
    const [roleFilter, setRoleFilter] = useState<'ALL' | 'SUPER_ADMIN' | 'ADMIN' | 'USER'>('ALL');
    const [accessStatusFilter, setAccessStatusFilter] = useState<'ALL' | 'ACTIVE' | 'PENDING' | 'SUSPENDED'>('ALL');
    const [applicationFilter, setApplicationFilter] = useState<string>('ALL');

    // Create user wizard state
    const [createStep, setCreateStep] = useState<1 | 2 | 3 | 4 | 5>(1);
    const [createAppInlineOpen, setCreateAppInlineOpen] = useState(false);
    const [newAppName, setNewAppName] = useState('');
    const [newAppConnectionId, setNewAppConnectionId] = useState<string>('');

    // Form state (used for both create and edit)
    const [newName, setNewName] = useState('');
    const [newEmail, setNewEmail] = useState('');
    const [newPassword, setNewPassword] = useState('');
    const [newRole, setNewRole] = useState<'SUPER_ADMIN' | 'ADMIN' | 'USER'>('USER');
    const [newOrgId, setNewOrgId] = useState('');
    const [allowedDatasources, setAllowedDatasources] = useState<string[]>([]);
    const [allowedDashboards, setAllowedDashboards] = useState<string[]>([]);
    const [assignedApplications, setAssignedApplications] = useState<string[]>([]);

    const { data: applications } = useQuery({
        queryKey: ['applications_lite'],
        queryFn: () => apiGet<ApplicationLite[]>('/applications'),
    });

    const { data: users, isLoading, isError, error, refetch } = useQuery({
        queryKey: ['admin_users'],
        queryFn: () => apiGet<AppUser[]>('/admin/users'),
    });

    const { data: incidents = [] } = useQuery({
        queryKey: ['incidents_v2_ops'],
        queryFn: () => apiGet<any[]>(`/incidents/v2?limit=500`),
        staleTime: 20_000,
    });

    const { data: accessRequests = [] } = useQuery({
        queryKey: ['access_requests_pending'],
        queryFn: () => apiGet<any[]>(`/access/requests?status=PENDING`),
        staleTime: 15_000,
    });

    const { data: accessGrants = [] } = useQuery({
        queryKey: ['access_grants_active'],
        queryFn: () => apiGet<any[]>(`/access/reviews`),
        staleTime: 30_000,
    });

    const createUserMutation = useMutation({
        mutationFn: (data: any) => apiPostJson('/admin/users', data),
        retry: 1,
        onSuccess: (data: any) => {
            queryClient.invalidateQueries({ queryKey: ['admin_users'] });
            queryClient.invalidateQueries({ queryKey: ['observability-apps'] });
            queryClient.invalidateQueries({ queryKey: ['app_members'] });
            queryClient.invalidateQueries({ queryKey: ['app_detail'] });
            setIsCreateOpen(false);
            resetForm();
            const tempPass = data?.temp_password;
            const username = data?.username;
            if (tempPass) {
                toast.success(
                    `User created! Username: ${username}, Password: ${tempPass}. Share these credentials securely.`,
                    { duration: 15000 }
                );
            } else {
                toast.success('User created successfully');
            }
        },
        onError: (err: any) => {
            console.error('Create user error:', err, 'Status:', err?.status, 'Details:', err?.details);
            const msg = err?.status === 0
                ? 'Network error — please check the backend is running and refresh the page.'
                : err?.message || 'Failed to create user';
            toast.error(msg);
        }
    });

    const updateUserMutation = useMutation({
        mutationFn: ({ userId, data }: { userId: string, data: any }) =>
            apiPatchJson(`/admin/users/${userId}`, data),
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin_users'] });
            queryClient.invalidateQueries({ queryKey: ['observability-apps'] });
            queryClient.invalidateQueries({ queryKey: ['app_members'] });
            queryClient.invalidateQueries({ queryKey: ['app_detail'] });
            setIsEditOpen(false);
            toast.success('User updated successfully');
        },
        onError: (err: any) => {
            toast.error(err.message || 'Failed to update user');
        }
    });

    const updateScopeMutation = useMutation({
        mutationFn: ({ userId, scopes, dashboards }: { userId: string, scopes: string[], dashboards: string[] }) =>
            apiPatchJson(`/admin/users/${userId}/scope`, { allowed_datasources: scopes, allowed_dashboards: dashboards }),
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin_users'] });
            setIsScopeOpen(false);
            toast.success('User scope updated successfully');
        },
        onError: (err: any) => {
            toast.error(err.message || 'Failed to update scope');
        }
    });

    const deleteUserMutation = useMutation({
        mutationFn: (userId: string) => apiDelete(`/admin/users/${userId}`),
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ['admin_users'] });
            queryClient.invalidateQueries({ queryKey: ['observability-apps'] });
            queryClient.invalidateQueries({ queryKey: ['app_members'] });
            queryClient.invalidateQueries({ queryKey: ['app_detail'] });
            toast.success('User deleted successfully');
        },
        onError: (err: any) => {
            toast.error(err.message || 'Failed to delete user');
        }
    });

    const generatePassword = () => {
        const pwd = `DS_${Math.random().toString(36).slice(2, 10)}`;
        setNewPassword(pwd);
    };

    const resetForm = () => {
        setNewName('');
        setNewEmail('');
        setNewPassword('');
        setNewRole('USER');
        setNewOrgId('');
        setAllowedDatasources([]);
        setAllowedDashboards([]);
        setAssignedApplications([]);
        setCreateStep(1);
    };

    const handleCreateUser = (e: React.FormEvent) => {
        e.preventDefault();
        const autoUsername = newName.trim().toLowerCase().replace(/\s+/g, '_').replace(/[^a-z0-9_]/g, '');
        createUserMutation.mutate({
            username: autoUsername,
            email: newEmail,
            name: newName.trim(),
            password: newPassword,
            role: newRole,
            org_id: newOrgId.trim() || undefined,
            allowed_datasources: allowedDatasources,
            allowed_dashboards: allowedDashboards,
            assigned_application_ids: assignedApplications
        });
    };

    const handleEditUser = (e: React.FormEvent) => {
        e.preventDefault();
        if (!selectedUser) return;
        updateUserMutation.mutate({
            userId: selectedUser.user_id,
            data: {
                name: newName,
                email: newEmail,
                role: newRole,
                password: newPassword,
                org_id: newOrgId.trim() || undefined,
                allowed_datasources: allowedDatasources,
                allowed_dashboards: allowedDashboards,
                assigned_application_ids: assignedApplications
            }
        });
    };

    const addGranularScope = (scope: string) => {
        if (scope.startsWith('dashboard:')) {
            if (!allowedDashboards.includes(scope)) {
                setAllowedDashboards(prev => [...prev, scope]);
            }
        } else {
            if (!allowedDatasources.includes(scope)) {
                setAllowedDatasources(prev => [...prev, scope]);
            }
        }
    };

    const removeScope = (scope: string) => {
        if (scope.startsWith('dashboard:')) {
            setAllowedDashboards(prev => prev.filter(s => s !== scope));
        } else {
            setAllowedDatasources(prev => prev.filter(s => s !== scope));
        }
    };

    const toggleAssignedApp = (appId: string) => {
        setAssignedApplications(prev => prev.includes(appId) ? prev.filter(x => x !== appId) : [...prev, appId]);
    };

    const assignedAppsLabel = (appId: string) => {
        const app = applications?.find(a => a.app_id === appId);
        return app ? app.name : appId;
    };

    const parseTagQuery = (input: string) => {
        const tokens = (input || '').split(/\s+/).filter(Boolean);
        const tags: Record<string, string[]> = {};
        const free: string[] = [];
        for (const t of tokens) {
            const idx = t.indexOf(':');
            if (idx > 0) {
                const k = t.slice(0, idx).trim().toLowerCase();
                const v = t.slice(idx + 1).trim();
                if (!tags[k]) tags[k] = [];
                if (v) tags[k].push(v);
            } else {
                free.push(t);
            }
        }
        return { tags, freeText: free.join(' ') };
    };

    const opsIncidents = useMemo(() => {
        const active = (incidents || []).filter((i: any) => !['RESOLVED', 'CLOSED'].includes(i.status));
        const byUser: Record<string, { open: number; p1: number; breached: number }> = {};
        for (const i of active) {
            const key = i.assigned_user_id || i.assigned_user || 'UNASSIGNED';
            byUser[key] = byUser[key] || { open: 0, p1: 0, breached: 0 };
            byUser[key].open += 1;
            if (i.severity === 'P1') byUser[key].p1 += 1;
            if (i.sla_status === 'BREACHED') byUser[key].breached += 1;
        }
        return { active, byUser };
    }, [incidents]);

    const appOwnerUserIds = useMemo(() => {
        const owners = new Set<string>();
        for (const app of (applications || [])) {
            for (const oid of (app.application_owner_ids || [])) owners.add(oid);
        }
        return owners;
    }, [applications]);

    const kpis = useMemo(() => {
        const all = users || [];
        const total = all.length;
        const admins = all.filter(u => u.role === 'ADMIN' || u.role === 'SUPER_ADMIN').length;
        const operators = all.filter(u => u.role === 'USER').length;
        const suspended = all.filter(u => u.is_active === false).length;
        const withoutApps = all.filter(u => (u.assigned_application_ids || []).length === 0).length;
        const appOwners = all.filter(u => appOwnerUserIds.has(u.user_id)).length;
        const pendingRequests = (accessRequests || []).length;
        const mostLoaded = all
            .map(u => ({ user: u, load: opsIncidents.byUser[u.user_id]?.open || 0 }))
            .sort((a, b) => b.load - a.load)[0];
        return {
            total,
            operators,
            admins,
            appOwners,
            withoutApps,
            pendingRequests,
            suspended,
            mostLoadedUser: mostLoaded?.user || null,
            mostLoadedCount: mostLoaded?.load || 0,
        };
    }, [accessRequests, appOwnerUserIds, opsIncidents.byUser, users]);

    const openUserDrawer = (user: AppUser) => {
        setDrawerUser(user);
        setDrawerOpen(true);
    };

    const applyKpiFilter = (key: 'admins' | 'pendingRequests') => {
        if (key === 'admins') setRoleFilter('ADMIN');
        if (key === 'pendingRequests') setQueryText('access:pending');
    };

    const filteredUsers = useMemo(() => {
        const list = users || [];
        const { tags, freeText } = parseTagQuery(queryText);
        const free = freeText.toLowerCase();
        return list.filter((u) => {
            if (roleFilter !== 'ALL' && u.role !== roleFilter && !(roleFilter === 'ADMIN' && u.role === 'SUPER_ADMIN')) return false;
            const isPending = u.is_active !== false && !u.last_login;
            if (accessStatusFilter === 'SUSPENDED' && u.is_active !== false) return false;
            if (accessStatusFilter === 'ACTIVE' && (u.is_active === false || isPending)) return false;
            if (accessStatusFilter === 'PENDING' && !isPending) return false;
            if (applicationFilter !== 'ALL') {
                const set = new Set(u.assigned_application_ids || []);
                if (!set.has(applicationFilter)) return false;
            }
            if (tags.role?.length) {
                const wanted = tags.role.map(v => v.toUpperCase());
                if (!wanted.includes(u.role)) return false;
            }
            if (tags.app?.length) {
                const wanted = tags.app.map(v => v.toLowerCase());
                if (wanted.includes('none') && (u.assigned_application_ids || []).length > 0) return false;
                if (!wanted.includes('none')) {
                    const assigned = (u.assigned_application_ids || []).map(id => (applications || []).find(a => a.app_id === id)?.name?.toLowerCase() || id.toLowerCase());
                    if (!wanted.some(w => assigned.some(a => a.includes(w)))) return false;
                }
            }
            if (tags.status?.length) {
                const wanted = tags.status.map(v => v.toLowerCase());
                const s = u.is_active === false ? 'suspended' : 'active';
                if (!wanted.includes(s)) return false;
            }
            if (tags.access?.includes('pending')) {
                const has = (accessRequests || []).some((r: any) => r.user_id === u.user_id);
                if (!has) return false;
            }
            if (free) {
                const hay = `${u.name} ${u.username} ${u.email}`.toLowerCase();
                if (!hay.includes(free)) return false;
            }
            return true;
        });
    }, [accessRequests, accessStatusFilter, applicationFilter, applications, queryText, roleFilter, users]);

    const rbacHealth = (u: AppUser) => {
        const apps = (u.assigned_application_ids || []).length;
        const scopes = (u.allowed_datasources || []).length + (u.allowed_dashboards || []).length;
        if (apps === 0 && scopes === 0) return { tone: 'bg-rose-50 text-rose-700 border-rose-200', label: 'Orphaned' };
        if (apps === 0 && scopes > 0) return { tone: 'bg-amber-50 text-amber-700 border-amber-200', label: 'No App Ownership' };
        if (scopes > 20) return { tone: 'bg-amber-50 text-amber-700 border-amber-200', label: 'Excessive Scope' };
        return { tone: 'bg-emerald-50 text-emerald-700 border-emerald-200', label: 'Healthy' };
    };

    const statusBadge = (u: AppUser) => {
        if (u.is_active === false) return { label: 'Suspended', tone: 'bg-rose-50 text-rose-700 border-rose-200' };
        if (!u.last_login) return { label: 'Pending', tone: 'bg-amber-50 text-amber-700 border-amber-200' };
        return { label: 'Active', tone: 'bg-emerald-50 text-emerald-700 border-emerald-200' };
    };

    const formatLastLogin = (value?: string) => {
        if (!value) return '—';
        const ts = new Date(value).getTime();
        if (Number.isNaN(ts)) return '—';
        const diff = Date.now() - ts;
        const hours = Math.floor(diff / (1000 * 60 * 60));
        if (hours < 24) return `${hours}h ago`;
        const days = Math.floor(hours / 24);
        return `${days}d ago`;
    };

    const createAppMutation = useMutation({
        mutationFn: (payload: any) => apiPostJson('/applications', payload),
        onSuccess: (created: any) => {
            queryClient.invalidateQueries({ queryKey: ['applications_lite'] });
            setCreateAppInlineOpen(false);
            setNewAppName('');
            setNewAppConnectionId('');
            if (created?.app_id) {
                setAssignedApplications(prev => prev.includes(created.app_id) ? prev : [...prev, created.app_id]);
                toast.success(`Application created and attached: ${created.name || created.app_id}`);
            } else {
                toast.success('Application created');
            }
        },
        onError: (err: any) => toast.error(err?.message || 'Failed to create application'),
    });

    const handleUpdateScope = (e: React.FormEvent) => {
        e.preventDefault();
        if (!selectedUser) return;
        updateScopeMutation.mutate({
            userId: selectedUser.user_id,
            scopes: allowedDatasources,
            dashboards: allowedDashboards
        });
    };

    const openEditDialog = (user: AppUser) => {
        setSelectedUser(user);
        setNewName(user.name);
        setNewEmail(user.email);
        setNewRole(user.role);
        setNewOrgId(user.org_id || '');
        setNewPassword(''); // Keep empty unless changing
        setAllowedDatasources(user.allowed_datasources || []);
        setAllowedDashboards(user.allowed_dashboards || []);
        setAssignedApplications(user.assigned_application_ids || []);
        setIsEditOpen(true);
    };

    if (isLoading) {
        return (
            <div className="flex h-full min-h-0 flex-1 items-center justify-center p-4 text-muted-foreground font-medium">
                Loading users...
            </div>
        );
    }

    if (isError) {
        const message = (error as any)?.message || 'Failed to load users';
        return (
            <Card>
                <CardContent className="py-8">
                    <div className="flex flex-col items-center justify-center gap-3 text-center">
                        <p className="text-sm font-medium text-destructive">{message}</p>
                        <Button variant="outline" size="sm" onClick={() => refetch()}>
                            Retry
                        </Button>
                    </div>
                </CardContent>
            </Card>
        );
    }

    return (
        <div className="flex h-full min-h-0 flex-col gap-4">
            {/* 1) Simplified Header */}
            <div className="flex shrink-0 items-center justify-between gap-3 rounded-2xl border bg-white px-5 py-4">
                <div className="min-w-0">
                    <h3 className="text-xl font-bold tracking-tight text-slate-900">Users</h3>
                    <p className="text-sm text-muted-foreground">Manage platform users, application ownership, and access.</p>
                </div>

                <div className="flex items-center gap-2">
                    <div className="relative w-[260px] hidden md:block">
                        <Search className="h-4 w-4 text-muted-foreground absolute left-3 top-1/2 -translate-y-1/2" />
                        <Input
                            value={queryText}
                            onChange={(e) => setQueryText(e.target.value)}
                            placeholder="Search users…"
                            className="pl-9"
                        />
                    </div>

                    <Dialog open={isCreateOpen} onOpenChange={(open) => {
                        setIsCreateOpen(open);
                        if (!open) resetForm();
                    }}>
                        <DialogTrigger asChild>
                            <Button className="font-semibold">
                                <UserPlus className="h-4 w-4 mr-2" /> Add User
                            </Button>
                        </DialogTrigger>
                        <DialogContent className="sm:max-w-[820px] max-h-[90vh] overflow-y-auto">
                            <DialogHeader>
                                <DialogTitle className="text-xl">Provision User</DialogTitle>
                                <DialogDescription>
                                    Step-based onboarding for identity, governance, applications, and operational access.
                                </DialogDescription>
                            </DialogHeader>

                            <div className="grid gap-4 py-4">
                                <div className="flex items-center justify-between rounded-xl border bg-slate-50 px-3 py-2 text-xs font-black uppercase tracking-widest text-slate-500">
                                    <span className={cn(createStep === 1 && "text-slate-900")}>1 Identity</span>
                                    <span className={cn(createStep === 2 && "text-slate-900")}>2 Role &amp; Governance</span>
                                    <span className={cn(createStep === 3 && "text-slate-900")}>3 Applications</span>
                                    <span className={cn(createStep === 4 && "text-slate-900")}>4 Operational Access</span>
                                    <span className={cn(createStep === 5 && "text-slate-900")}>5 Review</span>
                                </div>

                                {createStep === 1 && (
                                    <div className="grid gap-4">
                                        <div className="grid gap-2">
                                            <Label htmlFor="name">Full Name</Label>
                                            <Input id="name" value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="e.g. John Doe" required />
                                        </div>
                                        <div className="grid grid-cols-2 gap-4">
                                            <div className="grid gap-2">
                                                <Label htmlFor="email">Email</Label>
                                                <Input id="email" type="email" value={newEmail} onChange={(e) => setNewEmail(e.target.value)} placeholder="john@company.com" required />
                                            </div>
                                            <div className="grid gap-2">
                                                <Label htmlFor="password">Password</Label>
                                                <div className="flex gap-2">
                                                    <Input id="password" type="text" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} placeholder="Auto-generate recommended" required />
                                                    <Button type="button" variant="outline" size="icon" className="shrink-0" onClick={generatePassword} title="Auto-generate password">
                                                        <RefreshCw className="h-4 w-4" />
                                                    </Button>
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                )}

                                {createStep === 2 && (
                                    <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                                        <div className="grid gap-2">
                                            <Label htmlFor="role">Role</Label>
                                            <Select value={newRole} onValueChange={(v: any) => setNewRole(v)}>
                                                <SelectTrigger><SelectValue /></SelectTrigger>
                                                <SelectContent>
                                                    <SelectItem value="USER">Operator</SelectItem>
                                                    <SelectItem value="ADMIN">Admin</SelectItem>
                                                    {isSuperAdmin && (
                                                        <SelectItem value="SUPER_ADMIN" className="font-bold text-amber-600 focus:text-amber-700">Super Admin</SelectItem>
                                                    )}
                                                </SelectContent>
                                            </Select>
                                        </div>
                                        <div className="grid gap-2 md:col-span-2">
                                            <Label htmlFor="org-id">Department / Org ID</Label>
                                            <Input id="org-id" value={newOrgId} onChange={(e) => setNewOrgId(e.target.value)} placeholder="e.g. FIN, REVOPS, ML" />
                                        </div>
                                        <div className="rounded-xl border bg-white p-3 text-xs text-muted-foreground md:col-span-3">
                                            Role governs default operational permissions; fine-grained access is applied in Step 4.
                                        </div>
                                    </div>
                                )}

                                {createStep === 3 && (
                                    <div className="grid gap-3">
                                        <div className="flex items-center justify-between gap-2">
                                            <Label>Application Ownership &amp; Routing</Label>
                                            {isSuperAdmin ? (
                                                <Button type="button" variant="outline" size="sm" onClick={() => setCreateAppInlineOpen(true)}>
                                                    <UsersIcon className="h-4 w-4 mr-2" />
                                                    Create Application
                                                </Button>
                                            ) : null}
                                        </div>
                                        <div className="flex flex-wrap gap-2 min-h-[44px] p-3 rounded-xl bg-muted/20 border">
                                            {assignedApplications.length === 0 ? (
                                                <span className="text-[11px] text-muted-foreground italic">No applications assigned — incidents will not auto-route to this user via apps.</span>
                                            ) : (
                                                assignedApplications.map(appId => (
                                                    <Badge key={appId} variant="secondary" className="text-[11px] flex items-center gap-1">
                                                        {assignedAppsLabel(appId)}
                                                        <X className="h-3 w-3 cursor-pointer opacity-70 hover:opacity-100" onClick={() => toggleAssignedApp(appId)} />
                                                    </Badge>
                                                ))
                                            )}
                                        </div>
                                        <ScrollArea className="h-[180px] rounded-xl border bg-background">
                                            <div className="p-2 grid gap-1">
                                                {(applications || []).map(app => {
                                                    const active = assignedApplications.includes(app.app_id);
                                                    return (
                                                        <button
                                                            key={app.app_id}
                                                            type="button"
                                                            onClick={() => toggleAssignedApp(app.app_id)}
                                                            className={cn(
                                                                "w-full text-left px-2 py-1.5 rounded-md text-sm flex items-center justify-between",
                                                                active ? "bg-primary/10 text-primary" : "hover:bg-muted"
                                                            )}
                                                        >
                                                            <span className="truncate">{app.name}</span>
                                                            {active && <Badge variant="secondary" className="text-[10px]">Assigned</Badge>}
                                                        </button>
                                                    );
                                                })}
                                            </div>
                                        </ScrollArea>
                                    </div>
                                )}

                                {createStep === 4 && (
                                    <div className="space-y-3">
                                        <Label>Operational Access</Label>
                                        <GranularScopeWizard onScopeAdded={addGranularScope} />
                                        <div className="flex flex-wrap gap-2 min-h-[44px] p-3 rounded-xl bg-muted/20 border">
                                            {allowedDatasources.length === 0 && allowedDashboards.length === 0 && (
                                                <span className="text-[11px] text-muted-foreground italic">No access paths defined</span>
                                            )}
                                            {allowedDatasources.map(s => (
                                                <Badge key={s} variant="secondary" className="text-[11px] flex items-center gap-1 group">
                                                    <Database className="h-3 w-3 opacity-50" />
                                                    <span title={s}>{s}</span>
                                                    <X className="h-3 w-3 cursor-pointer opacity-60 hover:opacity-100" onClick={() => removeScope(s)} />
                                                </Badge>
                                            ))}
                                            {allowedDashboards.map(s => (
                                                <Badge key={s} variant="secondary" className="text-[11px] flex items-center gap-1 group bg-indigo-50 border-indigo-100 text-indigo-700">
                                                    <LayoutDashboard className="h-3 w-3 opacity-50" />
                                                    <span title={s}>{s.replace('dashboard:', '')}</span>
                                                    <X className="h-3 w-3 cursor-pointer opacity-60 hover:opacity-100" onClick={() => removeScope(s)} />
                                                </Badge>
                                            ))}
                                        </div>
                                    </div>
                                )}

                                {createStep === 5 && (
                                    <div className="grid gap-3">
                                        <div className="rounded-xl border bg-white p-4">
                                            <div className="text-[10px] font-black uppercase tracking-widest text-slate-500">Review</div>
                                            <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
                                                <div><span className="text-muted-foreground">Name</span><div className="font-semibold">{newName || '—'}</div></div>
                                                <div><span className="text-muted-foreground">Email</span><div className="font-semibold">{newEmail || '—'}</div></div>
                                                <div><span className="text-muted-foreground">Role</span><div className="font-semibold">{newRole}</div></div>
                                                <div><span className="text-muted-foreground">Org</span><div className="font-semibold">{newOrgId || 'root'}</div></div>
                                                <div><span className="text-muted-foreground">Applications</span><div className="font-semibold">{assignedApplications.length}</div></div>
                                                <div><span className="text-muted-foreground">Entitlements</span><div className="font-semibold">{allowedDatasources.length + allowedDashboards.length}</div></div>
                                            </div>
                                        </div>
                                        <div className="rounded-xl border bg-amber-50 px-3 py-2 text-xs text-amber-800">
                                            Password will be shown once after creation — share credentials securely.
                                        </div>
                                    </div>
                                )}
                            </div>

                            <DialogFooter className="flex items-center justify-between sm:justify-between">
                                <Button type="button" variant="outline" onClick={() => setCreateStep(s => (s > 1 ? ((s - 1) as any) : s))} disabled={createStep === 1}>
                                    Back
                                </Button>
                                {createStep < 5 ? (
                                    <Button type="button" onClick={() => setCreateStep(s => ((s + 1) as any))} disabled={createStep === 1 ? (!newName.trim() || !newEmail.trim() || !newPassword.trim()) : false}>
                                        Continue
                                    </Button>
                                ) : (
                                    <Button
                                        type="button"
                                        disabled={createUserMutation.isPending}
                                        className="font-semibold"
                                        onClick={() => handleCreateUser({ preventDefault: () => {} } as any)}
                                    >
                                        {createUserMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin mr-2" /> : 'Create User'}
                                    </Button>
                                )}
                            </DialogFooter>
                        </DialogContent>
                    </Dialog>

                    <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                            <Button variant="outline" size="icon" aria-label="More actions">
                                <MoreVertical className="h-4 w-4" />
                            </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                            <DropdownMenuItem onClick={() => toast.info('Import users coming next (CSV + SCIM-ready).')}>
                                Import Users
                            </DropdownMenuItem>
                            <DropdownMenuItem onClick={() => toast.info('Access audit view coming next (requests + approvals + drift).')}>
                                Access Audit
                            </DropdownMenuItem>
                            <DropdownMenuItem onClick={() => toast.info('Role policy editor coming next (templates + guardrails).')}>
                                Role Policies
                            </DropdownMenuItem>
                        </DropdownMenuContent>
                    </DropdownMenu>
                </div>
            </div>

            {/* (Mobile) search field */}
            <div className="md:hidden">
                <Input value={queryText} onChange={(e) => setQueryText(e.target.value)} placeholder="Search users…" />
            </div>

            {/* 2) Minimal KPI Strip (max 3) */}
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                <KpiCard title="Total Users" value={kpis.total} icon={UserIcon} onClick={() => { setRoleFilter('ALL'); setAccessStatusFilter('ALL'); setQueryText(''); }} />
                <KpiCard title="Admins" value={kpis.admins} icon={Shield} onClick={() => applyKpiFilter('admins')} />
                <KpiCard title="Pending Access" value={kpis.pendingRequests} icon={Key} onClick={() => applyKpiFilter('pendingRequests')} tone="indigo" />
            </div>

            {/* 3) User Table (clean) */}
            <Card className="border-none shadow-sm bg-white">
                <CardHeader className="pb-2">
                    <div className="flex items-center justify-between gap-3">
                        <div>
                            <CardTitle className="text-base font-semibold tracking-tight">Users</CardTitle>
                            <CardDescription>
                                Showing <span className="font-semibold text-foreground">{filteredUsers.length}</span> users
                            </CardDescription>
                        </div>
                        <div className="flex items-center gap-2">
                            <Button variant="outline" onClick={() => queryClient.invalidateQueries({ queryKey: ['admin_users'] })}>
                                <RefreshCw className="h-4 w-4 mr-2" /> Refresh
                            </Button>
                        </div>
                    </div>
                </CardHeader>
                <CardContent className="p-0">
                    <div className="max-h-[62vh] overflow-auto">
                        <Table>
                            <TableHeader className="sticky top-0 bg-white z-10">
                                <TableRow>
                                    <TableHead>User</TableHead>
                                    <TableHead>Role</TableHead>
                                    <TableHead>Applications</TableHead>
                                    <TableHead>Status</TableHead>
                                    <TableHead className="text-right">Actions</TableHead>
                                </TableRow>
                            </TableHeader>
                            <TableBody>
                                {filteredUsers.map((u) => {
                                    const sb = statusBadge(u);
                                    const appIds = u.assigned_application_ids || [];
                                    const chips = appIds.slice(0, 2).map(id => ({ id, name: assignedAppsLabel(id) }));
                                    return (
                                        <TableRow key={u.user_id} className="cursor-pointer hover:bg-slate-50" onClick={() => openUserDrawer(u)}>
                                            <TableCell>
                                                <div className="flex items-start gap-3">
                                                    <div className="h-9 w-9 rounded-xl bg-slate-100 flex items-center justify-center text-slate-700 font-black">
                                                        {(u.name || u.username || 'U').slice(0, 1).toUpperCase()}
                                                    </div>
                                                    <div className="min-w-0">
                                                        <div className="font-semibold text-slate-900 truncate">{u.name}</div>
                                                        <div className="text-xs text-slate-500 truncate">{u.email}</div>
                                                    </div>
                                                </div>
                                            </TableCell>
                                            <TableCell>
                                                <Badge variant="outline" className={cn("text-[10px] font-bold", u.role === 'SUPER_ADMIN' ? "bg-amber-50 text-amber-800 border-amber-200" : u.role === 'ADMIN' ? "bg-indigo-50 text-indigo-800 border-indigo-200" : "bg-slate-50 text-slate-700 border-slate-200")}>
                                                    {u.role}
                                                </Badge>
                                            </TableCell>
                                            <TableCell>
                                                <div className="flex flex-wrap gap-1 max-w-[240px]">
                                                    {chips.length ? chips.map((c) => (
                                                        <button
                                                            key={c.id}
                                                            className="group"
                                                            onClick={(e) => {
                                                                e.stopPropagation();
                                                                window.location.href = `/applications/${encodeURIComponent(c.id)}`;
                                                            }}
                                                        >
                                                            <Badge variant="secondary" className="text-[10px]">
                                                                {c.name}
                                                                <ArrowUpRight className="inline h-3 w-3 ml-1 opacity-40 group-hover:opacity-80" />
                                                            </Badge>
                                                        </button>
                                                    )) : (
                                                        <span className="text-xs text-muted-foreground">—</span>
                                                    )}
                                                    {appIds.length > 2 && (
                                                        <Badge variant="outline" className="text-[10px]">+{appIds.length - 2} more</Badge>
                                                    )}
                                                </div>
                                            </TableCell>
                                            <TableCell>
                                                <Badge variant="outline" className={cn("text-[10px]", sb.tone)}>{sb.label}</Badge>
                                            </TableCell>
                                            <TableCell className="text-right">
                                                <div className="flex justify-end gap-2" onClick={(e) => e.stopPropagation()}>
                                                    <Button size="sm" variant="outline" onClick={() => openUserDrawer(u)}>View</Button>
                                                    <Button size="sm" variant="outline" onClick={() => openEditDialog(u)}>Edit</Button>
                                                    <Button size="sm" variant="outline" onClick={() => { setSelectedUser(u); setIsScopeOpen(true); }}>Access</Button>
                                                    <DropdownMenu>
                                                        <DropdownMenuTrigger asChild>
                                                            <Button size="sm" variant="outline" className="px-2" aria-label="More">
                                                                <MoreVertical className="h-4 w-4" />
                                                            </Button>
                                                        </DropdownMenuTrigger>
                                                        <DropdownMenuContent align="end">
                                                            <DropdownMenuItem
                                                                onClick={() => updateUserMutation.mutate({ userId: u.user_id, data: { is_active: u.is_active ? false : true } })}
                                                            >
                                                                {u.is_active ? 'Suspend User' : 'Re-activate User'}
                                                            </DropdownMenuItem>
                                                            <DropdownMenuItem
                                                                onClick={() => {
                                                                    if (u.username === 'Gokul') return;
                                                                    if (confirm(`Delete user ${u.username}?`)) deleteUserMutation.mutate(u.user_id);
                                                                }}
                                                            >
                                                                Delete (danger)
                                                            </DropdownMenuItem>
                                                        </DropdownMenuContent>
                                                    </DropdownMenu>
                                                </div>
                                            </TableCell>
                                        </TableRow>
                                    );
                                })}
                                {filteredUsers.length === 0 && (
                                    <TableRow>
                                        <TableCell colSpan={5} className="py-10 text-center text-sm text-muted-foreground">
                                            No users match the current filters.
                                        </TableCell>
                                    </TableRow>
                                )}
                            </TableBody>
                        </Table>
                    </div>
                </CardContent>
            </Card>

            {/* 5) Right-side User Detail Drawer */}
            <Sheet open={drawerOpen} onOpenChange={setDrawerOpen}>
                <SheetContent side="right" className="w-[520px] sm:w-[640px] overflow-y-auto">
                    <SheetHeader>
                        <SheetTitle className="text-xl">User</SheetTitle>
                        <SheetDescription>
                            Profile, applications, access, and activity.
                        </SheetDescription>
                    </SheetHeader>

                    {drawerUser && (
                        <div className="mt-5 space-y-4">
                            <div className="rounded-2xl border bg-white p-4">
                                <div className="flex items-start justify-between gap-3">
                                    <div className="min-w-0">
                                        <div className="text-lg font-black text-slate-900">{drawerUser.name}</div>
                                        <div className="text-sm text-slate-500">@{drawerUser.username} • {drawerUser.email}</div>
                                        <div className="mt-2 flex flex-wrap gap-2">
                                            <Badge variant="outline">{drawerUser.role}</Badge>
                                            <Badge variant="outline" className={cn(statusBadge(drawerUser).tone)}>{statusBadge(drawerUser).label}</Badge>
                                            <Badge variant="outline">Last login: {formatLastLogin(drawerUser.last_login)}</Badge>
                                        </div>
                                    </div>
                                    <div className="flex gap-2">
                                        <Button variant="outline" size="sm" onClick={() => openEditDialog(drawerUser)}>
                                            <Pencil className="h-4 w-4 mr-2" /> Edit
                                        </Button>
                                        <Button
                                            variant="outline"
                                            size="sm"
                                            onClick={() => updateUserMutation.mutate({ userId: drawerUser.user_id, data: { is_active: drawerUser.is_active ? false : true } })}
                                        >
                                            <Lock className="h-4 w-4 mr-2" /> {drawerUser.is_active ? "Suspend" : "Re-activate"}
                                        </Button>
                                    </div>
                                </div>
                            </div>

                            <div className="grid grid-cols-2 gap-3">
                                <Card className="border-none shadow-sm bg-white">
                                    <CardContent className="p-4">
                                        <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Assigned Incidents</div>
                                        <div className="mt-2 text-2xl font-black text-slate-900">{opsIncidents.byUser[drawerUser.user_id]?.open || 0}</div>
                                        <div className="text-xs text-muted-foreground">P1: {opsIncidents.byUser[drawerUser.user_id]?.p1 || 0} • SLA breaches: {opsIncidents.byUser[drawerUser.user_id]?.breached || 0}</div>
                                    </CardContent>
                                </Card>
                                <Card className="border-none shadow-sm bg-white">
                                    <CardContent className="p-4">
                                        <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Access Requests</div>
                                        <div className="mt-2 text-2xl font-black text-slate-900">{(accessRequests || []).filter((r: any) => r.user_id === drawerUser.user_id).length}</div>
                                        <div className="text-xs text-muted-foreground">Pending approvals</div>
                                    </CardContent>
                                </Card>
                            </div>

                            <Card className="border-none shadow-sm bg-white">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-base font-black tracking-tight">Applications</CardTitle>
                                    <CardDescription>Ownership and routing membership.</CardDescription>
                                </CardHeader>
                                <CardContent className="space-y-2">
                                    <div className="flex flex-wrap gap-2">
                                        {(drawerUser.assigned_application_ids || []).length ? (drawerUser.assigned_application_ids || []).map((appId) => (
                                            <button
                                                key={appId}
                                                className="group"
                                                onClick={() => { window.location.href = `/applications/${encodeURIComponent(appId)}`; }}
                                            >
                                                <Badge variant="secondary" className="text-[11px]">
                                                    {assignedAppsLabel(appId)}
                                                    {appOwnerUserIds.has(drawerUser.user_id) ? <span className="ml-1 opacity-70">[OWNER]</span> : null}
                                                    <ArrowUpRight className="inline h-3 w-3 ml-1 opacity-40 group-hover:opacity-80" />
                                                </Badge>
                                            </button>
                                        )) : (
                                            <div className="text-sm text-muted-foreground">No applications assigned.</div>
                                        )}
                                    </div>
                                </CardContent>
                            </Card>

                            <Card className="border-none shadow-sm bg-white">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-base font-black tracking-tight">Operational Access</CardTitle>
                                    <CardDescription>Direct scopes + temporary grants.</CardDescription>
                                </CardHeader>
                                <CardContent className="space-y-3">
                                    <div className="grid grid-cols-2 gap-3 text-sm">
                                        <div className="rounded-xl border bg-slate-50 p-3">
                                            <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Datasources</div>
                                            <div className="mt-1 font-semibold">{(drawerUser.allowed_datasources || []).length}</div>
                                        </div>
                                        <div className="rounded-xl border bg-slate-50 p-3">
                                            <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Dashboards</div>
                                            <div className="mt-1 font-semibold">{(drawerUser.allowed_dashboards || []).length}</div>
                                        </div>
                                    </div>
                                    <div className="rounded-xl border p-3">
                                        <div className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">Temporary grants</div>
                                        <div className="mt-2 text-sm text-slate-700">
                                            {(accessGrants || []).filter((g: any) => g?.user?.user_id === drawerUser.user_id).length || 0} active grants
                                        </div>
                                    </div>
                                </CardContent>
                            </Card>

                            <Card className="border-none shadow-sm bg-white">
                                <CardHeader className="pb-2">
                                    <CardTitle className="text-base font-black tracking-tight">Activity Timeline</CardTitle>
                                    <CardDescription>Forensic events (v1: derived from system fields; audit feed can plug in next).</CardDescription>
                                </CardHeader>
                                <CardContent className="space-y-2">
                                    <TimelineItem icon={UserPlus} title="User created" subtitle={drawerUser.created_at ? new Date(drawerUser.created_at).toLocaleString() : '—'} />
                                    <TimelineItem icon={Shield} title="Role assigned" subtitle={drawerUser.role} />
                                    <TimelineItem icon={UsersIcon} title="Applications attached" subtitle={`${(drawerUser.assigned_application_ids || []).length} applications`} />
                                    <TimelineItem icon={Key} title="Scopes configured" subtitle={`${(drawerUser.allowed_datasources || []).length} datasource scopes • ${(drawerUser.allowed_dashboards || []).length} dashboards`} />
                                    <TimelineItem icon={Activity} title="Last login" subtitle={formatLastLogin(drawerUser.last_login)} />
                                </CardContent>
                            </Card>
                        </div>
                    )}
                </SheetContent>
            </Sheet>

            {/* Inline Create Application Modal (wizard Step 3) */}
            <Dialog open={createAppInlineOpen} onOpenChange={setCreateAppInlineOpen}>
                <DialogContent className="sm:max-w-[640px]">
                    <DialogHeader>
                        <DialogTitle>Create Application</DialogTitle>
                        <DialogDescription>
                            Create a new application and attach it to the user being provisioned.
                        </DialogDescription>
                    </DialogHeader>
                    <div className="grid gap-4 py-2">
                        <div className="grid gap-2">
                            <Label>Application Name</Label>
                            <Input value={newAppName} onChange={(e) => setNewAppName(e.target.value)} placeholder="e.g. Payments Platform" />
                        </div>
                        <div className="grid gap-2">
                            <Label>Connection ID</Label>
                            <Select value={newAppConnectionId} onValueChange={(v: any) => setNewAppConnectionId(v)}>
                                <SelectTrigger><SelectValue placeholder="Select connection" /></SelectTrigger>
                                <SelectContent>
                                    {(applications || []).slice(0, 50).map((a) => (
                                        <SelectItem key={`${a.connection_id}`} value={a.connection_id}>{a.connection_id}</SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                            <div className="text-xs text-muted-foreground">
                                Pick any existing connection ID (v1). Next iteration will list enterprise connections by name/environment.
                            </div>
                        </div>
                    </div>
                    <DialogFooter>
                        <Button variant="outline" onClick={() => setCreateAppInlineOpen(false)}>Cancel</Button>
                        <Button
                            disabled={!newAppName.trim() || !newAppConnectionId || createAppMutation.isPending}
                            onClick={() => createAppMutation.mutate({
                                name: newAppName.trim(),
                                description: null,
                                connection_id: newAppConnectionId,
                                team_owner_id: null,
                                application_member_ids: [],
                                application_owner_ids: [],
                                tags: [],
                                table_refs: [],
                            })}
                        >
                            {createAppMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin mr-2" /> : 'Create & Attach'}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>

            {/* Edit User Dialog */}
            <Dialog open={isEditOpen} onOpenChange={setIsEditOpen}>
                <DialogContent className="sm:max-w-[600px] max-h-[90vh] overflow-y-auto">
                    <form onSubmit={handleEditUser}>
                        <DialogHeader>
                            <DialogTitle className="text-xl">Edit User</DialogTitle>
                            <DialogDescription>
                                Update profile and access for <span className="font-medium text-foreground">@{selectedUser?.username}</span>.
                            </DialogDescription>
                        </DialogHeader>
                        <div className="grid gap-4 py-4">
                            <div className="grid gap-2">
                                <Label htmlFor="edit-name">Full Name</Label>
                                <Input
                                    id="edit-name"
                                    value={newName}
                                    onChange={(e) => setNewName(e.target.value)}
                                    placeholder="e.g. John Doe"
                                    required
                                />
                            </div>
                            <div className="grid grid-cols-2 gap-4">
                                <div className="grid gap-2">
                                    <Label htmlFor="edit-email">Email</Label>
                                    <Input
                                        id="edit-email"
                                        type="email"
                                        value={newEmail}
                                        onChange={(e) => setNewEmail(e.target.value)}
                                        placeholder="john@company.com"
                                        required
                                    />
                                </div>
                                <div className="grid gap-2">
                                    <Label htmlFor="edit-role">Role</Label>
                                    <Select value={newRole} onValueChange={(v: any) => setNewRole(v)}>
                                        <SelectTrigger>
                                            <SelectValue />
                                        </SelectTrigger>
                                        <SelectContent>
                                            <SelectItem value="USER">Operator</SelectItem>
                                            <SelectItem value="ADMIN">Admin</SelectItem>
                                            {isSuperAdmin && (
                                                <SelectItem value="SUPER_ADMIN" className="font-bold text-amber-600 focus:text-amber-700">
                                                    Super Admin
                                                </SelectItem>
                                            )}
                                        </SelectContent>
                                    </Select>
                                </div>
                                <div className="grid gap-2">
                                    <Label htmlFor="edit-org-id">Department / Org ID</Label>
                                    <Input
                                        id="edit-org-id"
                                        value={newOrgId}
                                        onChange={(e) => setNewOrgId(e.target.value)}
                                        placeholder="e.g. HR, FIN"
                                    />
                                </div>
                            </div>
                            <div className="grid gap-2">
                                <Label htmlFor="edit-password">Reset Password (leave empty to keep current)</Label>
                                <div className="flex gap-2">
                                    <Input
                                        id="edit-password"
                                        type="text"
                                        value={newPassword}
                                        onChange={(e) => setNewPassword(e.target.value)}
                                        placeholder="Enter new password"
                                    />
                                    <Button
                                        type="button"
                                        variant="outline"
                                        size="icon"
                                        className="shrink-0"
                                        onClick={generatePassword}
                                        title="Auto-generate password"
                                    >
                                        <RefreshCw className="h-4 w-4" />
                                    </Button>
                                </div>
                            </div>

                            <div className="space-y-3 pt-2 border-t">
                                <Label>Application Access</Label>
                                <p className="text-[10px] text-muted-foreground">
                                    Assign applications this user can access. Incidents and routing use these assignments.
                                </p>
                                <div className="flex flex-wrap gap-2 min-h-[44px] p-3 rounded-md bg-muted/20 border">
                                    {assignedApplications.length === 0 ? (
                                        <span className="text-[10px] text-muted-foreground italic">
                                            No applications assigned
                                        </span>
                                    ) : (
                                        assignedApplications.map(appId => (
                                            <Badge key={appId} variant="secondary" className="text-[10px] flex items-center gap-1">
                                                {assignedAppsLabel(appId)}
                                                <X
                                                    className="h-3 w-3 cursor-pointer opacity-70 hover:opacity-100"
                                                    onClick={() => toggleAssignedApp(appId)}
                                                />
                                            </Badge>
                                        ))
                                    )}
                                </div>
                                <ScrollArea className="h-[160px] rounded-md border bg-background">
                                    <div className="p-2 grid gap-1">
                                        {(applications || []).map(app => {
                                            const active = assignedApplications.includes(app.app_id);
                                            return (
                                                <button
                                                    key={app.app_id}
                                                    type="button"
                                                    onClick={() => toggleAssignedApp(app.app_id)}
                                                    className={cn(
                                                        'w-full text-left px-2 py-1.5 rounded-md text-sm flex items-center justify-between',
                                                        active ? 'bg-primary/10 text-primary' : 'hover:bg-muted',
                                                    )}
                                                >
                                                    <span className="truncate">{app.name}</span>
                                                    {active && (
                                                        <Badge variant="secondary" className="text-[10px]">
                                                            Assigned
                                                        </Badge>
                                                    )}
                                                </button>
                                            );
                                        })}
                                    </div>
                                </ScrollArea>
                            </div>

                            <div className="space-y-3 pt-2">
                                <Label>Access Entitlements</Label>
                                <GranularScopeWizard onScopeAdded={addGranularScope} />
                                <div className="flex flex-wrap gap-2 min-h-[40px] p-3 rounded-md bg-muted/20 border">
                                    {allowedDatasources.length === 0 && allowedDashboards.length === 0 && (
                                        <span className="text-[10px] text-muted-foreground italic">No access paths defined</span>
                                    )}
                                    {allowedDatasources.map(s => (
                                        <Badge key={s} variant="secondary" className="text-[10px] flex items-center gap-1 group">
                                            <Database className="h-2.5 w-2.5 opacity-50" />
                                            {s.includes(':') ? (
                                                <span title={s}>{s.split(':').filter(p => p && p !== '*').join(' › ')}</span>
                                            ) : (
                                                <span className="capitalize">{s}</span>
                                            )}
                                            <X
                                                className="h-3 w-3 cursor-pointer opacity-60 hover:opacity-100"
                                                onClick={() => removeScope(s)}
                                            />
                                        </Badge>
                                    ))}
                                    {allowedDashboards.map(s => (
                                        <Badge key={s} variant="secondary" className="text-[10px] flex items-center gap-1 group bg-indigo-50 border-indigo-100 text-indigo-700">
                                            <LayoutDashboard className="h-2.5 w-2.5 opacity-50" />
                                            <span title={s}>{s.replace('dashboard:', '').split(':').join(' › ')}</span>
                                            <X
                                                className="h-3 w-3 cursor-pointer opacity-60 hover:opacity-100"
                                                onClick={() => removeScope(s)}
                                            />
                                        </Badge>
                                    ))}
                                </div>
                            </div>
                        </div>
                        <DialogFooter>
                            <Button
                                type="submit"
                                disabled={updateUserMutation.isPending}
                                className="w-full font-semibold"
                            >
                                {updateUserMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin mr-2" /> : 'Save Changes'}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>

            {/* Scope Update Dialog (kept for quick access) */}
            <Dialog open={isScopeOpen} onOpenChange={setIsScopeOpen}>
                <DialogContent className="sm:max-w-[600px] max-h-[90vh] overflow-y-auto">
                    <form onSubmit={handleUpdateScope}>
                        <DialogHeader>
                            <DialogTitle>Update Access Scopes</DialogTitle>
                            <DialogDescription>
                                Modify datasource access for <span className="font-medium text-foreground">{selectedUser?.name}</span>.
                            </DialogDescription>
                        </DialogHeader>
                        <div className="py-6 space-y-4">
                            <GranularScopeWizard onScopeAdded={addGranularScope} />

                            <Label>Current Entitlements</Label>
                            <div className="flex flex-wrap gap-2 min-h-[40px] p-3 rounded-md bg-muted/20 border">
                                {allowedDatasources.length === 0 && allowedDashboards.length === 0 && (
                                    <span className="text-[10px] text-muted-foreground italic">No access paths defined</span>
                                )}
                                {allowedDatasources.map(s => (
                                    <Badge key={s} variant="secondary" className="text-[10px] flex items-center gap-1 group">
                                        <Database className="h-2.5 w-2.5 opacity-50" />
                                        {s.includes(':') ? (
                                            <span title={s}>{s.split(':').filter(p => p && p !== '*').join(' › ')}</span>
                                        ) : (
                                            <span className="capitalize">{s}</span>
                                        )}
                                        <X
                                            className="h-3 w-3 cursor-pointer opacity-60 hover:opacity-100"
                                            onClick={() => removeScope(s)}
                                        />
                                    </Badge>
                                ))}
                                {allowedDashboards.map(s => (
                                    <Badge key={s} variant="secondary" className="text-[10px] flex items-center gap-1 group bg-indigo-50 border-indigo-100 text-indigo-700">
                                        <LayoutDashboard className="h-2.5 w-2.5 opacity-50" />
                                        <span title={s}>{s.replace('dashboard:', '').split(':').join(' › ')}</span>
                                        <X
                                            className="h-3 w-3 cursor-pointer opacity-60 hover:opacity-100"
                                            onClick={() => removeScope(s)}
                                        />
                                    </Badge>
                                ))}
                            </div>
                        </div>
                        <DialogFooter>
                            <Button
                                type="submit"
                                disabled={updateScopeMutation.isPending}
                                className="w-full"
                            >
                                {updateScopeMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin mr-2" /> : 'Update Scopes'}
                            </Button>
                        </DialogFooter>
                    </form>
                </DialogContent>
            </Dialog>
        </div>
    );
}
