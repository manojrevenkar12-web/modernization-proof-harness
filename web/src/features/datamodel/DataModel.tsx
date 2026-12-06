import { num } from "../../shared/format";
import type { DataModel as DM } from "../../shared/types";
import styles from "./DataModel.module.css";

const LABELS = {
  embed: { name: "Entries and history inside the payment", note: "Implemented" },
  reference: { name: "One collection per table", note: "A straight port" },
  over_embed: { name: "Entries inside the account", note: "Statements in one read" },
} as const;

export function DataModel({ dm }: { dm: DM | null }) {
  return (
    <section className={styles.wrap} aria-labelledby="dm-h">
      <h2 id="dm-h">Three document models, one month of traffic</h2>
      {!dm ? (
        <p className={styles.empty}>No data-model run yet. Run <code>mph model</code>, then <code>mph report</code>.</p>
      ) : (
        <>
          <p className={styles.lead}>Projected to {num(dm.payments_per_day_production)} payments a day.</p>
          <div className={styles.cards}>
            {(Object.keys(LABELS) as (keyof typeof LABELS)[]).map((k) => {
              const x = dm.models[k];
              const limit = x.days_to_16mb != null;
              return (
                <article key={k} className={`${styles.card} ${k === "embed" ? styles.chosen : ""}`}>
                  <header>
                    <h3>{LABELS[k].name}</h3>
                    <span className={styles.note}>{LABELS[k].note}</span>
                  </header>
                  <dl>
                    <div><dt>Documents written per posting</dt><dd>{num(x.docs_per_posting, 1)}</dd></div>
                    <div><dt>Documents read per statement</dt><dd>{num(x.statement_docs_read, 1)}</dd></div>
                    <div><dt>Largest document after a month</dt><dd>{num(x.largest_doc_bytes / 1024, 1)} KB</dd></div>
                    <div className={limit ? styles.warn : undefined}>
                      <dt>Reaches the 16 MB document limit</dt>
                      <dd>{limit ? `in ${num(x.days_to_16mb)} days` : "never"}</dd>
                    </div>
                  </dl>
                  <p className={styles.tx}>Transaction: {x.transaction}</p>
                </article>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}
