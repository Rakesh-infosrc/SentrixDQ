import type { User } from '@/contexts/AuthContext';

/** Databricks App workspace-native mode (no PAT / manual onboarding). */
export const DATABRICKS_NATIVE_BUILD = import.meta.env.VITE_DATABRICKS_NATIVE === 'true';

/** Databricks-only shell — single datasource, no legacy multi-cloud UI. Default on. */
export const DATABRICKS_ONLY_DEMO =
    import.meta.env.VITE_DATABRICKS_ONLY !== 'false' || DATABRICKS_NATIVE_BUILD;

/** Client preview — skip login. Set VITE_DISABLE_AUTH=false to require sign-in. */
export const AUTH_DISABLED = import.meta.env.VITE_DISABLE_AUTH !== 'false';

/** True when login should be skipped (demo bypass or Databricks workspace identity). */
export function shouldSkipLocalAuth(isWorkspaceNative: boolean): boolean {
    return AUTH_DISABLED || isWorkspaceNative || DATABRICKS_NATIVE_BUILD;
}

/** Dashboard shows table assets only (no incidents, applications, or extra nav). */
export const DASHBOARD_ASSETS_ONLY = import.meta.env.VITE_DASHBOARD_ASSETS_ONLY !== 'false';

/** Warehouse datasources — Databricks + AWS/Serving Connectors. */
export const INTEGRATION_DATASOURCES = ['databricks', 'aws_athena', 'clickhouse', 'postgresql'] as const;

export type IntegrationDatasource = (typeof INTEGRATION_DATASOURCES)[number];

export const DEFAULT_DATASOURCE = (INTEGRATION_DATASOURCES[0] ?? 'databricks') as 'databricks';

/** In-app routes exposed in the demo shell (sidebar + search). */
export const DEMO_APP_ROUTES = ['/dashboard', '/tables', '/alerts', '/integrations'] as const;

export const DEMO_USER: User = {
    userId: 'demo-user',
    username: 'demo-admin',
    role: 'SUPER_ADMIN',
    allowedDatasources: [...INTEGRATION_DATASOURCES],
    allowedConnections: ['*'],
    allowedTables: ['*'],
    allowedDashboards: ['*'],
    assignedApplicationIds: [],
    myApplications: [],
};
