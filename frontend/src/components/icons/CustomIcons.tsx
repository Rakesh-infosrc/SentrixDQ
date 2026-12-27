import * as React from "react";
import lottie, { type AnimationItem } from "lottie-web";
import { cn } from "@/lib/utils";

import waveChartAnim from "@/assets/lottie/analytics-icons-30-wave-chart.json";
import lineChartAnim from "@/assets/lottie/analytics-icons-18-line-chart.json";
import cylinderChartAnim from "@/assets/lottie/analytics-icons-09-cylinder-chart.json";
import graphCardAnim from "@/assets/lottie/analytics-icons-13-graph-card.json";
import chartCardAnim from "@/assets/lottie/analytics-icons-06-chart-card.json";
import searchPerfAnim from "@/assets/lottie/analytics-icons-27-search-performances.json";
import calendarPerfAnim from "@/assets/lottie/analytics-icons-03-calendar-performances.json";

interface LottieIconProps {
  animationData: object;
  className?: string;
  loop?: boolean;
  autoplay?: boolean;
  shapeColors?: Record<string, string>;
  defaultColor?: string;
}

function hexToLottieRgba(hex: string): [number, number, number, number] {
  const clean = hex.replace("#", "").trim();
  const full = clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean;
  const r = parseInt(full.slice(0, 2), 16) / 255;
  const g = parseInt(full.slice(2, 4), 16) / 255;
  const b = parseInt(full.slice(4, 6), 16) / 255;
  return [Number(r.toFixed(4)), Number(g.toFixed(4)), Number(b.toFixed(4)), 1];
}

function applyLottieShapeColors(
  node: unknown,
  shapeColors: Record<string, string>,
  inheritedColor: string | undefined,
): void {
  if (Array.isArray(node)) {
    for (const item of node) {
      applyLottieShapeColors(item, shapeColors, inheritedColor);
    }
    return;
  }
  if (!node || typeof node !== "object") return;
  const record = node as Record<string, unknown>;
  const name = typeof record.nm === "string" ? record.nm : "";
  const nextColor = (name && shapeColors[name]) || inheritedColor;

  if ((record.ty === "st" || record.ty === "fl") && nextColor && record.c && typeof record.c === "object") {
    const colorObj = record.c as Record<string, unknown>;
    if (Array.isArray(colorObj.k) && typeof colorObj.k[0] === "number") {
      colorObj.k = hexToLottieRgba(nextColor);
    }
  }

  for (const key of ["layers", "shapes", "it"]) {
    if (record[key] !== undefined) {
      applyLottieShapeColors(record[key], shapeColors, nextColor);
    }
  }
}

export function AnimatedLottieIcon({
  animationData,
  className = "h-7 w-7",
  loop = true,
  autoplay = true,
  shapeColors,
  defaultColor,
}: LottieIconProps) {
  const containerRef = React.useRef<HTMLDivElement>(null);

  const coloredAnimationData = React.useMemo(() => {
    if (!shapeColors && !defaultColor) return animationData;
    const cloned = JSON.parse(JSON.stringify(animationData)) as object;
    applyLottieShapeColors(cloned, shapeColors || {}, defaultColor);
    return cloned;
  }, [animationData, shapeColors, defaultColor]);

  React.useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    let anim: AnimationItem | null = null;
    try {
      anim = lottie.loadAnimation({
        container: el,
        renderer: "svg",
        loop,
        autoplay,
        animationData: coloredAnimationData,
      });
    } catch {
      /* ignore if WebGL/SVG fails in constrained test envs */
    }
    return () => {
      try {
        anim?.destroy();
      } catch {}
    };
  }, [coloredAnimationData, loop, autoplay]);

  return (
    <div
      ref={containerRef}
      className={cn("inline-flex shrink-0 items-center justify-center [&>svg]:h-full [&>svg]:w-full", className)}
      aria-hidden="true"
    />
  );
}

const WAVE_CHART_COLORS: Record<string, string> = {
  axis: "#64748B",
  "left-a": "#0EA5E9",
  "left-b": "#3B82F6",
  right: "#22C55E",
};

const LINE_CHART_COLORS: Record<string, string> = {
  axis: "#64748B",
  line1: "#3B82F6",
  line2: "#22C55E",
  line3: "#F59E0B",
};

const CYLINDER_CHART_COLORS: Record<string, string> = {
  cyl0: "#16A34A",
  cyl1: "#0EA5E9",
  cyl2: "#8B5CF6",
};

const GRAPH_CARD_COLORS: Record<string, string> = {
  card: "#475569",
  line: "#0EA5E9",
};

const CHART_CARD_COLORS: Record<string, string> = {
  card: "#475569",
  line0: "#EF4444",
  line1: "#F59E0B",
  line2: "#22C55E",
  line3: "#3B82F6",
  line4: "#8B5CF6",
};

const SEARCH_PERF_COLORS: Record<string, string> = {
  glass: "#6366F1",
};

