import type { Claim } from "../../shared/types";
import styles from "./Claims.module.css";

const fmt = (v: number | null) =>
  v == null ? "–" : Math.abs(v) >= 100 ? Math.round(v).toLocaleString("en-GB")
    : Number.isInteger(v) ? String(v) : v.toFixed(2);

export function Claims({ claims, split }: { claims: Claim[]; split: string }) {
  const held = claims.filter((c) => c.passed).length;
  return (
    <section className={styles.wrap} aria-labelledby="claims-h">
      <h2 id="claims-h">Claims written before the held-out run</h2>
      <p className={styles.lead}>{held} of {claims.length} hold on the {split === "heldout" ? "held-out" : "development"} estates.</p>
      {claims.length === 0 ? <p className={styles.lead}>No claims in configs/evals.yml.</p> : (
        <ul className={styles.list}>
          {claims.map((c) => (
            <li key={c.id} className={c.passed ? styles.pass : styles.fail}>
              <span className={styles.badge}>{c.passed ? "Holds" : "Fails"}</span>
              <span>{c.claim}</span>
              <span className={styles.val}>{fmt(c.value)} <small>against {fmt(c.against)}</small></span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
