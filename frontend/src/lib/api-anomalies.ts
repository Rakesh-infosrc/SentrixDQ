import { apiGet, apiPostJson, apiPutJson, apiDelete } from "./api";

export type DatasourceType = "databricks" | "snowflake" | "bigquery";

export type AnomalyStatus = "OK" | "WARN" | "ALERT" | "ERROR" | "SUPPRESSED" | "SKIPPED";

export type ScheduleFrequency = "daily" | "hourly";

export interface AnomalyRuleSchedule {
  frequency: ScheduleFrequency;
  time?: string | null; // "HH:MM" format for daily
  cron?: string | null; // Cron expression (optional)
}

export interface AnomalyRuleCreate {
  table_name: string;
  datasource: DatasourceType;
  connection_id: string;
  schedule: AnomalyRuleSchedule;
  sql: string;
  metric_name: string;
  expected_min: number;
  expected_max: number;
  soft_margin_pct?: number;
  min_history_days?: number;
  day_of_week_baseline?: boolean;
  enable_recommendations?: boolean;
  enabled?: boolean;
  alert_channels?: Record<string, string>;
  meta?: Record<string, string>;

  // New AUTO Threshold fields
  threshold_mode?: "AUTO" | "MANUAL";
  manual_min?: number | null;
  manual_max?: number | null;
  training_window_days?: number;
  min_required_points?: number;
  sensitivity?: "LOW" | "MEDIUM" | "HIGH";
  exclude_anomalies_by_default?: boolean;
  allow_mark_as_normal?: boolean;
}

export interface AnomalyRuleUpdate {
  table_name?: string;
  datasource?: DatasourceType;
  connection_id?: string;
  schedule?: AnomalyRuleSchedule;
  sql?: string;
  metric_name?: string;
  expected_min?: number;
  expected_max?: number;
  soft_margin_pct?: number;
  min_history_days?: number;
  day_of_week_baseline?: boolean;
  enable_recommendations?: boolean;
  enabled?: boolean;
  alert_channels?: Record<string, string>;
  meta?: Record<string, string>;

  // New AUTO Threshold fields
  threshold_mode?: "AUTO" | "MANUAL";
  manual_min?: number | null;
  manual_max?: number | null;
  training_window_days?: number;
  min_required_points?: number;
  sensitivity?: "LOW" | "MEDIUM" | "HIGH";
  exclude_anomalies_by_default?: boolean;
  allow_mark_as_normal?: boolean;
}

export interface AnomalyRule {
  anomaly_rule_id: string;
  table_name: string;
  datasource: DatasourceType;
  connection_id: string;
  schedule: AnomalyRuleSchedule;
  sql: string;
  metric_name: string;
  expected_min: number;
  expected_max: number;
  soft_margin_pct: number;
  min_history_days: number;
  day_of_week_baseline: boolean;
  enable_recommendations: boolean;
  enabled: boolean;
  alert_channels: Record<string, string>;
  meta: Record<string, string>;

  // New AUTO Threshold fields
  threshold_mode: "AUTO" | "MANUAL";
  manual_min: number | null;
  manual_max: number | null;
  training_window_days: number;
  min_required_points: number;
  sensitivity: "LOW" | "MEDIUM" | "HIGH";
  exclude_anomalies_by_default: boolean;
  allow_mark_as_normal: boolean;

  last_trained_ts: string | null;
  last_threshold_low: number | null;
  last_threshold_high: number | null;

  created_at?: string | null;
  updated_at?: string | null;
}

export interface AnomalyObservation {
  observation_id: string;
  anomaly_rule_id: string;
  datasource: DatasourceType;
  metric_name: string;
  observed_value: number;
  expected_value?: number | null;
  expected_min: number;
  expected_max: number;
  status: AnomalyStatus;
  reason_code: string;
  recommendation_text?: string | null;
  z_score?: number | null;
  deviation_pct?: number | null;
  execution_ts: string;
  execution_duration_ms: number;
  details_json: Record<string, unknown>;

  // New fields
  table_name?: string;
  connection_id?: string;
  threshold_low?: number | null;
  threshold_high?: number | null;
  anomaly_score?: number | null;
  is_in_training_set: boolean;
  user_feedback: "MARKED_NORMAL" | "EXCLUDED" | null;
}

export interface AnomalyObservationSeries {
  ts: string;
  observed_value: number;
  expected_value?: number | null;
  threshold_low?: number | null;
  threshold_high?: number | null;
  status: AnomalyStatus;
  anomaly_score?: number | null;
  is_in_training_set: boolean;
  deviation_pct?: number | null;
  reason_code?: string;
}

export interface AnomalyTestResult {
  observed_value: number;
  status: AnomalyStatus;
  reason_code: string;
  recommendation_text?: string | null;
  z_score?: number | null;
  deviation_pct?: number | null;
  details_json: Record<string, unknown>;
}

export interface AnomalyRuleSummaryItem {
  anomaly_rule_id: string;
  metric_name: string;
  table_name: string;
  datasource: string;
  latest_status: string;
  latest_ts?: string | null;
  latest_observed_value?: number | null;
}

