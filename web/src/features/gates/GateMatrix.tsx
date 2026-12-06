import { useState } from "react";
import { num } from "../../shared/format";
import type { Report, Split } from "../../shared/types";
import styles from "./GateMatrix.module.css";

const GATES = [
  { key: "uat", label: "Today's acceptance tests" },
  { key: "random", label: "Random cases" },
  { key: "boundary", label: "Aimed cases" },
  { key: "crash", label: "Failure injection" },
  { key: "dual", label: "Dual run" },
] as const;

/** Fault kind by gate: on how many estates the gate exposed the fault when it was injected alone. */
export function GateMatrix({ r, split }: { r: Report; split: Split }) {
  const n = split.seeds.length;
  const [only, setOnly] = useState<"all" | "missed">("all");
  const rows = Object.entries(split.gates)
    .filter(([, g]) => only === "all" || g.uat < n || g.random < n)
    .sort(([a], [b]) => a.localeCompare(b));
  return (
    <section className={styles.wrap} aria-labelledby="gates-h">
      <div className={styles.head}>
        <div>
          <h2 id="gates-h">Which gate exposes which fault</h2>
          <p>Each fault injected alone into the converted code and run against the stored procedures, on {n} estates.</p>
        </div>
        <div className={styles.toggle} role="group" aria-label="Rows">
          <button aria-pressed={only === "all"} onClick={() => setOnly("all")}>Every fault</button>
          <button aria-pressed={only === "missed"} onClick={() => setOnly("missed")}>Faults today's tests miss</button>
        </div>
      </div>
      {rows.length === 0 ? (
        <p className={styles.empty}>Today's tests catch every fault on every estate here. Switch back to every fault.</p>
      ) : (
        <div className={styles.scroll}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Procedure</th>
                <th scope="col">Fault</th>
                {GATES.map((g) => <th scope="col" key={g.key}>{g.label}</th>)}
                <th scope="col" className={styles.num}>Wrong results in a month if shipped</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(([f, g]) => {
                const [proc, kind] = f.split(".");
                return (
                  <tr key={f}>
                    <td><code>{proc}</code></td>
                    <td>{r.faults[kind] ?? kind}</td>
                    {GATES.map((x) => {
                      const v = g[x.key];
                      return (
                        <td key={x.key} className={styles.cell}>
                          <span className={styles.dot} data-level={v === n ? "all" : v === 0 ? "none" : "some"}
                                title={`${x.label}: exposed on ${v} of ${n} estates`}>
                            {v === n ? "✓" : v === 0 ? "" : `${v}/${n}`}
                          </span>
                          <span className={styles.sr}>{v} of {n}</span>
                        </td>
                      );
                    })}
                    <td className={styles.num}>{num(g.after_calls)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
