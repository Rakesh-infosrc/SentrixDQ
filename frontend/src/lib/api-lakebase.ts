import { apiDelete, apiGet, apiPostJson } from "@/lib/api";

export interface LakebaseBranch {
  name: string;
  branch_id: string;
  is_default: boolean;
  source_branch?: string | null;
  current_state?: string;
  expire_time?: string;
  create_time?: string;
}

export interface LakebaseStatus {
  status: "ok" | "error" | "unconfigured";
  configured: boolean;
  active_branch: string;
  project_id?: string | null;
  branch?: string | null;
  database?: string | null;
  pg_version?: string | null;
  latency_ms?: number | null;
  error?: string | null;
}

export interface LakebaseBranchListResponse {
  configured: boolean;
  active_branch: string;
  branches: LakebaseBranch[];
}

export interface LakebaseDiffResponse {
  source_branch: string;
  target_branch: string;
  has_changes: boolean;
  table_changes_count: number;
  action_changes_count: number;
  table_diffs: Array<{
    datasource: string;
    table_name: string;
    connection_id?: string;
    change_type: string;
    added_rules: Array<Record<string, unknown>>;
    modified_rules: Array<Record<string, unknown>>;
    removed_rules: Array<Record<string, unknown>>;
  }>;
  action_diffs: Array<{
    action_id: string;
    name?: string;
    change_type: string;
  }>;
}

export interface LakebaseAuditItem {
  audit_id: string;
  actor: string;
  action: string;
  source_branch: string;
  target_branch: string;
  details_json?: Record<string, unknown>;
  created_at: string;
}

export function getLakebaseStatus(branch?: string): Promise<LakebaseStatus> {
  const qs = branch ? `?branch=${encodeURIComponent(branch)}` : "";
  return apiGet<LakebaseStatus>(`/lakebase/status${qs}`);
}

export function listLakebaseBranches(): Promise<LakebaseBranchListResponse> {
  return apiGet<LakebaseBranchListResponse>("/lakebase/branches");
}

export function createLakebaseBranch(payload: {
  branch_id: string;
  source_branch?: string;
  ttl_seconds?: number | null;
}): Promise<{ branch_id: string; source_branch: string; endpoint_name: string; ttl_seconds?: number | null }> {
  return apiPostJson("/lakebase/branches", payload);
}

export function deleteLakebaseBranch(branchId: string): Promise<{ deleted: boolean; branch_id: string }> {
  return apiDelete(`/lakebase/branches/${encodeURIComponent(branchId)}`);
}

export function diffLakebaseBranch(branchId: string, base = "production"): Promise<LakebaseDiffResponse> {
  return apiGet<LakebaseDiffResponse>(
    `/lakebase/branches/${encodeURIComponent(branchId)}/diff?base=${encodeURIComponent(base)}`,
  );
}

export function promoteLakebaseBranch(
  branchId: string,
  targetBranch = "production",
): Promise<{
  promoted: boolean;
  source_branch: string;
  target_branch: string;
  promoted_tables: number;
  promoted_actions: number;
  audit_id: string;
}> {
  return apiPostJson(`/lakebase/branches/${encodeURIComponent(branchId)}/promote`, {
    target_branch: targetBranch,
  });
}

export function getLakebaseAudit(limit = 20): Promise<{ items: LakebaseAuditItem[] }> {
  return apiGet<{ items: LakebaseAuditItem[] }>(`/lakebase/audit?limit=${limit}`);
}
