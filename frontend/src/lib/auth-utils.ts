export type UserRole = 'SUPER_ADMIN' | 'ADMIN' | 'USER';

export type ConnectionScope = {
    allowedDatasources: string[];
    allowedConnections?: string[];
    /** When set, a connection is selectable if any table scope references that connection id/name. */
    allowedTables?: string[];
};

/**
 * True if any table-scope pattern implies access to this integration
 * (e.g. ``databricks:<connectionId>:catalog.schema.table`` or ``<connectionId>:schema.table``).
 */
function connectionAllowedFromTableScopes(
    allowedTables: string[],
    datasource: string,
    connectionName: string,
    connectionId: string | undefined,
): boolean {
    const di = (connectionId || '').toLowerCase();
    const dn = (connectionName || '').toLowerCase();
    const ds = (datasource || '').toLowerCase();
    for (const raw of allowedTables) {
        const t = raw.trim().toLowerCase();
        if (!t || t === '*') return true;
        const parts = t.split(':');
        if (parts.length >= 3) {
            if (parts[0] === ds && (parts[1] === di || parts[1] === dn)) return true;
        }
        if (di && (t.startsWith(`${di}:`) || t === di)) return true;
        if (dn && t.startsWith(`${dn}:`)) return true;
    }
    return false;
}

/** Super Admin bypasses scope checks in the UI (backend still enforces). */
export function isConnectionAllowed(
    scope: ConnectionScope,
    datasource: string,
    connectionName: string,
    connectionId: string | undefined,
    isSuperAdmin: boolean,
): boolean {
    if (isSuperAdmin) return true;
    const allowedConnections = scope.allowedConnections || [];
    if (allowedConnections.includes('*')) return true;

    const safeConnectionName = connectionName || "";
    const safeDatasource = datasource || "";

    if (allowedConnections.length > 0) {
        const dn = safeConnectionName.toLowerCase();
        const di = (connectionId || '').toLowerCase();
        for (const raw of allowedConnections) {
            const e = raw.trim().toLowerCase();
            if (!e || e === '*') return true;
            if (e.includes(':')) {
                const [pds, rest] = e.split(':', 2).map((s) => s.trim().toLowerCase());
                if (pds === safeDatasource.toLowerCase() && (rest === di || rest === dn)) return true;
            } else if (e === di || e === dn) return true;
        }
    }

    const tables = scope.allowedTables || [];
    if (tables.length > 0 && connectionAllowedFromTableScopes(tables, safeDatasource, safeConnectionName, connectionId)) {
        return true;
    }

    const allowedDatasources = scope.allowedDatasources || [];
    if (!allowedDatasources.length) return false;

    const di = (connectionId || '').toLowerCase();
    const dn = safeConnectionName.toLowerCase();
    return allowedDatasources.some((scopeStr) => {
        const parts = scopeStr.split(':').map((s) => s.trim());
        const ds = parts[0];
        const conn = parts[1];

        if (ds.toLowerCase() !== safeDatasource.toLowerCase()) return false;
        if (!conn || conn === '*') return true;
        const cl = conn.toLowerCase();
        return cl === dn || (!!di && cl === di);
    });
}

export type TableScope = ConnectionScope & {
    allowedTables?: string[];
};

/** Shell-style glob (* only), aligned with backend fnmatch for scope tokens. */
export function globScopeMatch(pattern: string, value: string): boolean {
    const p = pattern.trim().toLowerCase();
    const v = value.trim().toLowerCase();
    if (!p || p === "*") return true;
    const escaped = p.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*");
    try {
        return new RegExp(`^${escaped}$`).test(v);
    } catch {
        return p === v;
    }
}

/**
 * Table-level visibility for UI filtering. Backend remains authoritative.
 */
