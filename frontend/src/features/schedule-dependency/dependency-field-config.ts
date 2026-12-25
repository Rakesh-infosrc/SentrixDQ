import type { ScheduleDependencyFields } from "./types";

export const DEFAULT_GCP_REGION = "us-central1";

export type DependencyFieldKey =
  | "dependency_region"
  | "dependency_identifier"
  | "composer_airflow_uri";

export type DependencyFieldSpec = {
  key: DependencyFieldKey;
  label: string;
  placeholder: string;
  hint?: string;
  required: boolean;
  /** half = two columns on sm+ screens */
  width: "half" | "full";
};

/** UI fields shown per dependency type (no generic "identifier" alone). */
export const DEPENDENCY_FIELD_SPECS: Record<string, DependencyFieldSpec[]> = {
  dataflow_job: [
    {
      key: "dependency_region",
      label: "Dataflow Region",
      placeholder: "us-central1",
      hint: "GCP region where the job ran (e.g. us-central1, europe-west1).",
      required: true,
      width: "half",
    },
    {
      key: "dependency_identifier",
      label: "Dataflow Job ID",
      placeholder: "2026-06-04_22_03_24-13512806224042113417",
      hint: "Copy Job ID from GCP Console → Dataflow → Jobs (not the display name).",
      required: true,
      width: "half",
    },
  ],
  cloud_run_job: [
    {
      key: "dependency_region",
      label: "Cloud Run Region",
      placeholder: "us-central1",
      hint: "Region of the Cloud Run job.",
      required: true,
      width: "half",
    },
    {
      key: "dependency_identifier",
      label: "Cloud Run Job Name",
      placeholder: "dq-nightly-warmup-dev",
      hint: "Job name only — not the execution id.",
      required: true,
      width: "half",
    },
  ],
  composer_dag: [
    {
      key: "composer_airflow_uri",
      label: "Composer Airflow URL",
      placeholder: "https://xxxx-dot-us-central1.composer.googleusercontent.com",
      hint: "Airflow web UI base URL from GCP Composer (not the DAG ID).",
      required: true,
      width: "full",
    },
    {
      key: "dependency_identifier",
      label: "DAG ID",
      placeholder: "simple_dependency_pipeline",
      hint: "Exact dag_id from the Airflow DAGs list.",
      required: true,
      width: "full",
    },
  ],
  job: [
    {
      key: "dependency_identifier",
      label: "Databricks Job ID",
      placeholder: "123456789",
      hint: "Numeric job id from the Databricks Jobs UI.",
      required: true,
      width: "full",
    },
  ],
  pipeline: [
    {
      key: "dependency_identifier",
      label: "Databricks Pipeline Name",
      placeholder: "daily_sales_pipeline",
      required: true,
      width: "full",
    },
  ],
  glue_job: [
    {
      key: "dependency_identifier",
      label: "AWS Glue Job Name",
      placeholder: "sales_etl",
      required: true,
      width: "full",
    },
  ],
  snowflake_task: [
    {
      key: "dependency_identifier",
      label: "Snowflake Task Name",
      placeholder: "MY_LOAD_TASK",
      required: true,
      width: "full",
    },
  ],
  bigquery_job: [
    {
      key: "dependency_identifier",
      label: "BigQuery Job ID",
      placeholder: "bquxjb_12345",
      required: true,
      width: "full",
    },
  ],
};

const REGIONAL_TYPES = new Set(["dataflow_job", "cloud_run_job"]);

function parseProjectsPath(ref: string): { region: string; id: string } | null {
  if (!ref.startsWith("projects/")) return null;
  const parts = ref.split("/");
  try {
    return {
      region: parts[parts.indexOf("locations") + 1],
      id: parts[parts.indexOf("jobs") + 1],
    };
  } catch {
    return null;
  }
}

