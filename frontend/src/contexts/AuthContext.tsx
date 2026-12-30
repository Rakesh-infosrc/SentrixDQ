import React, { createContext, useContext, useState, useEffect, useCallback, useMemo, ReactNode } from 'react';
import { apiPostJson, apiGet } from '@/lib/api';
import {
    clearAuthStorage,
    getAuthToken,
    getAuthUserJson,
    setAuthToken,
    setAuthUserJson,
} from '@/lib/auth-storage';
import { AUTH_DISABLED, DEMO_USER, shouldSkipLocalAuth } from '@/lib/demo-config';
import { queryClient } from '@/lib/queryClient';

export type UserRole = 'SUPER_ADMIN' | 'ADMIN' | 'USER';

export interface MyApplicationAccess {
    app_id: string;
    name: string;
}

export interface User {
    userId: string;
    username: string;
    name?: string;
    email?: string;
    role: UserRole;
    allowedDatasources: string[];
    allowedConnections: string[];
    allowedTables: string[];
    allowedDashboards: string[];
    assignedApplicationIds: string[];
    myApplications: MyApplicationAccess[];
}

export function getUserDisplayName(user: User | null | undefined): string {
    if (!user) return '';
    const name = user.name?.trim();
    const email = user.email?.trim();
    const username = user.username?.trim();
    if (name && name.toLowerCase() !== (email || '').toLowerCase()) return name;
    if (username && !username.includes('@')) return username;
    if (name) return name;
    if (email) return email;
    return username || '';
}

function normalizeMe(me: Record<string, unknown>): User {
    const role = (me.role as UserRole) || 'USER';
    const appsRaw = me.my_applications ?? me.myApplications;
    const myApplications: MyApplicationAccess[] = Array.isArray(appsRaw)
        ? (appsRaw as { app_id?: string; name?: string }[])
              .filter((a) => a && typeof a.app_id === 'string')
              .map((a) => ({ app_id: a.app_id as string, name: String(a.name ?? a.app_id) }))
        : [];
    const assignedRaw = me.assigned_application_ids ?? me.assignedApplicationIds;
    const assignedApplicationIds = Array.isArray(assignedRaw)
        ? (assignedRaw as unknown[]).filter((x): x is string => typeof x === 'string')
        : [];

    return {
        userId:
            typeof me.user_id === 'string'
                ? me.user_id
                : typeof me.userId === 'string'
                  ? me.userId
                  : '',
        username: String(me.username ?? ''),
        name: typeof me.name === 'string' ? me.name.trim() : '',
        email: typeof me.email === 'string' ? me.email.trim() : '',
        role,
        allowedDatasources: (me.allowed_datasources as string[]) ?? (me.allowedDatasources as string[]) ?? [],
        allowedConnections:
            (me.allowed_connections as string[]) ?? (me.allowedConnections as string[]) ?? [],
        allowedTables: (me.allowed_tables as string[]) ?? (me.allowedTables as string[]) ?? [],
        allowedDashboards:
            (me.allowed_dashboards as string[]) ?? (me.allowedDashboards as string[]) ?? [],
        assignedApplicationIds,
        myApplications,
    };
}

interface AuthContextType {
    user: User | null;
    token: string | null;
    isWorkspaceNative: boolean;
    login: (userData: {
        username: string;
        role: UserRole;
        access_token: string;
        allowed_datasources: string[];
        allowed_connections?: string[];
        allowed_tables?: string[];
        allowed_dashboards?: string[];
    }) => Promise<void>;
    logout: (isExpiry?: boolean) => Promise<void>;
    isAuthenticated: boolean;
    isAdmin: boolean;
    isSuperAdmin: boolean;
    isLoading: boolean;
    authError: string | null;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

const HOSTED_DATABRICKS_APP =
    typeof window !== 'undefined' && window.location.hostname.endsWith('.databricksapps.com');

export const AuthProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
    const [isWorkspaceNative, setIsWorkspaceNative] = useState(HOSTED_DATABRICKS_APP);
    const [configChecked, setConfigChecked] = useState(HOSTED_DATABRICKS_APP);
    const skipLocalAuth = shouldSkipLocalAuth(isWorkspaceNative);
    const [user, setUser] = useState<User | null>(() =>
        AUTH_DISABLED && !HOSTED_DATABRICKS_APP ? DEMO_USER : null,
    );
    const [token, setToken] = useState<string | null>(() =>
        AUTH_DISABLED && !HOSTED_DATABRICKS_APP ? 'demo' : getAuthToken(),
    );
    const [isLoading, setIsLoading] = useState(() => !AUTH_DISABLED || HOSTED_DATABRICKS_APP);
    const [authError, setAuthError] = useState<string | null>(null);

    useEffect(() => {
        let cancelled = false;
        const detectWorkspaceNative = async () => {
            const hostedDatabricksApp =
                typeof window !== 'undefined' &&
                window.location.hostname.endsWith('.databricksapps.com');
            try {
                const cfg = await apiGet<{ native?: boolean }>('/workspace/config', 12_000);
                if (!cancelled && (cfg?.native || hostedDatabricksApp)) {
                    setIsWorkspaceNative(true);
                }
            } catch {
                if (!cancelled && hostedDatabricksApp) {
                    setIsWorkspaceNative(true);
                }
            } finally {
                if (!cancelled) {
                    setConfigChecked(true);
                }
            }
        };
        void detectWorkspaceNative();
        return () => {
            cancelled = true;
        };
    }, []);

