import * as React from "react";
import {
  ComposedChart,
  Area,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  ReferenceLine,
} from "recharts";
import { format } from "date-fns";
import { cn } from "@/lib/utils";
import { ZoomIn, ZoomOut, RefreshCcw, Info } from "lucide-react";
import {
  ReferenceArea,
  Label as RechartsLabel
} from "recharts";
import type { AnomalyStatus } from "@/lib/api-anomalies";

interface ObservationDataPoint {
  ts: string;
  observed_value: number;
  expected_value?: number | null;
  status: AnomalyStatus;
  is_in_training_set?: boolean;
  deviation_pct?: number | null;
  reason_code?: string;
  threshold_low?: number | null;
  threshold_high?: number | null;
}

interface ObservationChartProps {
  data: ObservationDataPoint[];
  onPointClick?: (point: ObservationDataPoint) => void;
  expectedMin?: number;
  expectedMax?: number;
  isAuto?: boolean;
}

// ─── Custom dot drawn on the metric line ───────────────────────────────────
const CustomDot = ({ cx, cy, payload, onPointClick }: any) => {
  if (cx === undefined || cy === undefined) return null;
  const status: AnomalyStatus = payload?.status;

  // ALERT / ERROR → circled X (⊗) – Monte Carlo style
  if (status === "ALERT" || status === "ERROR") {
    const r = 9;
    const color = "#ef4444";
    return (
      <g
        style={{ cursor: onPointClick ? "pointer" : "default" }}
        onClick={() => onPointClick?.(payload)}
      >
        {/* outer glow ring */}
        <circle cx={cx} cy={cy} r={r + 6} fill={color} fillOpacity={0.15} />
        {/* filled circle */}
        <circle cx={cx} cy={cy} r={r} fill={color} />
        {/* White inner ring */}
        <circle cx={cx} cy={cy} r={r - 3} fill="none" stroke="white" strokeWidth={1.5} strokeOpacity={0.8} />
      </g>
    );
  }

  // WARN → amber hollow circle
  if (status === "WARN") {
    return (
      <g
        style={{ cursor: onPointClick ? "pointer" : "default" }}
        onClick={() => onPointClick?.(payload)}
      >
        <circle cx={cx} cy={cy} r={7} fill="white" stroke="#f59e0b" strokeWidth={2.5} />
        <circle cx={cx} cy={cy} r={2.5} fill="#f59e0b" />
      </g>
    );
  }

  // OK / SUPPRESSED → small hollow blue diamond dot (Monte Carlo style)
  return (
    <g
      style={{ cursor: onPointClick ? "pointer" : "default" }}
      onClick={() => onPointClick?.(payload)}
    >
      <circle cx={cx} cy={cy} r={4} fill="white" stroke="#3b7de8" strokeWidth={2} />
    </g>
  );
};

// ─── Tooltip ───────────────────────────────────────────────────────────────
const STATUS_COLORS: Record<AnomalyStatus, string> = {
  OK: "#22c55e",
  WARN: "#f59e0b",
  ALERT: "#ef4444",
  SUPPRESSED: "#94a3b8",
  ERROR: "#ef4444",
  SKIPPED: "#94a3b8",
};

const Row = ({
  label, value, bold, className,
}: { label: string; value: string; bold?: boolean; className?: string }) => (
  <div className="flex items-center justify-between gap-4">
    <span className="text-[11px] text-muted-foreground">{label}</span>
    <span className={cn("text-[11px] font-medium tabular-nums", bold && "font-semibold text-sm", className)}>
      {value}
    </span>
  </div>
);

