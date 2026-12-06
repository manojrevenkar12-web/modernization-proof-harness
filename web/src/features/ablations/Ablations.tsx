import { signed } from "../../shared/format";
import type { Report, Split } from "../../shared/types";
import styles from "./Ablations.module.css";

const MEASURES = [
  { key: "faults_escaped", label: "Faults reaching production", d: 1 },
  { key: "hours_to_cutover", label: "Hours to cutover", d: 1 },
] as const;

/** One switch off at a time; bars are the change against the full harness on the same estates. */
export function Ablations({ r, split }: { r: Report; split: Split }) {
  const keys = Object.keys(split.designs).filter((k) => k.startsWith("harness_"));
  if (keys.length === 0) return null;
  return (
    <section className={styles.wrap} aria-labelledby="abl-h">
      <h2 id="abl-h">Turn one part off</h2>
      <div className={styles.grid}>
        {MEASURES.map((m) => {
          const vals = keys.map((k) => split.paired[`${k}.${m.key}`]?.mean ?? 0);
          const max = Math.max(...vals.map(Math.abs), 0.001);
          return (
            <figure key={m.key} className={styles.fig}>
              <figcaption>{m.label}, change against the full harness</figcaption>
              <ul>
                {keys.map((k, i) => (
                  <li key={k}>
                    <span className={styles.label}>{r.names[k]}</span>
                    <span className={styles.axis}>
                      <span className={styles.bar} data-dir={vals[i] > 0 ? "worse" : vals[i] < 0 ? "better" : "same"}
                            style={{ width: `${(Math.abs(vals[i]) / max) * 100}%` }}
                            title={`${r.names[k]}: ${signed(vals[i], m.d)}`} />
                    </span>
                    <span className={styles.value}>{signed(vals[i], m.d)}</span>
                  </li>
                ))}
              </ul>
            </figure>
          );
        })}
      </div>
    </section>
  );
}
