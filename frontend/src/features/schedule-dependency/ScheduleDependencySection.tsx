import * as React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { CheckCircle2, Loader2, XCircle, Zap } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { apiPostJson, apiGet, DEPENDENCY_VALIDATE_TIMEOUT_MS } from "@/lib/api";
import {
  tablesDependencyCatalogUrl,
  tablesDependencyValidateUrl,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import type {
  DependencyCatalogResp,
  DependencyValidateResp,
  ScheduleDependencyFields,
} from "./types";
import {
  buildDependencyIdentifier,
  dependencyFieldsComplete,
  dependencyFieldsForType,
  dependencyFingerprint,
  dependencySummaryLabel,
  fieldsForDependencyTypeChange,
  parseDependencyIdentifier,
  type DependencyFieldKey,
} from "./dependency-field-config";
import {
  dependencyProviderForTable,
  formatDependencyProviderLabel,
  VALIDATION_WINDOW_LABELS,
  type TableDatasourceKey,
} from "./dependency-ui";

type Props = {
  datasource: TableDatasourceKey;
  tableName: string;
  connectionId?: string;
  value: ScheduleDependencyFields;
  onChange: (next: ScheduleDependencyFields) => void;
  onValidatedChange?: (valid: boolean) => void;
};

function safeFormatDistance(iso: string | null | undefined): string | null {
  if (!iso) return null;
  try {
    const d = new Date(iso.includes("T") ? iso.replace(/Z$/, "+00:00") : iso);
    if (Number.isNaN(d.getTime())) return null;
    const diffMs = Date.now() - d.getTime();
    const hours = Math.floor(diffMs / (1000 * 60 * 60));
    if (hours < 1) return "less than 1 hour ago";
    if (hours < 24) return `${hours} hour${hours === 1 ? "" : "s"} ago`;
    const days = Math.floor(hours / 24);
    return `${days} day${days === 1 ? "" : "s"} ago`;
  } catch {
    return iso;
  }
}

function fieldValue(fields: ScheduleDependencyFields, key: DependencyFieldKey): string {
  if (key === "dependency_region") return fields.dependency_region ?? "";
  if (key === "composer_airflow_uri") return fields.composer_airflow_uri ?? "";
  return fields.dependency_identifier;
}

function patchField(
  fields: ScheduleDependencyFields,
  key: DependencyFieldKey,
  next: string,
): ScheduleDependencyFields {
  if (key === "dependency_region") return { ...fields, dependency_region: next };
  if (key === "composer_airflow_uri") {
    return { ...fields, composer_airflow_uri: next };
  }
  return { ...fields, dependency_identifier: next };
}

export function ScheduleDependencySection({
  datasource,
  tableName,
  connectionId,
  value,
  onChange,
  onValidatedChange,
}: Props) {
  const catalogQuery = useQuery({
    queryKey: ["dependency-catalog", datasource, tableName, connectionId],
    queryFn: () =>
      apiGet<DependencyCatalogResp>(
        tablesDependencyCatalogUrl(datasource, tableName, connectionId),
      ),
    staleTime: 300_000,
  });

  const [validation, setValidation] = React.useState<DependencyValidateResp | null>(null);
  const [validatedFingerprint, setValidatedFingerprint] = React.useState<string | null>(null);

  const fingerprint = dependencyFingerprint(value);
  const fieldSpecs = dependencyFieldsForType(value.dependency_type);
  const apiIdentifier = buildDependencyIdentifier(value);
  const summaryLabel = dependencySummaryLabel(value);

  React.useEffect(() => {
    if (validatedFingerprint && validatedFingerprint !== fingerprint) {
      setValidation(null);
      setValidatedFingerprint(null);
      onValidatedChange?.(false);
    }
  }, [fingerprint, validatedFingerprint, onValidatedChange]);

  const types = catalogQuery.data?.dependency_types ?? [];
  const windowOptions =
    catalogQuery.data?.validation_window_hours_options ?? [1, 6, 12, 24, 48, 72];
  const selectedTypeMeta = types.find((t) => t.type === value.dependency_type);
  const typeDisabled = selectedTypeMeta?.disabled === "true";

  const validateMut = useMutation({
    mutationFn: () =>
      apiPostJson<DependencyValidateResp>(
        tablesDependencyValidateUrl(datasource, tableName, connectionId),
        {
          dependency_provider: value.dependency_provider,
          dependency_type: value.dependency_type,
          dependency_identifier: apiIdentifier,
          ...(value.composer_airflow_uri?.trim()
            ? {
                composer_airflow_uri: value.composer_airflow_uri.trim().replace(/\/$/, ""),
              }
            : {}),
          ...(value.dependency_type === "dataflow_job" && value.dependency_region?.trim()
            ? { dataflow_region: value.dependency_region.trim() }
            : {}),
          ...(value.dependency_type === "cloud_run_job" && value.dependency_region?.trim()
            ? { cloud_run_location: value.dependency_region.trim() }
            : {}),
        },
        DEPENDENCY_VALIDATE_TIMEOUT_MS,
      ),
    onSuccess: (data) => {
      setValidation(data);
      const ok = !!data.valid;
      if (ok) setValidatedFingerprint(fingerprint);
      onValidatedChange?.(ok);
    },
    onError: (e: unknown) => {
      const msg = e instanceof Error ? e.message : "Validation failed";
      setValidation({ valid: false, exists: false, message: msg });
      onValidatedChange?.(false);
    },
  });

  const providerLabel = formatDependencyProviderLabel(value.dependency_provider);

  return (
    <div className="rounded-md border border-slate-200 bg-slate-50/10 p-4 space-y-4 transition-all duration-300">
      <div className="flex items-center justify-between">
        <div className="space-y-0.5">
          <Label className="text-sm font-semibold flex items-center gap-2">
            <Zap className="h-4 w-4 text-amber-500" />
            External Job Dependency
          </Label>
          <p className="text-xs text-muted-foreground">
            Wait for a {providerLabel} workload to succeed before running DQ. Fill the fields for
            your selected dependency type, then validate.
          </p>
        </div>
        <Switch
          checked={value.enabled}
          onCheckedChange={(enabled) => onChange({ ...value, enabled })}
        />
      </div>

      {value.enabled && (
        <div className="space-y-4 pt-2 animate-in slide-in-from-top-2 duration-300">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-2">
              <Label className="text-xs font-medium">Dependency Type</Label>
              <Select
                value={value.dependency_type}
                onValueChange={(dependency_type) => {
                  const provider = dependencyProviderForTable(datasource);
                  onChange(
                    fieldsForDependencyTypeChange(
                      {
                        ...value,
                        dependency_provider:
                          catalogQuery.data?.dependency_provider ?? provider,
                      },
                      dependency_type,
                    ),
                  );
                }}
              >
                <SelectTrigger className="h-9 text-sm bg-white">
                  <SelectValue placeholder="Select type" />
                </SelectTrigger>
                <SelectContent>
                  {types.map((opt) => (
                    <SelectItem
                      key={opt.type}
                      value={opt.type}
                      disabled={opt.disabled === "true"}
                    >
                      {opt.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label className="text-xs font-medium">Dependency Success Window</Label>
              <Select
                value={String(value.validation_window_hours)}
                onValueChange={(v) =>
                  onChange({ ...value, validation_window_hours: Number(v) })
                }
              >
                <SelectTrigger className="h-9 text-sm bg-white">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {windowOptions.map((h) => (
                    <SelectItem key={h} value={String(h)}>
                      {VALIDATION_WINDOW_LABELS[h] ?? `${h} Hours`}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          <div
            className={cn(
              "grid gap-3",
              fieldSpecs.some((f) => f.width === "half") && fieldSpecs.length > 1
                ? "sm:grid-cols-2"
                : "grid-cols-1",
            )}
          >
            {fieldSpecs.map((spec) => (
              <div
                key={spec.key}
                className={cn("space-y-2", spec.width === "full" && "sm:col-span-2")}
              >
                <Label htmlFor={`dep-${spec.key}-${value.dependency_type}`} className="text-xs font-medium">
                  {spec.label}
                  {spec.required ? (
                    <span className="text-red-500 ml-0.5" aria-hidden>
                      *
                    </span>
                  ) : null}
                </Label>
                <Input
                  id={`dep-${spec.key}-${value.dependency_type}`}
                  placeholder={spec.placeholder}
                  value={fieldValue(value, spec.key)}
                  onChange={(e) => onChange(patchField(value, spec.key, e.target.value))}
                  className="h-9 text-sm px-3 shadow-sm bg-white"
                  disabled={typeDisabled}
                />
                {spec.hint ? (
                  <p className="text-[11px] text-muted-foreground leading-snug">{spec.hint}</p>
                ) : null}
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={
                validateMut.isPending || !dependencyFieldsComplete(value) || typeDisabled
              }
              onClick={() => validateMut.mutate()}
            >
              {validateMut.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin mr-2" />
              ) : null}
              Validate Dependency
            </Button>
            {validatedFingerprint === fingerprint && validation?.valid && (
              <span className="text-xs text-emerald-700 font-medium flex items-center gap-1">
                <CheckCircle2 className="h-3.5 w-3.5" />
                Validated
              </span>
            )}
          </div>

          {validation && (
            <div
              className={cn(
                "rounded-md border px-3 py-2 text-xs space-y-1",
                validation.valid
                  ? "border-emerald-200 bg-emerald-50/80 text-emerald-900"
                  : "border-red-200 bg-red-50/80 text-red-900",
              )}
            >
              {validation.valid ? (
                <>
                  <div className="font-semibold flex items-center gap-1">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Dependency Found
                  </div>
                  {validation.name && (
                    <p>
                      <span className="text-muted-foreground">Name: </span>
                      {validation.name}
                    </p>
                  )}
                  {summaryLabel && (
                    <p>
                      <span className="text-muted-foreground">Configured: </span>
                      {summaryLabel}
                    </p>
                  )}
                  {validation.last_run_time && (
                    <p>
                      <span className="text-muted-foreground">Last Run: </span>
                      {safeFormatDistance(validation.last_run_time)}
                    </p>
                  )}
                  {validation.last_run_status && (
                    <p>
                      <span className="text-muted-foreground">Status: </span>
                      {validation.last_run_status}
                    </p>
                  )}
                </>
              ) : (
                <>
                  <div className="font-semibold flex items-center gap-1">
                    <XCircle className="h-3.5 w-3.5" />
                    Dependency Not Found
                  </div>
                  {summaryLabel && (
                    <p>
                      <span className="text-muted-foreground">Configured: </span>
                      {summaryLabel}
                    </p>
                  )}
                  {validation.message && <p>{validation.message}</p>}
                </>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function buildDefaultDependencyFields(
  ds: TableDatasourceKey,
  catalog?: DependencyCatalogResp | null,
  saved?: {
    dependency_provider?: string;
    dependency_type?: string;
    dependency_identifier?: string;
    job_id?: string;
    validation_window_hours?: number;
    composer_airflow_uri?: string;
    airflow_uri?: string;
    dataflow_region?: string;
    cloud_run_location?: string;
  } | null,
): ScheduleDependencyFields {
  const provider =
    saved?.dependency_provider ??
    catalog?.dependency_provider ??
    dependencyProviderForTable(ds);
  const types = catalog?.dependency_types ?? [];
  const defaultType = types.find((t) => t.disabled !== "true")?.type ?? "job";
  const dependency_type = saved?.dependency_type ?? defaultType;
  const rawId = String(saved?.dependency_identifier ?? saved?.job_id ?? "").trim();
  const parsed = parseDependencyIdentifier(dependency_type, rawId, saved);

  return {
    enabled: false,
    dependency_provider: provider,
    dependency_type,
    dependency_identifier: parsed.dependency_identifier,
    dependency_region: parsed.dependency_region,
    validation_window_hours:
      saved?.validation_window_hours ??
      catalog?.default_validation_window_hours ??
      24,
    composer_airflow_uri: parsed.composer_airflow_uri,
  };
}

export function summarizeDependencyForBadge(fields: ScheduleDependencyFields) {
  const label = dependencySummaryLabel(fields);
  if (!fields.enabled || !label) {
    return { active: false as const };
  }
  return {
    active: true as const,
    provider: formatDependencyProviderLabel(fields.dependency_provider),
    type: fields.dependency_type,
    id: label,
    windowHours: fields.validation_window_hours,
  };
}
