/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_URL?: string;
  /** When "true", drilldown/lineage show freshness badges and adaptive polling. */
  readonly VITE_FRESHNESS_UX?: string;
  /** When "true", Sync Hub also POSTs /governance/warm-assets after refetch (Phase 4). */
  readonly VITE_GOVERNANCE_WARMUP_ON_HUB_SYNC?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
