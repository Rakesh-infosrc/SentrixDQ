import { apiPostForm, apiPostJson } from "@/lib/api";
import type { SuggestRulesGenerateResp, SuggestedRule } from "./types";
import { suggestedRuleToBatchPayload } from "./schema-utils";

export type SuggestRulesGenerateParams = {
  file: File;
  tableName: string;
  datasource: string;
  connectionId?: string | null;
  tableColumns: string[];
};

export function suggestRulesGenerate(params: SuggestRulesGenerateParams): Promise<SuggestRulesGenerateResp> {
  const form = new FormData();
  form.append("file", params.file);
  form.append("table_name", params.tableName);
  form.append("datasource", params.datasource);
  if (params.connectionId) {
    form.append("connection_id", params.connectionId);
  }
  if (params.tableColumns.length > 0) {
    form.append("table_columns", JSON.stringify(params.tableColumns));
  }
  return apiPostForm<SuggestRulesGenerateResp>("/ai/rules/generate", form);
}

export type AddSuggestedRulesParams = {
  datasource: string;
  tableName: string;
  connectionId?: string | null;
  rules: SuggestedRule[];
};

export function addSuggestedRulesToTable(params: AddSuggestedRulesParams): Promise<{ status: string; count: number }> {
  const rulesList = params.rules.map(suggestedRuleToBatchPayload);
  return apiPostJson<{ status: string; count: number }>(
    `/tables/${params.datasource}/${encodeURIComponent(params.tableName)}/rules/batch`,
    { rules: rulesList, connection_id: params.connectionId ?? undefined },
  );
}

export function profileLiveTable(params: {
  tableName: string;
  datasource: string;
  connectionId?: string | null;
  sampleLimit?: number;
}): Promise<SuggestRulesGenerateResp> {
  return apiPostJson<SuggestRulesGenerateResp>("/ai/rules/profile-live", {
    table_name: params.tableName,
    datasource: params.datasource,
    connection_id: params.connectionId ?? undefined,
    sample_limit: params.sampleLimit ?? 5000,
  });
}

export function generateRulesFromPrompt(params: {
  prompt: string;
  tableName: string;
  datasource: string;
  connectionId?: string | null;
  columns?: string[];
}): Promise<SuggestRulesGenerateResp> {
  return apiPostJson<SuggestRulesGenerateResp>("/ai/rules/from-prompt", {
    prompt: params.prompt,
    table_name: params.tableName,
    datasource: params.datasource,
    connection_id: params.connectionId ?? undefined,
    columns: params.columns ?? [],
  });
}

export function importOdcsContract(params: {
  contractText: string;
  tableName?: string | null;
  columns?: string[];
}): Promise<SuggestRulesGenerateResp & { contract_name?: string; version?: string; rules_count?: number }> {
  return apiPostJson("/ai/contracts/odcs/import", {
    contract_text: params.contractText,
    table_name: params.tableName ?? undefined,
    columns: params.columns ?? [],
  });
}