const CustomTooltip = ({ active, payload }: any) => {
  if (!active || !payload?.length) return null;
  const point = payload.find((p: any) => p.dataKey === "observed_value")?.payload;
  if (!point) return null;
  const color = STATUS_COLORS[point.status as AnomalyStatus] ?? "#22c55e";

  return (
    <div className="rounded-xl border border-border/60 bg-background/95 backdrop-blur-sm p-3 shadow-2xl min-w-[200px]">
      <p className="text-[11px] font-semibold text-muted-foreground mb-2 pb-1.5 border-b border-border">
        {point.formattedDate}
      </p>
      <div className="space-y-1.5">
        <Row
          label="Value"
          value={Number(point.observed_value).toLocaleString(undefined, { maximumFractionDigits: 2 })}
          bold
        />
        {point.expected_value != null && (
          <Row
            label="Expected"
            value={Number(point.expected_value).toLocaleString(undefined, { maximumFractionDigits: 2 })}
          />
        )}
        {point.bandLow != null && point.bandHigh != null && (
          <Row
            label="AI Range"
            value={`${Number(point.bandLow).toFixed(1)} – ${Number(point.bandHigh).toFixed(1)}`}
          />
        )}
        <div className="flex items-center justify-between gap-4">
          <span className="text-[11px] text-muted-foreground">Status</span>
          <span className="text-[11px] font-bold" style={{ color }}>{point.status}</span>
        </div>
        {point.reason_code && (
          <Row label="Reason" value={point.reason_code.replace(/_/g, " ")} />
        )}
        {point.deviation_pct != null && (
          <Row
            label="Deviation"
            value={`${point.deviation_pct > 0 ? "+" : ""}${Number(point.deviation_pct).toFixed(1)}%`}
            className={point.deviation_pct > 0 ? "text-red-500" : "text-green-500"}
          />
        )}
        {point.is_in_training_set === false && (
          <div className="flex items-center gap-1.5 mt-1 py-1 px-1.5 bg-muted/50 rounded text-[10px] text-muted-foreground italic">
            <Info className="h-3 w-3" />
            <span>Excluded from training</span>
          </div>
        )}
      </div>
    </div>
  );
};