    useEffect(() => {
        if (!configChecked) {
            return;
        }
        if (AUTH_DISABLED && !isWorkspaceNative) {
            setUser(DEMO_USER);
            setToken('demo');
            setIsLoading(false);
            return;
        }

        if (!skipLocalAuth) {
            const checkAuth = async () => {
                const storedToken = getAuthToken();
                if (!storedToken) {
                    setUser(null);
                    setToken(null);
                    setIsLoading(false);
                    return;
                }
                setToken(storedToken);

                try {
                    const me = await apiGet<Record<string, unknown>>('/auth/me', 15_000);
                    const normalized = normalizeMe(me);
                    setUser(normalized);
                    setAuthUserJson(JSON.stringify(normalized));
                } catch (err: any) {
                    if (err.status === 0 || err.status === 408 || err.status >= 500) {
                        console.warn(
                            'Backend unreachable or timed out during session check — sign in again after the API is up.',
                        );
                    } else {
                        console.warn('Authentication invalid:', err.message);
                    }
                    setUser(null);
                    setToken(null);
                    clearAuthStorage();
                } finally {
                    setIsLoading(false);
                }
            };

            void checkAuth();
            return;
        }

        const checkWorkspaceAuth = async () => {
            try {
                const me = await apiGet<Record<string, unknown>>('/auth/me', 15_000);
                const normalized = normalizeMe(me);
                setAuthError(null);
                setUser(normalized);
                setAuthUserJson(JSON.stringify(normalized));
                setToken('workspace');
            } catch (err: unknown) {
                const status = (err as { status?: number })?.status;
                const msg = (err as { message?: string })?.message;
                if (status === 403) {
                    setAuthError(msg || 'Permission Required: your access to this app has been revoked.');
                } else if (status === 0 || status === 408 || (status ?? 0) >= 500) {
                    console.warn('Workspace session check failed — Databricks App proxy may still be starting.');
                } else {
                    console.warn('Workspace authentication failed:', err);
                }
                setUser(null);
                setToken(null);
            } finally {
                setIsLoading(false);
            }
        };

        void checkWorkspaceAuth();
    }, [configChecked, skipLocalAuth]);

    useEffect(() => {
        if (AUTH_DISABLED || isWorkspaceNative || !token) return;

        let lastHeartbeat = Date.now();
        const HEARTBEAT_INTERVAL = 5 * 60 * 1000;

        const sendHeartbeat = async () => {
            const now = Date.now();
            if (now - lastHeartbeat < HEARTBEAT_INTERVAL) return;

            try {
                const resp = await apiPostJson<{ access_token: string }>('/auth/heartbeat', {});
                if (resp?.access_token) {
                    setToken(resp.access_token);
                    setAuthToken(resp.access_token);
                    lastHeartbeat = now;
                    console.log('[Auth] Session extended via heartbeat');
                }
            } catch (e) {
                console.warn('[Auth] Heartbeat failed:', e);
            }
        };

        const activities = ['mousemove', 'mousedown', 'keydown', 'touchstart', 'scroll'];
        const handleActivity = () => {
            sendHeartbeat();
        };

        activities.forEach((event) => window.addEventListener(event, handleActivity));
        const interval = setInterval(sendHeartbeat, 60 * 1000);

        return () => {
            activities.forEach((event) => window.removeEventListener(event, handleActivity));
            clearInterval(interval);
        };
    }, [token, isWorkspaceNative]);

    const login = useCallback(async (userData: {
        username: string;
        role: UserRole;
        access_token: string;
        allowed_datasources: string[];
        allowed_connections?: string[];
        allowed_tables?: string[];
        allowed_dashboards?: string[];
    }) => {
        setAuthToken(userData.access_token);
        setToken(userData.access_token);

        try {
            const me = await apiGet<Record<string, unknown>>('/auth/me');
            const normalized = normalizeMe(me);
            setUser(normalized);
            setAuthUserJson(JSON.stringify(normalized));
        } catch {
            const fallback: User = {
                userId: '',
                username: userData.username,
                role: userData.role,
                allowedDatasources: userData.allowed_datasources,
                allowedConnections: userData.allowed_connections ?? [],
                allowedTables: userData.allowed_tables ?? [],
                allowedDashboards: userData.allowed_dashboards ?? [],
                assignedApplicationIds: [],
                myApplications: [],
            };
            setUser(fallback);
            setAuthUserJson(JSON.stringify(fallback));
        }
    }, []);

    const logout = useCallback(async (isExpiry = false) => {
        queryClient.clear();
        if (AUTH_DISABLED || isWorkspaceNative) {
            clearAuthStorage();
            try {
                sessionStorage.clear();
            } catch {
                /* ignore storage errors */
            }
            window.location.href = '/dashboard';
            return;
        }

        try {
            await apiPostJson('/auth/logout', {});
        } catch (e) {
            console.warn('Logout notification to backend failed (likely already expired):', e);
        }

        setUser(null);
        setToken(null);
        clearAuthStorage();

        window.location.href = isExpiry ? '/login?expired=true' : '/login';
    }, [isWorkspaceNative]);

    const value = useMemo(
        () => ({
            user,
            token,
            isWorkspaceNative,
            login,
            logout,
            isAuthenticated: skipLocalAuth ? !!user : (!!token && !!user),
            isAdmin: user?.role === 'ADMIN' || user?.role === 'SUPER_ADMIN',
            isSuperAdmin: user?.role === 'SUPER_ADMIN',
            isLoading,
            authError,
        }),
        [user, token, isWorkspaceNative, login, logout, skipLocalAuth, isLoading, authError],
    );

    return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = () => {
    const context = useContext(AuthContext);
    if (context === undefined) {
        throw new Error('useAuth must be used within an AuthProvider');
    }
    return context;
};
