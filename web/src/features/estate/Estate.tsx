import type { Report, Split } from "../../shared/types";
import styles from "./Estate.module.css";

const FEATURE: Record<string, string> = {
  rounding: "rounding", range_table: "tier table", threshold: "threshold", date_bounds: "date bounds",
  effective_dating: "effective dates", nullable: "nullable", normalisation: "name normalising",
  idempotency: "idempotency key", grouping: "grouping", ordering: "ordering", status_literals: "statuses",
  balance_check: "funds check", cross_currency: "FX", date_window: "date window", multi_write: "several writes",
};

/** The estate as the harness read it: each stored procedure, its size and what the analysis found. */
export function Estate({ r, split }: { r: Report; split: Split }) {
  const procs = Object.entries(r.profiles).filter(([n]) => n !== "norm_name");
  const cases = (p: string) => ["boundary", "crash", "random"].reduce((s, k) => s + (split.cases[`${k}.${p}`] ?? 0), 0);
  return (
    <aside className={styles.wrap} aria-labelledby="estate-h">
      <h2 id="estate-h">The estate</h2>
      <p className={styles.lead}>PL/pgSQL functions, and what the analysis found in each.</p>
      <ul className={styles.list}>
        {procs.map(([name, p]) => (
          <li key={name}>
            <div className={styles.top}><code>{name}</code><span>{p.lines} lines{cases(name) ? ` · ${cases(name)} cases` : ""}</span></div>
            <div className={styles.tags}>
              {[...p.features, ...(p.writes >= 2 ? ["multi_write"] : [])].map((f) => <span key={f}>{FEATURE[f] ?? f}</span>)}
            </div>
          </li>
        ))}
      </ul>
    </aside>
  );
}
