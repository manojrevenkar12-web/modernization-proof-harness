export type Design = "manual_rewrite" | "ai_alone" | "harness";
export type CI = { mean: number | null; lo: number | null; hi: number | null; n: number };
export type Gate = { random: number; uat: number; boundary: number; crash: number; dual: number; after_calls: number };

export type Split = {
  split: string;
  seeds: number[];
  designs: Record<string, Record<string, CI>>;
  paired: Record<string, CI>;
  power: Record<string, CI>;
  never_caught: Record<string, number>;
  escaped: Record<string, Record<string, number>>;
  gates: Record<string, Gate>;
  reference_mismatches: number;
  cases: Record<string, number>;
};

export type Claim = { id: string; owner: string; claim: string; value: number | null; against: number | null; passed: boolean };

export type DataModel = {
  payments_per_day_production: number;
  models: Record<"embed" | "reference" | "over_embed", {
    docs_per_posting: number;
    statement_docs_read: number;
    largest_doc_bytes: number;
    days_to_16mb: number | null;
    indexes: string[];
    transaction: string;
  }>;
};

export type Report = {
  primary: "dev" | "heldout";
  dev: Split;
  heldout: Split | null;
  claims: Claim[];
  data_model: DataModel | null;
  names: Record<string, string>;
  what: Record<string, string>;
  faults: Record<string, string>;
  profiles: Record<string, { lines: number; writes: number; features: string[] }>;
};
