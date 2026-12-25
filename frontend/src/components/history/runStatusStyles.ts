import { cn } from "@/lib/utils";

export type NormalizedRunStatus = "success" | "failed" | "running" | "skipped" | "unknown";

/** Align API/Firestore values (success, skipped, PASS, SKIPPED, …) with timeline colors. */
export function normalizeRunHistoryStatus(raw: string | null | undefined): NormalizedRunStatus {
  const s = String(raw ?? "").trim().toLowerCase();
  if (s === "success" || s === "pass" || s === "passed") return "success";
  if (s === "failed" || s === "fail" || s === "error") return "failed";
  if (s === "skipped" || s === "skip") return "skipped";
  if (s === "running") return "running";
  return "unknown";
}

/** Badge pill — matches Tables & Rules SKIPPED styling (slate, not red). */
export function runStatusBadgeClassName(status: string | null | undefined): string {
  const n = normalizeRunHistoryStatus(status);
  return cn(
    "uppercase text-[10px] font-bold border-transparent",
    n === "success" && "bg-green-600 hover:bg-green-700 text-white",
    n === "failed" && "bg-red-600 hover:bg-red-700 text-white",
    n === "skipped" && "bg-slate-500 hover:bg-slate-600 text-white",
    n === "running" && "bg-yellow-500 hover:bg-yellow-600 text-white",
    n === "unknown" && "bg-muted text-muted-foreground",
  );
}

/** Small tooltip chip in timeline. */
export function runStatusTooltipClassName(status: string | null | undefined): string {
  const n = normalizeRunHistoryStatus(status);
  return cn(
    "px-1.5 py-0.5 rounded text-[10px] uppercase",
    n === "success" && "bg-green-100 text-green-700",
    n === "failed" && "bg-red-100 text-red-700",
    n === "skipped" && "bg-slate-100 text-slate-700",
    n === "running" && "bg-yellow-100 text-yellow-800",
    n === "unknown" && "bg-gray-100 text-gray-700",
  );
}

export function isSkippedRunStatus(status: string | null | undefined): boolean {
  return normalizeRunHistoryStatus(status) === "skipped";
}
