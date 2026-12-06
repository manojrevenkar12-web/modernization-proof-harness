import { motion, useReducedMotion } from "framer-motion";
import { Mark } from "../../shared/Mark";
import { eur, mean, num } from "../../shared/format";
import type { Design, Report, Split } from "../../shared/types";
import styles from "./FaultFlow.module.css";

const STOPS = [
  { key: "caught_review", label: "Caught in review", color: "var(--g-review)" },
  { key: "caught_tests_agent", label: "Fixed by the agent after a failing test", color: "var(--g-agent)" },
  { key: "caught_tests_human", label: "Fixed by people after a failing test", color: "var(--g-people)" },
  { key: "caught_dual_run", label: "Caught by the dual run", color: "var(--g-dual)" },
  { key: "faults_escaped", label: "Reached production", color: "var(--g-escaped)", hatch: true },
] as const;

const ORDER: Design[] = ["ai_alone", "manual_rewrite", "harness"];

/** Where each design's converter faults were stopped: one bar per design, same scale. */
export function FaultFlow({ r, split }: { r: Report; split: Split }) {
  const reduce = useReducedMotion();
  const totals = ORDER.map((d) => STOPS.reduce((s, x) => s + mean(split.designs[d][x.key]), 0));
  const max = Math.max(...totals, 1);
  return (
    <section className={styles.wrap} aria-labelledby="flow-h">
      <div className={styles.head}>
        <h2 id="flow-h">Where each converter fault stopped</h2>
        <p>Mean per estate. Faults made include those a fix introduced.</p>
      </div>
      <ol className={styles.legend} aria-label="Legend">
        {STOPS.map((s) => (
          <li key={s.key}><span className={`${styles.swatch} ${"hatch" in s ? styles.hatched : ""}`} style={{ background: s.color }} />{s.label}</li>
        ))}
      </ol>
      <div className={styles.rows}>
        {ORDER.map((d, i) => {
          const D = split.designs[d];
          return (
            <div key={d} className={`${styles.row} ${d === "harness" ? styles.primary : ""}`}>
              <div className={styles.name}>
                <Mark design={d} size={14} />
                <span>{r.names[d]}</span>
              </div>
              <div className={styles.track} role="img"
                   aria-label={`${r.names[d]}: ` + STOPS.map((s) => `${s.label} ${num(mean(D[s.key]), 1)}`).join(", ")}>
                {STOPS.map((s, j) => {
                  const v = mean(D[s.key]);
                  if (v <= 0) return null;
                  return (
                    <motion.span key={s.key} className={`${styles.seg} ${"hatch" in s ? styles.hatched : ""}`}
                      title={`${s.label}: ${num(v, 1)}`}
                      style={{ background: s.color, width: `${(v / max) * 100}%` }}
                      initial={reduce ? false : { scaleX: 0 }} animate={{ scaleX: 1 }}
                      transition={{ duration: 0.45, delay: i * 0.08 + j * 0.05, ease: [0.2, 0, 0, 1] }} />
                  );
                })}
              </div>
              <dl className={styles.facts}>
                <div><dt>Reached production</dt><dd>{num(mean(D.faults_escaped), 1)}</dd></div>
                <div><dt>Incidents</dt><dd>{num(mean(D.incident_faults), 1)}</dd></div>
                <div><dt>Hours to cutover</dt><dd>{num(mean(D.hours_to_cutover), 1)}</dd></div>
                <div><dt>Cost with incidents</dt><dd>{eur(mean(D.cost_eur))}</dd></div>
              </dl>
            </div>
          );
        })}
      </div>
    </section>
  );
}
