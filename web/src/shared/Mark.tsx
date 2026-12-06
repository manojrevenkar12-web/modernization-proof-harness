import type { Design } from "./types";

const VAR: Record<Design, string> = { manual_rewrite: "--manual", ai_alone: "--ai", harness: "--harness" };

/** The shape that goes with each design's colour, so identity never rests on colour alone. */
export function Mark({ design, size = 12 }: { design: Design; size?: number }) {
  const c = `var(${VAR[design]})`;
  const h = size / 2;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true" style={{ flex: "none" }}>
      {design === "harness" && <circle cx={h} cy={h} r={h - 1} fill={c} />}
      {design === "ai_alone" && <path d={`M${h} 1 L${size - 1} ${size - 1} L1 ${size - 1} Z`} fill={c} />}
      {design === "manual_rewrite" && <rect x={1.5} y={1.5} width={size - 3} height={size - 3} fill={c} />}
    </svg>
  );
}
