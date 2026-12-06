export const num = (v: number | null | undefined, d = 0) =>
  v == null ? "–" : v.toLocaleString("en-GB", { minimumFractionDigits: d, maximumFractionDigits: d });
export const signed = (v: number | null | undefined, d = 0) =>
  v == null ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + num(Math.abs(v), d);
export const eur = (v: number | null | undefined) => (v == null ? "–" : "€" + num(v, 0));
export const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);
export const mean = (x: { mean: number | null } | undefined) => x?.mean ?? 0;
