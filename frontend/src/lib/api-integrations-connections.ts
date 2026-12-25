/**
 * API client for enterprise integrations connections.
 * Multiple connections per datasource, test gate, scope, visible-tables.
 */

import {
  apiDelete,
  apiGet,
  apiPostJson,
  apiPutJson,
} from "@/lib/api";

export type Datasource =
  | "databricks"
  | "aws_athena"
  | "clickhouse"
  | "postgresql"
  | "snowflake"
  | "bigquery"
  | "aws";

export type BiDatasource =
  | "bi_databricks_dashboards"
  | "bi_looker"
  | "bi_looker_studio"
  | "bi_powerbi"
  | "bi_tableau";

export type IntegrationDatasource = Datasource | BiDatasource;

export interface Connection {
  id: string;
  datasource: string;
  connection_name: string;
  environment: string;
  region?: string | null;
  description?: string | null;
  owner_team?: string | null;
  created_at: string;
  updated_at: string;
  last_tested_at?: string | null;
  test_status: "not_tested" | "connected" | "failed";
  test_latency_ms?: number | null;
  test_error?: string | null;
  scope_enabled: boolean;
  allowed_databases: string[];
  allowed_schemas: string[];
  allowed_tables?: string[];
  allowed_dashboards?: string[];
  is_active: boolean;
  s3_root?: string | null;
  storage_mode?: string | null;
  catalog_name?: string | null;
  updated_by?: string | null;
}

export interface ConnectionStage {
  id: string;
  label: string;
  status: "pending" | "running" | "passed" | "failed" | "warning" | "skipped";
  detail?: string | null;
}

export interface ConnectionRemediation {
  title: string;
  steps: string[];
  failed_stage: string;
}

export interface ConnectionCreatePayload {
  connection_name: string;
  environment: string;
  region?: string | null;
  description?: string | null;
  owner_team?: string | null;
  s3_root?: string | null;
}

export interface ConnectionUpdatePayload {
  connection_name?: string;
  environment?: string;
  region?: string | null;
  description?: string | null;
  owner_team?: string | null;
  s3_root?: string | null;
}

export interface ScopePayload {
  scope_enabled: boolean;
  allowed_databases: string[];
  allowed_schemas: string[];
  allowed_tables?: string[];
  allowed_dashboards?: string[];
}


export interface VisibleTable {
  table_name: string;
  schema?: string;
  name?: string;
  catalog?: string;
  database?: string;
}

const base = (datasource: string) => `/integrations/${encodeURIComponent(datasource)}`;
const connPath = (datasource: string, connectionId: string) =>
  `${base(datasource)}/connections/${encodeURIComponent(connectionId)}`;

export function listConnections(datasource: Datasource | string, timeoutMs?: number): Promise<{ datasource: string; connections: Connection[] }> {
  return apiGet(`${base(datasource)}/connections`, timeoutMs);
}

export function createConnection(
  datasource: Datasource | string,
  payload: ConnectionCreatePayload
): Promise<Connection> {
  return apiPostJson(`${base(datasource)}/connections`, payload);
}

export function getConnection(
  datasource: Datasource | string,
  connectionId: string,
  timeoutMs?: number
): Promise<Connection> {
  return apiGet(connPath(datasource, connectionId), timeoutMs);
}

export function updateConnection(
  datasource: Datasource | string,
  connectionId: string,
  payload: ConnectionUpdatePayload
): Promise<Connection> {
  return apiPutJson(connPath(datasource, connectionId), payload);
}

export function deleteConnection(
  datasource: Datasource | string,
  connectionId: string
): Promise<{ status: string; connection_id: string }> {
  return apiDelete(connPath(datasource, connectionId));
}

export function saveConnectionCredentials(
  datasource: Datasource | string,
  connectionId: string,
  payload: { payload: Record<string, unknown> }
): Promise<{ status: string; message: string }> {
  return apiPostJson(connPath(datasource, connectionId) + "/credentials", payload, 15000);
}

export function testConnection(
  datasource: Datasource | string,
  connectionId: string,
  payload?: { payload?: Record<string, unknown> }
): Promise<{
  status: "success" | "failed";
  message: string;
  latency_ms?: number | null;
  last_tested_ts?: string | null;
  catalog_name?: string;
  s3_root?: string;
  provisioning_status?: "ready" | "failed" | "skipped";
  provisioning_message?: string;
  stages?: ConnectionStage[];
  remediation?: ConnectionRemediation;
}> {
  return apiPostJson(connPath(datasource, connectionId) + "/test", payload ?? {}, 150000);
}

export function listDatabases(
  datasource: Datasource | string,
  connectionId: string,
  timeoutMs?: number
): Promise<{ datasource: string; connection_id: string; databases: string[] }> {
  return apiGet(connPath(datasource, connectionId) + "/databases", timeoutMs ?? 45_000);
}

