import type { QueryClient } from "@tanstack/react-query";

import {
  assetDrilldownQueryKey,
  prefetchAssetDrilldownForRow,
} from "@/lib/api-scoring";
import {
  drilldownRecordPrefetchComplete,
  drilldownRecordPrefetchEnqueue,
  drilldownRecordPrefetchSkipFresh,
} from "@/lib/drilldownTelemetry";

const STALE_MS = 120_000;
const MAX_CONCURRENT = 2;

const inFlight = new Set<string>();
const queued = new Set<string>();

type Job = () => Promise<void>;
const queue: Job[] = [];
let running = 0;

function assetKey(datasource: string, tableName: string, connectionId?: string) {
  return `${datasource.toLowerCase()}|${connectionId ?? ""}|${tableName}`;
}

function isBundleFresh(
  client: QueryClient,
  ds: string,
  tableName: string,
  connectionId: string | undefined,
): boolean {
  const st = client.getQueryState(assetDrilldownQueryKey(ds, tableName, connectionId, "bundle"));
  if (!st || st.status !== "success") return false;
  const updated = st.dataUpdatedAt ?? 0;
  return Date.now() - updated < STALE_MS;
}

/** Returns true if a network prefetch was executed. */
async function runDedupedPrefetch(
  client: QueryClient,
  datasource: string,
  tableName: string,
  connectionId?: string,
): Promise<boolean> {
  const ds = datasource.toLowerCase();
  const key = assetKey(ds, tableName, connectionId);
  if (inFlight.has(key)) return false;
  if (isBundleFresh(client, ds, tableName, connectionId)) return false;

  inFlight.add(key);
  try {
    await prefetchAssetDrilldownForRow(client, ds, tableName, connectionId);
    return true;
  } finally {
    inFlight.delete(key);
  }
}

function pump() {
  while (running < MAX_CONCURRENT && queue.length > 0) {
    const job = queue.shift();
    if (!job) break;
    running++;
    void job().finally(() => {
      running--;
      pump();
    });
  }
}

/**
 * Queued, deduplicated prefetch for asset drilldown bundle.
 * Combines hover + viewport + governance selection without flooding the API.
 */
export function enqueueAssetDrilldownPrefetch(
  client: QueryClient,
  datasource: string,
  tableName: string,
  connectionId?: string,
  source = "unknown",
): void {
  if (!tableName || !datasource) return;
  const ds = datasource.toLowerCase();
  const key = assetKey(ds, tableName, connectionId);
  if (queued.has(key)) return;
  if (inFlight.has(key)) return;
  if (isBundleFresh(client, ds, tableName, connectionId)) {
    drilldownRecordPrefetchSkipFresh(key);
    return;
  }

  const startedAt = performance.now();
  drilldownRecordPrefetchEnqueue(key, source);
  queued.add(key);
  queue.push(async () => {
    try {
      const didFetch = await runDedupedPrefetch(client, ds, tableName, connectionId);
      if (didFetch) drilldownRecordPrefetchComplete(key, startedAt);
    } finally {
      queued.delete(key);
    }
  });
  pump();
}

export { assetKey as drilldownAssetKey };
