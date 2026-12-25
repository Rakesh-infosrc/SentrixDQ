import React, { useState, useEffect } from 'react';
import { apiGet } from '@/lib/api';
import { listConnectionDashboards } from '@/lib/api-integrations-connections';
import { isBiDatasource } from '@/features/integrations/config';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Checkbox } from '@/components/ui/checkbox';
import { Badge } from '@/components/ui/badge';
import { Loader2, Plus, Info, Shield, Database, Layers, Table2, LayoutDashboard } from 'lucide-react';
import { toast } from 'sonner';
import { ScrollArea } from '@/components/ui/scroll-area';

interface Connection {
    id: string;
    connection_name: string;
    test_status: string;
    scope_enabled?: boolean;
    allowed_databases?: string[];
    allowed_schemas?: string[];
}

interface VisibleTable {
    name?: string;
    table_name?: string;
    catalog?: string;
    database?: string;
    schema?: string;
}

interface Dashboard {
    id?: string;
    dashboard_id?: string;
    value?: string;
    title?: string;
    label?: string;
    name?: string;
}

const LEGACY_DASHBOARD_PLATFORMS = new Set(['databricks', 'looker', 'bigquery', 'bq']);

function normalizeDashboards(raw: Dashboard[]): Dashboard[] {
    return (raw || []).map((d) => {
        const id = String(d.id || d.dashboard_id || d.value || '').trim();
        const title = String(d.title || d.label || d.name || id).trim();
        return { id, dashboard_id: id, value: id, title, label: title, name: title };
    }).filter((d) => d.id);
}

interface GranularScopeWizardProps {
    onScopeAdded: (scope: string) => void;
}

const PLATFORMS = ['snowflake', 'databricks', 'bigquery'];