export function isTableAllowed(
    scope: TableScope,
    datasource: string,
    connectionName: string,
    fullTableName: string,
    connectionId: string | undefined,
    isSuperAdmin: boolean,
): boolean {
    if (isSuperAdmin) return true;
    if (
        !isConnectionAllowed(
            {
                allowedDatasources: scope.allowedDatasources,
                allowedConnections: scope.allowedConnections,
                allowedTables: scope.allowedTables,
            },
            datasource,
            connectionName,
            connectionId,
            false,
        )
    ) {
        return false;
    }

    const tables = scope.allowedTables || [];
    if (tables.includes('*')) return true;

    const safeFullTableName = fullTableName || "";
    const safeConnectionName = connectionName || "";
    const di = (connectionId || '').toLowerCase();

    const matchesAllowedTables = (): boolean => {
        if (!tables.length) return false;
        const ds = (datasource || "").toLowerCase();
        const di = (connectionId || "").toLowerCase();
        const candidates = [
            safeFullTableName,
            `${safeConnectionName}:${safeFullTableName}`,
            ...(connectionId ? [`${connectionId}:${safeFullTableName}`] : []),
            ...(connectionId ? [`${ds}:${connectionId}:${safeFullTableName}`] : []),
            ...(safeConnectionName ? [`${ds}:${safeConnectionName}:${safeFullTableName}`] : []),
        ].map((c) => c.toLowerCase());

        return tables.some((pat) => {
            const p = pat.trim();
            if (!p || p === "*") return true;
            for (const c of candidates) {
                if (globScopeMatch(p, c)) return true;
            }
            if (p.includes(":")) {
                const parts = p.split(":");
                if (parts.length >= 5 && parts[0].toLowerCase() === ds) {
                    const connPart = parts[1].toLowerCase();
                    if (connPart === di || connPart === safeConnectionName.toLowerCase()) {
                        const db = parts[2];
                        const schema = parts[3];
                        const table = parts[4];
                        const tParts = safeFullTableName.split(".");
                        let tDb = "";
                        let tSchema = "";
                        let tName = "";
                        if (tParts.length >= 3) {
                            [tDb, tSchema, tName] = [tParts[0], tParts[1], tParts[tParts.length - 1]];
                        } else if (tParts.length === 2) {
                            [tSchema, tName] = [tParts[0], tParts[1]];
                        } else {
                            tName = tParts[0];
                        }
                        if (db !== "*" && db.toLowerCase() !== tDb.toLowerCase()) return false;
                        if (schema !== "*" && schema.toLowerCase() !== tSchema.toLowerCase()) return false;
                        if (table !== "*" && table.toLowerCase() !== tName.toLowerCase()) return false;
                        return true;
                    }
                }
            }
            return false;
        });
    };

    const matchesGranularDatasources = (): boolean => {
        const allowedDatasources = scope.allowedDatasources || [];
        if (!allowedDatasources.length) return false;

        const tableParts = safeFullTableName.split('.');
        let tDb = '';
        let tSchema = '';
        let tName = '';

        if (tableParts.length === 3) {
            [tDb, tSchema, tName] = tableParts;
        } else if (tableParts.length === 2) {
            [tSchema, tName] = tableParts;
        } else {
            tName = tableParts[0];
        }

        return allowedDatasources.some((scopeStr) => {
            const parts = scopeStr.split(':').map((s) => s.trim());
            const ds = parts[0];
            const conn = parts[1];
            const db = parts[2];
            const schema = parts[3];
            const table = parts[4];

            if (ds.toLowerCase() !== (datasource || "").toLowerCase()) return false;
            if (!conn || conn === '*') return true;
            const cl = conn.toLowerCase();
            if (cl !== safeConnectionName.toLowerCase() && (!di || cl !== di)) return false;

            if (!db || db === '*') return true;

            if (db.toLowerCase() !== tDb.toLowerCase() && !(db === '(default)' && !tDb)) return false;

            if (!schema || schema === '*') return true;
            if (schema.toLowerCase() !== tSchema.toLowerCase() && !(schema === '(default)' && !tSchema)) return false;

            if (!table || table === '*') return true;
            return table.toLowerCase() === tName.toLowerCase();
        });
    };

    // Align with backend `table_allowed`: union explicit table tokens with wizard paths stored under allowedDatasources.
    if (matchesAllowedTables()) return true;
    return matchesGranularDatasources();
}

/**
 * Safely decodes a JWT payload without an external library.
 */
export function decodeJwtPayload(token: string): any {
    try {
        const parts = token.split('.');
        if (parts.length !== 3) return null;
        
        const payload = parts[1];
        // Use atob to decode base64 (handling URL-safe characters)
        const base64 = payload.replace(/-/g, '+').replace(/_/g, '/');
        const jsonPayload = decodeURIComponent(
            atob(base64)
                .split('')
                .map(c => '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2))
                .join('')
        );
        
        return JSON.parse(jsonPayload);
    } catch (e) {
        console.error('Failed to decode JWT:', e);
        return null;
    }
}

/**
 * Calculates remaining milliseconds until token expiry.
 */
export function getTokenExpiryMs(token: string | null): number | null {
    if (!token) return null;
    const payload = decodeJwtPayload(token);
    if (!payload || !payload.exp) return null;
    
    const expiryTime = payload.exp * 1000; // Convert to ms
    const currentTime = Date.now();
    
    return Math.max(0, expiryTime - currentTime);
}
