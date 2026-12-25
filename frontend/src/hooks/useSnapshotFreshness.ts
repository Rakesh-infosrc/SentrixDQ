import * as React from "react";

export type FreshnessUiState =
  | "fresh"
  | "refreshing"
  | "stale_snapshot"
  | "deferred"
  | "partial";

export type FreshnessBadgeVariant = "default" | "secondary" | "destructive" | "outline";

export function isFreshnessUxEnabled(): boolean {
  return import.meta.env.VITE_FRESHNESS_UX === "true";
}

function readString(meta: Record<string, unknown> | undefined, key: string): string | undefined {
  if (!meta) return undefined;
  const v = meta[key];
  return typeof v === "string" ? v : undefined;
}

function readBool(meta: Record<string, unknown> | undefined, key: string): boolean {
  if (!meta) return false;
  return Boolean(meta[key]);
}

/** Pure helper for TanStack Query ``refetchInterval`` (no hooks). */
export function computeRefetchIntervalMs(
  meta: Record<string, unknown> | undefined,
  lineageMeta: Record<string, unknown> | undefined,
): number | false {
  if (!isFreshnessUxEnabled()) return false;
  const m = meta || lineageMeta;
  if (!m) return false;
  const readMode = readString(m, "read_mode");
  const refresh = readBool(m, "refresh_enqueued");
  if (readMode === "deferred") return 4000;
  if (readMode === "stale" || readString(m, "freshness_status") === "stale") return 6000;
  if (refresh) return 8000;
  return false;
}

export function deriveFreshnessUiState(
  meta: Record<string, unknown> | undefined,
  lineageMeta: Record<string, unknown> | undefined,
): { state: FreshnessUiState; badgeVariant: FreshnessBadgeVariant; label: string } {
  const m = meta || lineageMeta;
  if (!m) {
    return { state: "partial", badgeVariant: "outline", label: "Snapshot" };
  }
  const readMode = readString(m, "read_mode");
  const fs = readString(m, "freshness_status");
  const refresh = readBool(m, "refresh_enqueued");
  const freshness = (m["freshness"] as Record<string, unknown> | undefined) || undefined;
  const score = typeof freshness?.freshness_score === "number" ? freshness.freshness_score : undefined;
  const age = typeof freshness?.snapshot_age_seconds === "number" ? freshness.snapshot_age_seconds : undefined;

  if (readMode === "deferred") {
    return { state: "deferred", badgeVariant: "secondary", label: "Deferred" };
  }
  if (refresh) {
    return { state: "refreshing", badgeVariant: "default", label: "Refreshing" };
  }
  if (readMode === "stale" || fs === "stale") {
    const tail = score != null && age != null ? ` · score ${score} · ${age}s` : "";
    return { state: "stale_snapshot", badgeVariant: "destructive", label: `Stale${tail}` };
  }
  if (fs === "partial" || readMode === "redis") {
    return { state: "partial", badgeVariant: "outline", label: "Partial" };
  }
  return { state: "fresh", badgeVariant: "outline", label: "Fresh" };
}

export function useSnapshotFreshness(
  meta: Record<string, unknown> | undefined,
  lineageMeta?: Record<string, unknown> | undefined,
) {
  const enabled = isFreshnessUxEnabled();
  const ui = React.useMemo(
    () => deriveFreshnessUiState(meta, lineageMeta),
    [meta, lineageMeta],
  );
  const refetchIntervalMs = React.useMemo(
    () => computeRefetchIntervalMs(meta, lineageMeta),
    [meta, lineageMeta],
  );

  return {
    enabled,
    ...ui,
    refetchIntervalMs,
  };
}