export function listSchemas(
  datasource: Datasource | string,
  connectionId: string,
  database: string,
  timeoutMs?: number
): Promise<{ datasource: string; connection_id: string; database: string; schemas: string[] }> {
  return apiGet(
    connPath(datasource, connectionId) + "/schemas?database=" + encodeURIComponent(database),
    timeoutMs
  );
}

export function listTables(
  datasource: Datasource | string,
  connectionId: string,
  database: string,
  schema?: string | null,
  timeoutMs?: number
): Promise<{ datasource: string; connection_id: string; database: string; schema: string | null; tables: string[]; count: number }> {
  const params = new URLSearchParams({ database });
  if (schema) params.set("schema", schema);
  return apiGet(connPath(datasource, connectionId) + "/tables?" + params.toString(), timeoutMs);
}

export function getScope(
  datasource: Datasource | string,
  connectionId: string,
  timeoutMs?: number
): Promise<ScopePayload> {
  return apiGet(connPath(datasource, connectionId) + "/scope", timeoutMs);
}

export function saveScope(
  datasource: Datasource | string,
  connectionId: string,
  payload: ScopePayload
): Promise<ScopePayload> {
  return apiPutJson(connPath(datasource, connectionId) + "/scope", payload);
}

export interface BiDashboardItem {
  id: string;
  value: string;
  label: string;
  title?: string;
  bi_source?: "looker" | "looker_studio";
}

export interface BiDashboardsResponse {
  looker: BiDashboardItem[];
  looker_studio: BiDashboardItem[];
  errors: { looker: string | null; looker_studio: string | null };
  configured: { looker: boolean; looker_studio: boolean };
}

export function listBiDashboards(
  connectionId: string,
  timeoutMs?: number
): Promise<BiDashboardsResponse> {
  return apiGet(
    `/integrations/bigquery/connections/${encodeURIComponent(connectionId)}/bi-dashboards`,
    timeoutMs
  );
}

export interface LookerStudioOAuthStatus {
  configured: boolean;
  connected: boolean;
  redirect_uri: string;
  scopes: string;
}

export function listConnectionDashboards(
  datasource: BiDatasource | string,
  connectionId: string,
  timeoutMs?: number
): Promise<{ dashboards: BiDashboardItem[]; error: string | null }> {
  return apiGet(
    `/integrations/${encodeURIComponent(datasource)}/connections/${encodeURIComponent(connectionId)}/dashboards`,
    timeoutMs
  );
}

export function getLookerStudioOAuthStatus(
  connectionId: string,
  datasource: BiDatasource | string = "bi_looker_studio",
  timeoutMs?: number
): Promise<LookerStudioOAuthStatus> {
  return apiGet(
    `/integrations/${encodeURIComponent(datasource)}/connections/${encodeURIComponent(connectionId)}/looker-studio/oauth/status`,
    timeoutMs
  );
}

export function startLookerStudioOAuth(
  connectionId: string,
  payload: { oauth_client_id?: string; oauth_client_secret?: string },
  datasource: BiDatasource | string = "bi_looker_studio"
): Promise<{ authorization_url: string; redirect_uri: string }> {
  return apiPostJson(
    `/integrations/${encodeURIComponent(datasource)}/connections/${encodeURIComponent(connectionId)}/looker-studio/oauth/start`,
    payload
  );
}

export function getVisibleTables(
  datasource: Datasource | string,
  connectionId: string,
  timeoutMs?: number
): Promise<{
  datasource: string;
  connection_id: string;
  tables: VisibleTable[];
  count: number;
  message?: string;
}> {
  return apiGet(connPath(datasource, connectionId) + "/visible-tables", timeoutMs);
}

export function activateConnection(
  datasource: Datasource | string,
  connectionId: string
): Promise<Connection> {
  return apiPostJson(connPath(datasource, connectionId) + "/activate", {});
}

export function deactivateConnection(
  datasource: Datasource | string,
  connectionId: string
): Promise<Connection> {
  return apiPostJson(connPath(datasource, connectionId) + "/deactivate", {});
}

export function getActiveConnectionId(
  datasource: Datasource | string
): Promise<{ datasource: string; active_connection_id: string | null }> {
  return apiGet(base(datasource) + "/active-connection");
}

/** Active connection plus test status. Use to gate visibility: only show data when is_tested is true. */
export function getActiveConnection(
  datasource: Datasource | string
): Promise<{
  datasource: string;
  active_connection_id: string | null;
  connection: Connection | null;
  is_tested: boolean;
}> {
  return apiGet(base(datasource) + "/active-connection");
}
