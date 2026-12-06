import type { ReactNode } from "react";
import styles from "./states.module.css";

export function Skeleton({ label }: { label: string }) {
  return (
    <div className={styles.skeleton} aria-busy="true" aria-label={label} role="status">
      <div className={styles.line} style={{ width: "58%" }} />
      <div className={styles.line} style={{ width: "40%" }} />
      <div className={styles.block} />
      <div className={styles.line} style={{ width: "66%" }} />
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className={styles.panel} role="alert">
      <h2>The report did not load</h2>
      <p>{message}. Run <code>mph report</code> and serve <code>data/report.json</code> next to the console.</p>
      <button className={styles.button} onClick={onRetry}>Try again</button>
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className={styles.panel}>
      <h2>{title}</h2>
      <p>{children}</p>
    </div>
  );
}