const CALENDAR_PERF_COLORS: Record<string, string> = {
  body: "#475569",
  divider: "#94A3B8",
  pin2: "#EF4444",
  pin3: "#EF4444",
  trend: "#22C55E",
};

export const AnalyticsWaveIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={waveChartAnim} className={className} shapeColors={WAVE_CHART_COLORS} />
);

export const AnalyticsLineChartIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={lineChartAnim} className={className} shapeColors={LINE_CHART_COLORS} />
);

export const AnalyticsCylinderIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={cylinderChartAnim} className={className} shapeColors={CYLINDER_CHART_COLORS} />
);

export const AnalyticsGraphCardIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={graphCardAnim} className={className} shapeColors={GRAPH_CARD_COLORS} />
);

export const AnalyticsChartCardIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={chartCardAnim} className={className} shapeColors={CHART_CARD_COLORS} />
);

export const AnalyticsSearchIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={searchPerfAnim} className={className} shapeColors={SEARCH_PERF_COLORS} />
);

export const AnalyticsCalendarIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={calendarPerfAnim} className={className} shapeColors={CALENDAR_PERF_COLORS} />
);

/** Static & active-state micro-interaction SVGs from the custom icon pack */
export function BellMicroIcon({
  className = "h-4 w-4",
  active = false,
}: {
  className?: string;
  active?: boolean;
}) {
  if (active) {
    return (
      <svg viewBox="0 0 24 24" fill="none" stroke="#EF4444" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className}>
        <g transform="rotate(-12 12 3.5)">
          <path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15Z" fill="rgba(239, 68, 68, 0.14)" />
          <path d="M12 3.5V5" />
        </g>
        <g transform="rotate(-5 12 3.5)">
          <path d="M10 20.5a2 2 0 0 0 4 0" />
        </g>
        <path d="M21.3 9.5a6.5 6.5 0 0 1 .4 4" stroke="#F97316" />
        <path d="M4.2 6.8a6.5 6.5 0 0 0-1.6 3.6" stroke="#F97316" />
        <circle cx="19.5" cy="4.2" r="2" fill="#DC2626" stroke="#DC2626" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="#EF4444" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className}>
      <path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15Z" fill="rgba(239, 68, 68, 0.1)" />
      <path d="M12 3.5V5" />
      <path d="M10 20.5a2 2 0 0 0 4 0" />
      <circle cx="18.5" cy="5" r="2" stroke="#F59E0B" />
    </svg>
  );
}

export function SmartSearchMicroIcon({
  className = "h-4 w-4",
  active = false,
}: {
  className?: string;
  active?: boolean;
}) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="#0284C7" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className}>
      <circle cx="10.5" cy="10.5" r="6.5" fill="rgba(14, 165, 233, 0.08)" />
      <path d="M15.2 15.2 20.5 20.5" />
      <path
        d="M10.5 7.7C11.004 9.996 11.004 9.996 13.3 10.5C11.004 11.004 11.004 11.004 10.5 13.3C9.996 11.004 9.996 11.004 7.7 10.5C9.996 9.996 9.996 9.996 10.5 7.7Z"
        stroke="#8B5CF6"
        fill="rgba(139, 92, 246, 0.18)"
      />
      {active && (
        <path
          d="M18.6 3C18.888 4.312 18.888 4.312 20.2 4.6C18.888 4.888 18.888 4.888 18.6 6.2C18.312 4.888 18.312 4.888 17 4.6C18.312 4.312 18.312 4.312 18.6 3Z"
          stroke="#F59E0B"
          fill="#F59E0B"
        />
      )}
    </svg>
  );
}

export function DownloadMicroIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" className={className}>
      <path d="M12 3.5v10" />
      <path d="M8 9.5l4 4 4-4" />
      <path d="M4 14.5v3A2.5 2.5 0 0 0 6.5 20h11a2.5 2.5 0 0 0 2.5-2.5v-3" />
    </svg>
  );
}

export function RefreshMicroIcon({
  className = "h-4 w-4",
  spinning = false,
}: {
  className?: string;
  spinning?: boolean;
}) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cn(className, spinning && "animate-spin")}
    >
      <path d="M17.745 7.179 A7.5 7.5 0 0 0 4.614 10.698" />
      <path d="M3.154 8.613 L4.614 10.698 L6.699 9.238" />
      <path d="M6.255 16.821 A7.5 7.5 0 0 0 19.386 13.302" />
      <path d="M20.846 15.387 L19.386 13.302 L17.301 14.762" />
      <circle cx="12" cy="12" r=".7" fill="currentColor" />
    </svg>
  );
}

export function SendMicroIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" className={className}>
      <path d="M20 4 3.5 10.5l7 3L13.5 20.5Z" />
      <path d="M20 4 10.5 13.5" />
      <path d="M3.5 20.5l2.5-2.5" />
      <path d="M7.5 21.5l1-1" />
    </svg>
  );
}
