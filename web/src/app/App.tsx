import { useState } from "react";
import { Ablations } from "../features/ablations/Ablations";
import { Claims } from "../features/claims/Claims";
import { DataModel } from "../features/datamodel/DataModel";
import { Estate } from "../features/estate/Estate";
import { FaultFlow } from "../features/flow/FaultFlow";
import { GateMatrix } from "../features/gates/GateMatrix";
import { mean, num, pct } from "../shared/format";
import { EmptyState, ErrorState, Skeleton } from "../shared/states";
import type { Report } from "../shared/types";
import { useJSON } from "../shared/useJSON";
import styles from "./App.module.css";

export function App() {
  const [state, retry] = useJSON<Report>("data/report.json", (d) => !d.dev);
  return (
    <div className={styles.page}>
      {state.status === "loading" && <Skeleton label="Loading the report" />}
      {state.status === "error" && <ErrorState message={state.message} onRetry={retry} />}
      {state.status === "empty" && (
        <EmptyState title="No results yet">
          Run <code>mph dev</code>, <code>mph model</code> and <code>mph report</code>; the console reads the
          generated <code>data/report.json</code>.
        </EmptyState>
      )}
      {state.status === "ready" && <Board r={state.data} />}
    </div>
  );
}

function Board({ r }: { r: Report }) {
  const [which, setWhich] = useState<"dev" | "heldout">(r.primary);
  const split = (which === "heldout" ? r.heldout : r.dev) ?? r.dev;
  const h = split.designs.harness;
  return (
    <>
      <header className={styles.header}>
        <div className={styles.title}>
          <p className={styles.kicker}>modernization-proof-harness</p>
          <h1>Stored procedures to MongoDB, proven before cutover</h1>
          <p className={styles.lead}>
            An AI converts a payments ledger's PL/pgSQL to code on MongoDB. The harness runs every case and a month of
            traffic through the real stored procedures and the converted code, and decides what may go live.
          </p>
        </div>
        <div className={styles.split} role="tablist" aria-label="Estates">
          {(["dev", "heldout"] as const).map((s) => (
            <button key={s} role="tab" aria-selected={which === s} disabled={s === "heldout" && !r.heldout}
                    onClick={() => setWhich(s)}>
              {s === "dev" ? "Development estates" : "Held-out estates"}
              {s === "heldout" && !r.heldout && <small> not run yet</small>}
            </button>
          ))}
        </div>
      </header>
      <p className={styles.summary}>
        Of {num(mean(h.faults_injected), 1)} converter faults per estate, {num(mean(h.faults_escaped), 1)} reached
        production through the harness, against {num(mean(split.designs.ai_alone.faults_escaped), 1)} when the AI's
        output shipped after a glance. Aimed cases expose {pct(mean(split.power.boundary))} of possible faults; random
        inputs {pct(mean(split.power.random))}. Reference conversion mismatches: {split.reference_mismatches}.
      </p>
      <div className={styles.layout}>
        <main className={styles.main}>
          <FaultFlow r={r} split={split} />
          <GateMatrix r={r} split={split} />
          <Ablations r={r} split={split} />
          <DataModel dm={r.data_model} />
          <Claims claims={r.claims} split={r.primary} />
        </main>
        <Estate r={r} split={split} />
      </div>
    </>
  );
}
