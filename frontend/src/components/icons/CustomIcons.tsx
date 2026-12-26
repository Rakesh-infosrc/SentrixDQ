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
}

export function AnimatedLottieIcon({
  animationData,
  className = "h-7 w-7",
  loop = true,
  autoplay = true,
}: LottieIconProps) {
  const containerRef = React.useRef<HTMLDivElement>(null);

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
        animationData,
      });
    } catch {
      /* ignore if WebGL/SVG fails in constrained test envs */
    }
    return () => {
      try {
        anim?.destroy();
      } catch {}
    };
  }, [animationData, loop, autoplay]);

  return (
    <div
      ref={containerRef}
      className={cn("inline-flex shrink-0 items-center justify-center [&>svg]:h-full [&>svg]:w-full", className)}
      aria-hidden="true"
    />
  );
}

export const AnalyticsWaveIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={waveChartAnim} className={className} />
);

export const AnalyticsLineChartIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={lineChartAnim} className={className} />
);

export const AnalyticsCylinderIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={cylinderChartAnim} className={className} />
);

export const AnalyticsGraphCardIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={graphCardAnim} className={className} />
);

export const AnalyticsChartCardIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={chartCardAnim} className={className} />
);

export const AnalyticsSearchIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={searchPerfAnim} className={className} />
);

export const AnalyticsCalendarIcon = ({ className }: { className?: string }) => (
  <AnimatedLottieIcon animationData={calendarPerfAnim} className={className} />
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
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" className={className}>
        <g transform="rotate(-12 12 3.5)">
          <path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15Z" />
          <path d="M12 3.5V5" />
        </g>
        <g transform="rotate(-5 12 3.5)">
          <path d="M10 20.5a2 2 0 0 0 4 0" />
        </g>
        <path d="M21.3 9.5a6.5 6.5 0 0 1 .4 4" />
        <path d="M4.2 6.8a6.5 6.5 0 0 0-1.6 3.6" />
        <circle cx="19.5" cy="4.2" r="2" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" className={className}>
      <path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15Z" />
      <path d="M12 3.5V5" />
      <path d="M10 20.5a2 2 0 0 0 4 0" />
      <circle cx="18.5" cy="5" r="2" />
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
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" className={className}>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M15.2 15.2 20.5 20.5" />
      <path d="M10.5 7.7C11.004 9.996 11.004 9.996 13.3 10.5C11.004 11.004 11.004 11.004 10.5 13.3C9.996 11.004 9.996 11.004 7.7 10.5C9.996 9.996 9.996 9.996 10.5 7.7Z" />
      {active && (
        <path d="M18.6 3C18.888 4.312 18.888 4.312 20.2 4.6C18.888 4.888 18.888 4.888 18.6 6.2C18.312 4.888 18.312 4.888 17 4.6C18.312 4.312 18.312 4.312 18.6 3Z" />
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
