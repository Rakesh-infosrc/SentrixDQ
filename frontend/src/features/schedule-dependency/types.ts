export type DependencyTypeOption = {
  type: string;
  label: string;
  placeholder: string;
  disabled?: string;
};

export type DependencyCatalogResp = {
  datasource: string;
  dependency_provider: string;
  dependency_types: DependencyTypeOption[];
  validation_window_hours_options: number[];
  default_validation_window_hours: number;
};

export type DependencyValidateResp = {
  valid: boolean;
  exists: boolean;
  name?: string | null;
  last_run_status?: string | null;
  last_run_time?: string | null;
  message?: string | null;
};

export type ScheduleDependencyFields = {
  enabled: boolean;
  dependency_provider: string;
  dependency_type: string;
  /** Primary ref: job id, DAG id, task name, etc. (built for API on validate/save). */
  dependency_identifier: string;
  validation_window_hours: number;
  /** Dataflow / Cloud Run region (UI field; encoded into identifier for API). */
  dependency_region?: string;
  /** Cloud Composer: Airflow web UI base URL (per-table schedule). */
  composer_airflow_uri?: string;
};