export function GranularScopeWizard({ onScopeAdded }: GranularScopeWizardProps) {
    const [platform, setPlatform] = useState<string>('');
    const [connections, setConnections] = useState<Connection[]>([]);
    const [selectedConnection, setSelectedConnection] = useState<string>('');
    const [isLoading, setIsLoading] = useState(false);
    const [dashboards, setDashboards] = useState<Dashboard[]>([]);
    const [isDashboardsLoading, setIsDashboardsLoading] = useState(false);
    const [dashboardError, setDashboardError] = useState<string | null>(null);

    // Scope-based catalog data: organized as { database -> { schema -> table[] } }
    const [catalogTree, setCatalogTree] = useState<
        Record<string, Record<string, string[]>>
    >({});
    const [selectedItems, setSelectedItems] = useState<Set<string>>(new Set());

    // Fetch connections when platform changes
    useEffect(() => {
        if (!platform) return;
        setConnections([]);
        setSelectedConnection('');
        setCatalogTree({});
        setDashboards([]);
        setSelectedItems(new Set());

        setIsLoading(true);
        apiGet<{ connections: Connection[] }>(`/integrations/${platform}/connections`)
            .then(res => {
                const active = res.connections.filter(c => c.test_status === 'connected');
                setConnections(active);
                if (active.length === 0) {
                    toast.warning(`No active/tested connections found for ${platform}`);
                }
            })
            .catch(err => toast.error(`Failed to fetch connections: ${err.message}`))
            .finally(() => setIsLoading(false));
    }, [platform]);

    // Fetch scoped visible tables and dashboards when connection changes
    useEffect(() => {
        if (!platform || !selectedConnection) return;
        setCatalogTree({});
        setDashboards([]);
        setSelectedItems(new Set());

        setIsLoading(true);
        // Fetch tables
        apiGet<{ tables?: VisibleTable[] }>(
            `/integrations/${platform}/connections/${selectedConnection}/visible-tables`
        )
            .then(res => {
                const tables = res.tables || [];
                const tree: Record<string, Record<string, string[]>> = {};
                for (const t of tables) {
                    const tName = t.name || t.table_name || '';
                    if (!tName) continue;
                    let db = (t.catalog || t.database || '').trim();
                    let schema = (t.schema || '').trim();
                    if (!db && !schema && tName.includes('.')) {
                        const parts = tName.split('.');
                        if (parts.length >= 3) { db = parts[0]; schema = parts[1]; }
                        else if (parts.length === 2) { schema = parts[0]; }
                    }
                    const dbKey = db || '(default)';
                    const schemaKey = schema || '(default)';
                    const shortTable = tName.includes('.') ? tName.split('.').pop()! : tName;
                    if (!tree[dbKey]) tree[dbKey] = {};
                    if (!tree[dbKey][schemaKey]) tree[dbKey][schemaKey] = [];
                    if (!tree[dbKey][schemaKey].includes(shortTable)) {
                        tree[dbKey][schemaKey].push(shortTable);
                    }
                }
                for (const db of Object.keys(tree)) {
                    for (const schema of Object.keys(tree[db])) {
                        tree[db][schema].sort();
                    }
                }
                setCatalogTree(tree);
                if (Object.keys(tree).length === 0) {
                    toast.info('No scoped tables found. Set up scope in the Integration tab first.');
                }
            })
            .catch(err => toast.error(`Failed to fetch scoped tables: ${err.message}`))
            .finally(() => setIsLoading(false));

        const loadDashboards = async () => {
            if (!LEGACY_DASHBOARD_PLATFORMS.has(platform) && !isBiDatasource(platform)) {
                setDashboards([]);
                setDashboardError(null);
                return;
            }
            setIsDashboardsLoading(true);
            setDashboardError(null);
            try {
                let items: Dashboard[] = [];
                let errMsg: string | null = null;
                if (isBiDatasource(platform)) {
                    const res = await listConnectionDashboards(platform, selectedConnection, 90000);
                    items = normalizeDashboards(res.dashboards || []);
                    errMsg = res.error;
                } else {
                    const res = await apiGet<Dashboard[]>(
                        `/kpi/dashboards?datasource=${encodeURIComponent(platform)}&connection_id=${encodeURIComponent(selectedConnection)}&for_scope_setup=true`,
                        90000,
                    );
                    items = normalizeDashboards(Array.isArray(res) ? res : []);
                }
                setDashboards(items);
                if (!items.length && !errMsg) {
                    errMsg = 'No dashboards returned. Check credentials and API access.';
                }
                setDashboardError(errMsg);
            } catch (err: unknown) {
                console.error('Dashboard fetch failed:', err);
                setDashboards([]);
                setDashboardError(err instanceof Error ? err.message : String(err));
            } finally {
                setIsDashboardsLoading(false);
            }
        };
        void loadDashboards();
    }, [selectedConnection, platform]);

    const toggleDatabase = (db: string) => {
        const dbKey = `db:${db}`;
        setSelectedItems(prev => {
            const next = new Set(prev);
            if (next.has(dbKey)) {
                for (const k of next) {
                    if (k === dbKey || k.startsWith(`schema:${db}:`) || k.startsWith(`table:${db}:`)) next.delete(k);
                }
            } else {
                next.add(dbKey);
                for (const k of next) {
                    if (k.startsWith(`schema:${db}:`) || k.startsWith(`table:${db}:`)) next.delete(k);
                }
            }
            return next;
        });
    };

    const toggleSchema = (db: string, schema: string) => {
        const schemaKey = `schema:${db}:${schema}`;
        setSelectedItems(prev => {
            const next = new Set(prev);
            if (next.has(schemaKey)) {
                for (const k of next) {
                    if (k === schemaKey || k.startsWith(`table:${db}:${schema}:`)) next.delete(k);
                }
            } else {
                next.add(schemaKey);
                for (const k of next) {
                    if (k.startsWith(`table:${db}:${schema}:`)) next.delete(k);
                }
                next.delete(`db:${db}`);
            }
            return next;
        });
    };

    const toggleTable = (db: string, schema: string, table: string) => {
        const tableKey = `table:${db}:${schema}:${table}`;
        setSelectedItems(prev => {
            const next = new Set(prev);
            if (next.has(tableKey)) { next.delete(tableKey); }
            else {
                next.add(tableKey);
                next.delete(`db:${db}`);
                next.delete(`schema:${db}:${schema}`);
            }
            return next;
        });
    };

    const toggleDashboard = (dashId: string) => {
        const dashKey = `dash:${dashId}`;
        setSelectedItems(prev => {
            const next = new Set(prev);
            if (next.has(dashKey)) next.delete(dashKey);
            else next.add(dashKey);
            return next;
        });
    };

    const isDbSelected = (db: string) => selectedItems.has(`db:${db}`);
    const isSchemaSelected = (db: string, schema: string) =>
        selectedItems.has(`db:${db}`) || selectedItems.has(`schema:${db}:${schema}`);
    const isTableSelected = (db: string, schema: string, table: string) =>
        selectedItems.has(`db:${db}`) ||
        selectedItems.has(`schema:${db}:${schema}`) ||
        selectedItems.has(`table:${db}:${schema}:${table}`);
    const isDashSelected = (dashId: string) => selectedItems.has(`dash:${dashId}`);

    const handleAddScopes = () => {
        if (!platform || selectedItems.size === 0) return;
        // Always embed integration connection **id** (not display name). Names like "Gokul's DBX"
        // are easy to mistype elsewhere ("Gokul DBX"); UUIDs match RBAC and visible-tables reliably.
        const connKey = selectedConnection;
        for (const key of selectedItems) {
            if (key.startsWith('db:')) {
                onScopeAdded(`${platform}:${connKey}:${key.slice(3)}:*:*`);
            } else if (key.startsWith('schema:')) {
                const [db, schema] = key.slice(7).split(':');
                onScopeAdded(`${platform}:${connKey}:${db}:${schema}:*`);
            } else if (key.startsWith('table:')) {
                const [db, schema, table] = key.slice(6).split(':');
                onScopeAdded(`${platform}:${connKey}:${db}:${schema}:${table}`);
            } else if (key.startsWith('dash:')) {
                onScopeAdded(`dashboard:${platform}:${connKey}:${key.slice(5)}`);
            }
        }
        setSelectedItems(new Set());
        toast.success('Scope paths added');
    };

    const dbNames = Object.keys(catalogTree).sort();

    return (
        <div className="rounded-lg border bg-card p-4 space-y-4">
            <div className="flex items-center gap-2 mb-2">
                <Shield className="h-4 w-4 text-primary" />
                <h4 className="text-sm font-semibold">Granular Scope Builder</h4>
            </div>

            <div className="grid grid-cols-2 gap-4">
                <div className="space-y-1.5">
                    <Label className="text-[10px] text-muted-foreground uppercase tracking-wider">Platform</Label>
                    <Select value={platform} onValueChange={setPlatform}>
                        <SelectTrigger className="h-9 text-xs">
                            <SelectValue placeholder="Select Platform" />
                        </SelectTrigger>
                        <SelectContent>
                            {PLATFORMS.map(p => <SelectItem key={p} value={p} className="capitalize">{p}</SelectItem>)}
                        </SelectContent>
                    </Select>
                </div>

                <div className="space-y-1.5">
                    <Label className="text-[10px] text-muted-foreground uppercase tracking-wider">Connection</Label>
                    <Select
                        value={selectedConnection}
                        onValueChange={setSelectedConnection}
                        disabled={!platform || connections.length === 0}
                    >
                        <SelectTrigger className="h-9 text-xs">
                            <SelectValue placeholder={isLoading ? "Loading..." : "Select Connection"} />
                        </SelectTrigger>
                        <SelectContent>
                            {connections.map(c => <SelectItem key={c.id} value={c.id}>{c.connection_name}</SelectItem>)}
                        </SelectContent>
                    </Select>
                </div>
            </div>

            {/* Catalog / Schema / Table tree */}
            {selectedConnection && !isLoading && dbNames.length > 0 && (
                <div className="animate-in fade-in slide-in-from-top-2 duration-300">
                    <Label className="text-[10px] text-muted-foreground uppercase tracking-wider mb-2 block">
                        Scoped Catalogs, Schemas & Tables
                    </Label>
                    <div className="max-h-[200px] overflow-y-auto rounded-md border bg-muted/10 p-2">
                        <div className="space-y-1">
                            {dbNames.map(db => {
                                const schemas = Object.keys(catalogTree[db]).sort();
                                const dbChecked = isDbSelected(db);
                                return (
                                    <div key={db} className="space-y-0.5">
                                        <div className="flex items-center gap-2 py-1 px-1 rounded hover:bg-muted/40 transition-colors">
                                            <Checkbox
                                                checked={!!dbChecked}
                                                onCheckedChange={() => toggleDatabase(db)}
                                            />
                                            <Database className="h-3.5 w-3.5 text-primary shrink-0" />
                                            <span className="text-xs font-medium">{db}</span>
                                            <span className="text-[9px] text-muted-foreground ml-auto">
                                                {schemas.length} schema{schemas.length !== 1 ? 's' : ''}
                                            </span>
                                        </div>

                                        {!dbChecked && schemas.map(schema => {
                                            const tables = catalogTree[db][schema];
                                            const schemaChecked = isSchemaSelected(db, schema);
                                            return (
                                                <div key={`${db}.${schema}`} className="ml-5 space-y-0.5">
                                                    <div className="flex items-center gap-2 py-0.5 px-1 rounded hover:bg-muted/40 transition-colors">
                                                        <Checkbox
                                                            checked={!!schemaChecked}
                                                            onCheckedChange={() => toggleSchema(db, schema)}
                                                        />
                                                        <Layers className="h-3 w-3 text-chart-1 shrink-0" />
                                                        <span className="text-[11px]">{schema}</span>
                                                        <span className="text-[9px] text-muted-foreground ml-auto">
                                                            {tables.length} table{tables.length !== 1 ? 's' : ''}
                                                        </span>
                                                    </div>

                                                    {!schemaChecked && tables.map(table => (
                                                        <div
                                                            key={`${db}.${schema}.${table}`}
                                                            className="flex items-center gap-2 py-0.5 px-1 ml-5 rounded hover:bg-muted/40 transition-colors"
                                                        >
                                                            <Checkbox
                                                                checked={!!isTableSelected(db, schema, table)}
                                                                onCheckedChange={() => toggleTable(db, schema, table)}
                                                            />
                                                            <Table2 className="h-3 w-3 text-chart-2 shrink-0" />
                                                            <span className="text-[11px] text-muted-foreground">{table}</span>
                                                        </div>
                                                    ))}
                                                </div>
                                            );
                                        })}
                                    </div>
                                );
                            })}
                        </div>
                    </div>
                </div>
            )}

            {/* Dashboards section */}
            {selectedConnection && isDashboardsLoading && (
                <div className="flex items-center gap-2 py-2 text-muted-foreground">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    <span className="text-xs">Loading dashboards...</span>
                </div>
            )}
            {selectedConnection && !isDashboardsLoading && dashboardError && dashboards.length === 0 && (
                <p className="text-[10px] text-amber-700">{dashboardError}</p>
            )}
            {selectedConnection && !isDashboardsLoading && dashboards.length > 0 && (
                <div className="animate-in fade-in slide-in-from-top-2 duration-300">
                    <Label className="text-[10px] text-muted-foreground uppercase tracking-wider mb-2 block">
                        Scoped Dashboards
                    </Label>
                    <div className="max-h-[150px] overflow-y-auto rounded-md border bg-muted/10 p-2">
                        <div className="space-y-1">
                            {dashboards.map(dash => {
                                const dashId = dash.id || dash.dashboard_id || dash.value || '';
                                const dashTitle = dash.title || dash.label || dash.name || dashId;
                                return (
                                    <div key={dashId} className="flex items-center gap-2 py-1 px-1 rounded hover:bg-muted/40 transition-colors">
                                        <Checkbox
                                            checked={!!isDashSelected(dashId)}
                                            onCheckedChange={() => toggleDashboard(dashId)}
                                        />
                                        <LayoutDashboard className="h-3.5 w-3.5 text-indigo-500 shrink-0" />
                                        <span className="text-xs font-medium truncate" title={dashTitle}>{dashTitle}</span>
                                    </div>
                                );
                            })}
                        </div>
                    </div>
                </div>
            )}

            {selectedConnection && (isLoading || isDashboardsLoading) && (!dbNames.length && !dashboards.length) && (
                <div className="flex items-center justify-center gap-2 py-6 text-muted-foreground">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    <span className="text-xs">Loading scoped assets...</span>
                </div>
            )}

            {selectedConnection && !isLoading && !isDashboardsLoading && dbNames.length === 0 && dashboards.length === 0 && (
                <div className="text-center py-4 text-muted-foreground">
                    <p className="text-xs">No scoped assets found for this connection.</p>
                    <p className="text-[10px] mt-1 italic">Set up scope in the Integration tab first.</p>
                </div>
            )}

            <Button
                onClick={handleAddScopes}
                disabled={!platform || selectedItems.size === 0 || isLoading || isDashboardsLoading}
                variant="secondary"
                className="w-full text-xs h-9"
                type="button"
            >
                <Plus className="h-3 w-3 mr-2" />
                Add Selected to Entitlements ({selectedItems.size})
            </Button>

            <p className="text-[10px] text-muted-foreground flex items-start gap-1 p-1 italic">
                <Info className="h-3 w-3 mt-0.5 shrink-0" />
                Scopes store the connection id (not the label) so they stay stable if you rename the integration. Select databases for broad access, or drill down to schemas/tables. Dashboard access is available for supported platforms.
            </p>
        </div>
    );
}
