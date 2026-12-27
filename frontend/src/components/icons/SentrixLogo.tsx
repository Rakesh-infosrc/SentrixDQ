import * as React from "react";
import { cn } from "@/lib/utils";

export function SentrixLogo({ className = "h-8 w-8" }: { className?: string }) {
  const uid = React.useId().replace(/:/g, "");
  const bgId = `sdq-bg-${uid}`;
  const rimId = `sdq-rim-${uid}`;
  const prismId = `sdq-prism-${uid}`;
  const glassId = `sdq-glass-${uid}`;

  return (
    <svg
      viewBox="0 0 128 128"
      xmlns="http://www.w3.org/2000/svg"
      className={cn("shrink-0", className)}
      role="img"
      aria-label="SentrixDQ"
    >
      <defs>
        <linearGradient id={bgId} x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#0B1226" />
          <stop offset="55%" stopColor="#1E1B4B" />
          <stop offset="100%" stopColor="#0F172A" />
        </linearGradient>
        <linearGradient id={rimId} x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#38BDF8" />
          <stop offset="50%" stopColor="#818CF8" />
          <stop offset="100%" stopColor="#FF3621" />
        </linearGradient>
        <linearGradient id={prismId} x1="15%" y1="10%" x2="85%" y2="90%">
          <stop offset="0%" stopColor="#38BDF8" />
          <stop offset="50%" stopColor="#6366F1" />
          <stop offset="100%" stopColor="#06B6D4" />
        </linearGradient>
        <linearGradient id={glassId} x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.34" />
          <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0.04" />
        </linearGradient>
      </defs>

      <rect x="6" y="6" width="116" height="116" rx="28" fill={`url(#${bgId})`} stroke={`url(#${rimId})`} strokeWidth="4" />
      <path d="M10 34 C10 18 20 10 34 10 L94 10 C108 10 118 18 118 34 L118 52 C88 64 40 64 10 52 Z" fill={`url(#${glassId})`} />
      <path
        d="M64 22 L98 38 V66 C98 87 82 101 64 107 C46 101 30 87 30 66 V38 Z"
        fill={`url(#${prismId})`}
        fillOpacity="0.22"
        stroke="#7DD3FC"
        strokeWidth="3.2"
        strokeLinejoin="round"
      />
      <path
        d="M44 64 L54 64 L60 50 L68 78 L75 59 L84 59"
        fill="none"
        stroke="#FFFFFF"
        strokeWidth="5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="88" cy="34" r="6" fill="#FF3621" stroke="#FFFFFF" strokeWidth="1.5" />
      <circle cx="42" cy="88" r="4.5" fill="#34D399" />
    </svg>
  );
}