/** Split a saved API identifier into UI fields. */
export function parseDependencyIdentifier(
  dependencyType: string,
  identifier: string,
  extras?: {
    composer_airflow_uri?: string;
    airflow_uri?: string;
    dataflow_region?: string;
    cloud_run_location?: string;
  } | null,
): Pick<ScheduleDependencyFields, "dependency_identifier" | "dependency_region" | "composer_airflow_uri"> {
  const ref = String(identifier ?? "").trim();
  const type = dependencyType.trim().toLowerCase();

  if (type === "composer_dag") {
    return {
      dependency_identifier: ref,
      dependency_region: "",
      composer_airflow_uri: String(
        extras?.composer_airflow_uri ?? extras?.airflow_uri ?? "",
      )
        .trim()
        .replace(/\/$/, ""),
    };
  }

  if (REGIONAL_TYPES.has(type)) {
    const defaultRegion =
      String(
        extras?.dataflow_region ??
          extras?.cloud_run_location ??
          DEFAULT_GCP_REGION,
      ).trim() || DEFAULT_GCP_REGION;

    const fromPath = parseProjectsPath(ref);
    if (fromPath) {
      return {
        dependency_region: fromPath.region,
        dependency_identifier: fromPath.id,
        composer_airflow_uri: "",
      };
    }
    if (ref.includes("/")) {
      const [region, id] = ref.split("/", 2);
      return {
        dependency_region: region.trim() || defaultRegion,
        dependency_identifier: id.trim(),
        composer_airflow_uri: "",
      };
    }
    return {
      dependency_region: defaultRegion,
      dependency_identifier: ref,
      composer_airflow_uri: "",
    };
  }

  return {
    dependency_identifier: ref,
    dependency_region: "",
    composer_airflow_uri: "",
  };
}

/** Build the identifier string sent to the validate/save API. */
export function buildDependencyIdentifier(fields: ScheduleDependencyFields): string {
  const type = fields.dependency_type.trim().toLowerCase();
  const id = fields.dependency_identifier.trim();
  const region = (fields.dependency_region ?? DEFAULT_GCP_REGION).trim();

  if (!id) return "";

  if (type === "dataflow_job" || type === "cloud_run_job") {
    if (id.startsWith("projects/")) return id;
    if (region) return `${region}/${id}`;
    return id;
  }

  return id;
}

export function dependencyFieldsForType(
  dependencyType: string,
): DependencyFieldSpec[] {
  return (
    DEPENDENCY_FIELD_SPECS[dependencyType] ?? [
      {
        key: "dependency_identifier",
        label: "Dependency Identifier",
        placeholder: "Enter identifier",
        required: true,
        width: "full",
      },
    ]
  );
}

export function dependencyFieldsComplete(fields: ScheduleDependencyFields): boolean {
  const specs = dependencyFieldsForType(fields.dependency_type);
  for (const spec of specs) {
    if (!spec.required) continue;
    const val =
      spec.key === "dependency_region"
        ? fields.dependency_region
        : spec.key === "composer_airflow_uri"
          ? fields.composer_airflow_uri
          : fields.dependency_identifier;
    if (!String(val ?? "").trim()) return false;
  }
  return true;
}

export function dependencyFingerprint(fields: ScheduleDependencyFields): string {
  return [
    fields.dependency_type,
    buildDependencyIdentifier(fields),
    fields.validation_window_hours,
    fields.composer_airflow_uri ?? "",
    fields.dependency_region ?? "",
  ].join("|");
}

export function dependencySummaryLabel(fields: ScheduleDependencyFields): string {
  const type = fields.dependency_type;
  const id = fields.dependency_identifier.trim();
  if (!id) return "";
  if (REGIONAL_TYPES.has(type)) {
    const region = (fields.dependency_region ?? DEFAULT_GCP_REGION).trim();
    return `${region} / ${id}`;
  }
  if (type === "composer_dag") {
    return id;
  }
  return id;
}

export function fieldsForDependencyTypeChange(
  prev: ScheduleDependencyFields,
  dependencyType: string,
): ScheduleDependencyFields {
  return {
    ...prev,
    dependency_type: dependencyType,
    dependency_identifier: "",
    dependency_region: REGIONAL_TYPES.has(dependencyType) ? DEFAULT_GCP_REGION : "",
    composer_airflow_uri: dependencyType === "composer_dag" ? prev.composer_airflow_uri ?? "" : "",
  };
}