// ─── Main chart component ──────────────────────────────────────────────────
export function ObservationChart({
  data,
  onPointClick,
  expectedMin,
  expectedMax,
  isAuto,
}: ObservationChartProps) {
  // Zoom state
  const [zoomRange, setZoomRange] = React.useState<{ start: number; end: number } | null>(null);
  React.useEffect(() => { setZoomRange(null); }, [data]);

  const chartData = React.useMemo(() =>
    data
      .map((d) => ({
        ...d,
        timestamp: new Date(d.ts).getTime(),
        formattedDate: format(new Date(d.ts), "MMM d, HH:mm"),
        bandLow: d.threshold_low ?? expectedMin ?? null,
        bandHigh: d.threshold_high ?? expectedMax ?? null,
      }))
      .sort((a, b) => a.timestamp - b.timestamp),
    [data, expectedMin, expectedMax]
  );

  const hasThreshold = chartData.some((d) => d.bandLow != null && d.bandHigh != null);

  const excludedSegments = React.useMemo(() => {
    const segments: Array<{ start: number; end: number }> = [];
    let current: { start: number; end: number } | null = null;

    chartData.forEach((d) => {
      if (d.is_in_training_set === false) {
        if (!current) {
          current = { start: d.timestamp, end: d.timestamp };
        } else {
          current.end = d.timestamp;
        }
      } else {
        if (current) {
          segments.push(current);
          current = null;
        }
      }
    });
    if (current) segments.push(current);
    return segments;
  }, [chartData]);

  // Zoom helpers
  const totalPoints = chartData.length;
  const zoomStart = zoomRange?.start ?? 0;
  const zoomEnd = zoomRange?.end ?? totalPoints - 1;
  const visibleData = chartData.slice(zoomStart, zoomEnd + 1);
  const isZoomed = zoomStart > 0 || zoomEnd < totalPoints - 1;

  const handleZoomIn = () => {
    const span = zoomEnd - zoomStart;
    if (span < 3) return;
    const trim = Math.max(1, Math.floor(span * 0.15));
    setZoomRange({ start: zoomStart + trim, end: zoomEnd - trim });
  };
  const handleZoomOut = () => {
    const span = zoomEnd - zoomStart;
    const expand = Math.max(1, Math.floor(span * 0.2));
    setZoomRange({
      start: Math.max(0, zoomStart - expand),
      end: Math.min(totalPoints - 1, zoomEnd + expand),
    });
  };
  const handleReset = () => setZoomRange(null);

  // Y-axis domain from visible data
  const visibleValues = visibleData
    .flatMap((d) => [d.observed_value, d.bandLow ?? d.observed_value, d.bandHigh ?? d.observed_value])
    .filter((v): v is number => v != null);

  const domainMin = visibleValues.length > 0 ? Math.min(...visibleValues) : 0;
  const domainMax = visibleValues.length > 0 ? Math.max(...visibleValues) : 1;
  const span = domainMax - domainMin || Math.abs(domainMax) * 0.1 || 1;
  const topPad = span * 0.12;   // tight top padding → band fills more vertical space
  const bottomPad = span * 0.05; // tight bottom padding

  return (
    <div className="w-full">
      {/* Header row: legend + zoom buttons */}
      <div className="flex items-center justify-between mb-3 px-1">
        <div className="flex flex-wrap items-center gap-3 text-[11px] text-muted-foreground">
          {hasThreshold && (
            <div className="flex items-center gap-1.5">
              <div className="w-5 h-3 rounded-sm" style={{ background: "rgba(148,163,184,0.50)", border: "1px solid rgba(148,163,184,0.6)" }} />
              <span>Threshold</span>
            </div>
          )}
          <div className="flex items-center gap-1.5">
            <svg width="20" height="8">
              <line x1="0" y1="4" x2="20" y2="4" stroke="#3b7de8" strokeWidth="2.5" />
              <circle cx="10" cy="4" r="3.5" fill="white" stroke="#3b7de8" strokeWidth="2" />
            </svg>
            <span>Observed</span>
          </div>
          <div className="flex items-center gap-1.5">
            <svg width="20" height="8">
              <line x1="0" y1="4" x2="20" y2="4" stroke="#94a3b8" strokeWidth="2" strokeDasharray="3 2" />
            </svg>
            <span>Forecast</span>
          </div>
          <div className="flex items-center gap-1.5">
            <svg width="16" height="16">
              <circle cx="8" cy="8" r="7" fill="white" stroke="#ef4444" strokeWidth="2" />
              <line x1="4.5" y1="4.5" x2="11.5" y2="11.5" stroke="#ef4444" strokeWidth="1.8" strokeLinecap="round" />
              <line x1="11.5" y1="4.5" x2="4.5" y2="11.5" stroke="#ef4444" strokeWidth="1.8" strokeLinecap="round" />
            </svg>
            <span>Anomaly</span>
          </div>
          <div className="flex items-center gap-1.5">
            <svg width="16" height="16">
              <circle cx="8" cy="8" r="6.5" fill="white" stroke="#f59e0b" strokeWidth={2} />
              <circle cx="8" cy="8" r="2.5" fill="#f59e0b" />
            </svg>
            <span>Warning</span>
          </div>
          <div className="flex items-center gap-1.5">
            <div className="w-4 h-4 rounded border border-muted-foreground/30 relative overflow-hidden">
              <div className="absolute inset-0 bg-muted/20" />
              <svg width="100%" height="100%" viewBox="0 0 100 100" preserveAspectRatio="none">
                <line x1="0" y1="100" x2="100" y2="0" stroke="currentColor" strokeWidth="20" strokeOpacity="0.2" />
              </svg>
            </div>
            <span>Excluded</span>
          </div>
        </div>

        {/* Zoom controls */}
        <div className="flex items-center gap-1">
          {isZoomed && (
            <button
              onClick={handleReset}
              title="Reset zoom"
              className="flex items-center gap-1 px-2 py-1 text-[11px] text-muted-foreground hover:text-foreground rounded hover:bg-muted transition-colors"
            >
              <RefreshCcw className="h-3 w-3" />
              <span>Reset</span>
            </button>
          )}
          <button
            onClick={handleZoomOut}
            disabled={!isZoomed}
            title="Zoom out"
            className="w-7 h-7 flex items-center justify-center rounded border border-border hover:bg-muted text-muted-foreground hover:text-foreground disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
          >
            <ZoomOut className="h-3.5 w-3.5" />
          </button>
          <button
            onClick={handleZoomIn}
            disabled={zoomEnd - zoomStart < 3}
            title="Zoom in"
            className="w-7 h-7 flex items-center justify-center rounded border border-border hover:bg-muted text-muted-foreground hover:text-foreground disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
          >
            <ZoomIn className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <ResponsiveContainer width="100%" height={270}>
        <ComposedChart data={visibleData} margin={{ top: 8, right: 20, left: 0, bottom: 8 }}>
          <defs>
            {/*
              FLOATING BAND TECHNIQUE:
              bandHigh area fills from chart floor → top with grey
              bandLow area fills from chart floor → low line with background color (masks the bottom)
              Net result: only bandLow → bandHigh region is grey
            */}
            <linearGradient id="bandGradient" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#94a3b8" stopOpacity={0.55} />
              <stop offset="100%" stopColor="#94a3b8" stopOpacity={0.30} />
            </linearGradient>
            {/* background-color mask — uses hsl CSS variable so it works in light & dark mode */}
            <linearGradient id="bgMask" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="hsl(var(--background))" stopOpacity={1} />
              <stop offset="100%" stopColor="hsl(var(--background))" stopOpacity={1} />
            </linearGradient>
            {/* Hatch pattern for excluded training data */}
            <pattern id="hatchPattern" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="10" height="10" fill="rgba(148,163,184,0.05)" />
              <line x1="0" y1="0" x2="0" y2="10" stroke="rgba(148,163,184,0.2)" strokeWidth="3" />
            </pattern>
          </defs>

          <CartesianGrid
            strokeDasharray="4 4"
            stroke="hsl(var(--border))"
            strokeOpacity={0.45}
            horizontal={true}
            vertical={false}
          />

          <XAxis
            dataKey="timestamp"
            type="number"
            scale="time"
            domain={["dataMin", "dataMax"]}
            tickFormatter={(v) => format(new Date(v), "MMM d")}
            tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
            tickLine={false}
            axisLine={{ stroke: "hsl(var(--border))", strokeOpacity: 0.5 }}
          />
          <YAxis
            domain={[domainMin - bottomPad, domainMax + topPad]}
            tick={{ fontSize: 11, fill: "hsl(var(--muted-foreground))" }}
            tickLine={false}
            axisLine={false}
            width={52}
            tickFormatter={(v) => {
              const abs = Math.abs(v);
              if (abs >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
              if (abs >= 1_000) return `${(v / 1_000).toFixed(0)}k`;
              return Number(v).toFixed(0);
            }}
          />

          <Tooltip
            content={<CustomTooltip />}
            cursor={{ stroke: "#94a3b8", strokeWidth: 1, strokeDasharray: "4 3" }}
          />

          {/* ── Excluded regions (hatched) ── */}
          {excludedSegments.map((seg, i) => (
            <ReferenceArea
              key={i}
              x1={seg.start}
              x2={seg.end}
              fill="url(#hatchPattern)"
              stroke="none"
              fillOpacity={1}
              isFront={false}
            />
          ))}

          {/* ── Latest Run Indicator ── */}
          {visibleData.length > 0 && (
            <ReferenceLine
              x={visibleData[visibleData.length - 1].timestamp}
              stroke="hsl(var(--primary))"
              strokeDasharray="3 3"
              strokeWidth={1}
            >
              <RechartsLabel
                value="Current Time"
                position="top"
                fill="hsl(var(--primary))"
                fontSize={10}
                fontWeight="500"
                offset={10}
              />
            </ReferenceLine>
          )}

          {/* ── Threshold band (floating) ── */}
          {hasThreshold && (
            <>
              {/* Step 1: grey fill from floor up to bandHigh */}
              <Area
                type="monotone"
                dataKey="bandHigh"
                stroke="#94a3b8"
                strokeWidth={1.5}
                strokeOpacity={0.6}
                fill="url(#bandGradient)"
                fillOpacity={1}
                dot={false}
                activeDot={false}
                legendType="none"
                isAnimationActive={false}
                connectNulls
              />
              {/* Step 2: background-colored fill from floor up to bandLow (masks lower region) */}
              <Area
                type="monotone"
                dataKey="bandLow"
                stroke="#94a3b8"
                strokeWidth={1.5}
                strokeOpacity={0.6}
                fill="url(#bgMask)"
                fillOpacity={1}
                dot={false}
                activeDot={false}
                legendType="none"
                isAnimationActive={false}
                connectNulls
              />
            </>
          )}

          {/* Manual mode reference lines */}
          {!isAuto && expectedMin !== undefined && (
            <ReferenceLine
              y={expectedMin}
              stroke="#94a3b8"
              strokeDasharray="5 3"
              strokeWidth={1.5}
              label={{ value: "Min", position: "insideBottomLeft", fontSize: 10, fill: "#94a3b8" }}
            />
          )}
          {!isAuto && expectedMax !== undefined && (
            <ReferenceLine
              y={expectedMax}
              stroke="#94a3b8"
              strokeDasharray="5 3"
              strokeWidth={1.5}
              label={{ value: "Max", position: "insideTopLeft", fontSize: 10, fill: "#94a3b8" }}
            />
          )}

          {/* ── Forecast line (AI prediction) ── */}
          <Line
            type="monotone"
            dataKey="expected_value"
            stroke="#94a3b8"
            strokeWidth={1.5}
            strokeDasharray="4 3"
            strokeOpacity={0.6}
            dot={false}
            activeDot={false}
            isAnimationActive={false}
            connectNulls
          />

          {/* ── Main metric line ── */}
          <Line
            type="monotone"
            dataKey="observed_value"
            stroke="#3b7de8"
            strokeWidth={2.5}
            dot={(props) => <CustomDot {...props} onPointClick={onPointClick} />}
            activeDot={false}
            connectNulls
            isAnimationActive={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div >
  );
}
