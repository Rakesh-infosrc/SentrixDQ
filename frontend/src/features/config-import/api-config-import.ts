import { apiPostJson } from "@/lib/api";
import type {
  DuplicateAction,
  ImportCommitResponse,
  ImportFormat,
  ImportPreviewResponse,
  RuleOverride,
} from "./types";

export type ConfigImportPayload = {
  datasource: string;
  table_name: string;
  config_text: string;
  format: ImportFormat;
  connection_id?: string | null;
  table_columns?: string[] | null;
  merge?: boolean;
  rules_overrides?: RuleOverride[];
  resolutions?: { rule_name: string; action: DuplicateAction }[];
};

export function previewConfigImport(payload: ConfigImportPayload): Promise<ImportPreviewResponse> {
  return apiPostJson<ImportPreviewResponse>("/tables/config/import/preview", payload);
}

export function commitConfigImport(payload: ConfigImportPayload): Promise<ImportCommitResponse> {
  return apiPostJson<ImportCommitResponse>("/tables/config/import", payload);
}