export interface AnomalyDashboardSummary {
  active_alerts_count: number;
  last_24h_alerts: AnomalyObservation[];
  rules_summary: AnomalyRuleSummaryItem[];
}

// API Functions

export async function listAnomalyRules(datasource?: DatasourceType, connectionIds?: string[] | null): Promise<AnomalyRule[]> {
  const params = new URLSearchParams();
  if (datasource) params.set("datasource", datasource);
  if (connectionIds) {
    connectionIds.forEach(id => params.append("connection_id", id));
  }
  const q = params.toString();
  const url = q ? `/anomaly-rules?${q}` : "/anomaly-rules";
  return apiGet<AnomalyRule[]>(url);
}

export async function getAnomalyRule(ruleId: string, datasource?: DatasourceType): Promise<AnomalyRule> {
  const url = datasource ? `/anomaly-rules/${ruleId}?datasource=${datasource}` : `/anomaly-rules/${ruleId}`;
  return apiGet<AnomalyRule>(url);
}

export async function createAnomalyRule(payload: AnomalyRuleCreate): Promise<AnomalyRule> {
  return apiPostJson<AnomalyRule>("/anomaly-rules", payload);
}

export async function updateAnomalyRule(ruleId: string, payload: AnomalyRuleUpdate, datasource?: DatasourceType): Promise<AnomalyRule> {
  const url = datasource ? `/anomaly-rules/${ruleId}?datasource=${datasource}` : `/anomaly-rules/${ruleId}`;
  return apiPutJson<AnomalyRule>(url, payload);
}

export async function deleteAnomalyRule(ruleId: string, datasource: DatasourceType): Promise<void> {
  return apiDelete(`/anomaly-rules/${ruleId}?datasource=${datasource}`);
}

export async function testAnomalyRule(ruleId: string, datasource?: DatasourceType, connectionId?: string): Promise<AnomalyTestResult> {
  const params = new URLSearchParams();
  if (datasource) params.set("datasource", datasource);
  if (connectionId) params.set("connection_id", connectionId);
  const q = params.toString();
  const url = q ? `/anomaly-rules/${ruleId}/test?${q}` : `/anomaly-rules/${ruleId}/test`;
  return apiPostJson<AnomalyTestResult>(url, {});
}

export async function testUnsavedAnomalyRule(payload: AnomalyRuleCreate, connectionId: string): Promise<AnomalyTestResult> {
  return apiPostJson<AnomalyTestResult>(`/anomaly-rules/test-unsaved?connection_id=${encodeURIComponent(connectionId)}`, payload);
}

export async function runAnomalyRuleNow(ruleId: string): Promise<AnomalyObservation> {
  return apiPostJson<AnomalyObservation>(`/anomaly-rules/${ruleId}/run-now`, {});
}

export async function getObservations(ruleId: string, days: number = 7): Promise<AnomalyObservationSeries[]> {
  return apiGet<AnomalyObservationSeries[]>(`/anomaly-rules/${ruleId}/observations?days=${days}`);
}

export async function getLatestObservation(ruleId: string): Promise<AnomalyObservation> {
  return apiGet<AnomalyObservation>(`/anomaly-rules/${ruleId}/observations/latest`);
}

export async function getAnomalySummary(connectionIds?: string[] | null): Promise<AnomalyDashboardSummary> {
  const params = new URLSearchParams();
  if (connectionIds) {
    connectionIds.forEach(id => params.append("connection_id", id));
  }
  const q = params.toString();
  const url = q ? `/anomaly-rules/dashboard/summary?${q}` : "/anomaly-rules/dashboard/summary";
  return apiGet<AnomalyDashboardSummary>(url);
}

// New Training Control APIs

export interface AnomalyThresholdResponse {
  threshold_low: number | null;
  threshold_high: number | null;
  last_trained_ts: string | null;
  sensitivity: string;
  model_meta: Record<string, any>;
}

export async function getRuleThresholds(ruleId: string): Promise<AnomalyThresholdResponse> {
  return apiGet<AnomalyThresholdResponse>(`/anomaly-rules/${ruleId}/thresholds`);
}

export async function updateTrainingExclusions(ruleId: string, start_ts: string, end_ts: string, action: "ADD" | "REMOVE"): Promise<any> {
  return apiPostJson(`/anomaly-rules/${ruleId}/training/exclusions`, { start_ts, end_ts, action });
}

export async function markObservationNormal(observationId: string): Promise<any> {
  return apiPostJson(`/anomaly-rules/observations/${observationId}/mark-normal`, {});
}

export async function excludeObservationFromTraining(observationId: string): Promise<any> {
  return apiPostJson(`/anomaly-rules/observations/${observationId}/exclude-from-training`, {});
}

export interface TrainingPoint {
  ts: string;
  value: number;
  is_included: boolean;
  reason: string | null;
}

export interface AnomalyTrainingPreviewResponse {
  points: TrainingPoint[];
  training_window_days: number;
  min_required_points: number;
}

export async function getTrainingPreview(ruleId: string, days: number = 30): Promise<AnomalyTrainingPreviewResponse> {
  return apiGet<AnomalyTrainingPreviewResponse>(`/anomaly-rules/${ruleId}/training/preview?days=${days}`);
}
