/**
 * Lightweight client-side drilldown / prefetch telemetry (console in dev; opt-in in prod).
 */

const PREFIX = "[drilldown_telemetry]";

type DrillMetric =
  | { kind: "prefetch_enqueue"; assetKey: string; source: string }
  | { kind: "prefetch_complete"; assetKey: string; durationMs: number }
  | { kind: "prefetch_skip_fresh"; assetKey: string }
  | { kind: "drill_open"; assetKey: string; headerCacheHit: boolean; summaryCacheHit: boolean }
  | { kind: "drill_header_latency"; assetKey: string; durationMs: number }
  | { kind: "drill_summary_latency"; assetKey: string; durationMs: number }
  | { kind: "tab_mount"; assetKey: string; tab: string };

const openMarks = new Map<string, number>();
let prefetchStarted = 0;
let prefetchCompleted = 0;
let prefetchSkippedFresh = 0;

function shouldLog(): boolean {
  if (import.meta.env.DEV) return true;
  try {
    return typeof localStorage !== "undefined" && localStorage.getItem("dq_drilldown_telemetry") === "1";
  } catch {
    return false;
  }
}

export function drilldownTelemetryEmit(metric: DrillMetric): void {
  if (!shouldLog()) return;
  // eslint-disable-next-line no-console
  console.info(PREFIX, metric);
}

export function drilldownMarkOpen(assetKey: string): void {
  openMarks.set(assetKey, performance.now());
}

export function drilldownHeaderSettled(assetKey: string): void {
  const t0 = openMarks.get(assetKey);
  if (t0 == null) return;
  drilldownTelemetryEmit({
    kind: "drill_header_latency",
    assetKey,
    durationMs: Math.round(performance.now() - t0),
  });
}

export function drilldownSummarySettled(assetKey: string, headerT0: number): void {
  drilldownTelemetryEmit({
    kind: "drill_summary_latency",
    assetKey,
    durationMs: Math.round(performance.now() - headerT0),
  });
}

export function drilldownRecordPrefetchEnqueue(assetKey: string, source: string): void {
  prefetchStarted++;
  drilldownTelemetryEmit({ kind: "prefetch_enqueue", assetKey, source });
}

export function drilldownRecordPrefetchComplete(assetKey: string, startedAt: number): void {
  prefetchCompleted++;
  drilldownTelemetryEmit({
    kind: "prefetch_complete",
    assetKey,
    durationMs: Math.round(performance.now() - startedAt),
  });
}

export function drilldownRecordPrefetchSkipFresh(assetKey: string): void {
  prefetchSkippedFresh++;
  drilldownTelemetryEmit({ kind: "prefetch_skip_fresh", assetKey });
}

export function drilldownRecordTabMount(assetKey: string, tab: string): void {
  drilldownTelemetryEmit({ kind: "tab_mount", assetKey, tab });
}

export function drilldownSnapshotCounters() {
  return {
    prefetchStarted,
    prefetchCompleted,
    prefetchSkippedFresh,
  };
}
