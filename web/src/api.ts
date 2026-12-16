// Types for the API's JSON and one small fetch helper per endpoint (see api/main.py).
import { useCallback, useEffect, useState } from "react";

export type Level = "High" | "Medium" | "Low";

export interface Meta {
  dataset: string;
  accounts: number;
  payments: number;
  first_payment: string;
  last_payment: string;
  pipeline_ran: string;
  cases: number;
  not_reviewed: number;
}

export interface CaseRow {
  case_id: string;
  score: number;
  n_accounts: number;
  high_accounts: number;
  n_payments: number;
  start: string;
  end: string;
  patterns: string[];
  money: number;
  decision: string | null;
}

export interface Payment {
  txn_id: string;
  timestamp: string;
  from_account: string;
  to_account: string;
  amount: number;
  channel: string;
  device_id: string | null;
  trail?: boolean;
}

export interface CaseAccount {
  account_id: string;
  score: number;
  level: Level;
  reasons: string[];
  innocent_checks: string[];
  exposure: number;
}

export interface DecisionRow {
  case_id: string;
  decision: string;
  note: string;
  saved_at: string;
}

export interface CaseDetail {
  case: CaseRow;
  accounts: CaseAccount[];
  payments: Payment[];
  decisions: DecisionRow[];
  choices: string[];
}

export interface Overview {
  levels: Record<Level, number>;
  money_in_cases: number;
  high_per_day: { day: string; high: number }[];
  patterns: { pattern: string; cases: number }[];
  systems: Record<string, string | number>[];
}

export interface Ring {
  id: string;
  kind: "group" | "loop";
  found: string;
  score: number;
  reason: string;
  payments: Payment[];
  members: { account_id: string; level: Level }[];
}

export interface AccountRow {
  account_id: string;
  type: string;
  best_score: number;
  level: Level;
  cases: string[];
}

export interface Signal {
  account_id: string;
  time: string;
  family: string;
  signal: string;
  strength: number;
  evidence: string[];
  reason: string;
}

export interface AccountDetail {
  account_id: string;
  type: string;
  opened_on: string;
  best_score: number | null;
  level: Level | null;
  cases: string[];
  series: { midnight: string; score: number | null; exposure: number | null }[];
  signals: Signal[];
  checks: string[];
  payments: Payment[];
  total_payments: number;
}

export interface Why {
  time: string;
  xgb: number;
  reasons: { input: string; value: number; contribution: number }[];
}

export interface EvalTable {
  name: string;
  title: string;
  columns: string[];
  rows: Record<string, string | number>[];
}

/** GET a JSON endpoint; throws with the server's message when it fails. */
async function get<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail ?? `${response.status} ${path}`);
  return response.json();
}

export const api = {
  meta: () => get<Meta>("/api/meta"),
  overview: () => get<Overview>("/api/overview"),
  cases: () => get<CaseRow[]>("/api/cases"),
  case: (id: string) => get<CaseDetail>(`/api/cases/${id}`),
  rings: () => get<Ring[]>("/api/rings"),
  accounts: () => get<AccountRow[]>("/api/accounts"),
  account: (id: string) => get<AccountDetail>(`/api/accounts/${id}`),
  why: (id: string) => get<Why>(`/api/accounts/${id}/why`),
  evaluation: () => get<EvalTable[]>("/api/evaluation"),

  /** Save an analyst decision; returns the case's decision history. */
  async saveDecision(caseId: string, decision: string, note: string): Promise<DecisionRow[]> {
    const response = await fetch(`/api/cases/${caseId}/decision`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision, note }),
    });
    if (!response.ok) throw new Error((await response.json()).detail);
    return response.json();
  },
};

/** Load data once per `key`; returns the data, the error (if any) and a reload function. */
export function useData<T>(load: () => Promise<T>, key: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(() => {
    setError(null);
    load().then(setData).catch((e: Error) => setError(e.message));
  }, [key]); // reload only when the key changes, not on every new `load` function

  useEffect(() => {
    setData(null);
    reload();
  }, [reload]);

  return { data, error, reload };
}
