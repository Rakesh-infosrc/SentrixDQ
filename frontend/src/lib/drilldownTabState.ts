export type DrillTabId = "summary" | "execution" | "config" | "history" | "impact" | "lineage";

export type DrilldownUiSnapshot = {
  drillTab: DrillTabId;
  scrollTop: number;
  lineageRequested: boolean;
};

const MAX_ENTRIES = 40;
const store = new Map<string, DrilldownUiSnapshot>();

function touch(key: string, snap: DrilldownUiSnapshot) {
  if (store.has(key)) store.delete(key);
  store.set(key, snap);
  while (store.size > MAX_ENTRIES) {
    const first = store.keys().next().value as string | undefined;
    if (first) store.delete(first);
    else break;
  }
}

export function readDrilldownUiState(assetKey: string): DrilldownUiSnapshot | undefined {
  const v = store.get(assetKey);
  if (!v) return undefined;
  store.delete(assetKey);
  store.set(assetKey, v);
  return { ...v };
}

export function writeDrilldownUiState(assetKey: string, snap: DrilldownUiSnapshot): void {
  touch(assetKey, { ...snap });
}
