export type PlanMode = "watch" | "summary" | "alert";
export type PlanDirection = "sell" | "buy";

export interface Plan {
  id: number;
  symbol: string;
  direction: PlanDirection;
  low: number;
  high: number;
  stop: number | null;
  near_pct: number;
  mode: PlanMode;
  note: string | null;
  zone_fired: boolean;
  near_fired: boolean;
  stop_fired: boolean;
}

export const PLAN_COLUMNS =
  "id, symbol, direction, low, high, stop, near_pct, mode, note, zone_fired, near_fired, stop_fired";

export const MODE_LABELS: Record<PlanMode, string> = { alert: "Alert", summary: "Summary", watch: "Watch" };

export function formatRange(p: Plan): string {
  const f = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return p.low === p.high ? f(p.low) : `${f(p.low)}–${f(p.high)}`;
}

// Where the price stands against the plan, in words.
export function planStatus(p: Plan, ltp: number | null): { text: string; tone: "gain" | "loss" | "muted" } {
  if (ltp === null) return { text: "No price yet", tone: "muted" };
  if (p.stop !== null && ltp <= p.stop) return { text: "Below stop-loss", tone: "loss" };
  if (ltp >= p.low && ltp <= p.high) return { text: "In range", tone: "gain" };
  if (p.direction === "sell") {
    if (ltp < p.low) return { text: `${(((p.low - ltp) / ltp) * 100).toFixed(1)}% below target`, tone: "muted" };
    return { text: `${(((ltp - p.high) / p.high) * 100).toFixed(1)}% above target`, tone: "gain" };
  }
  if (ltp > p.high) return { text: `${(((ltp - p.high) / ltp) * 100).toFixed(1)}% above buy zone`, tone: "muted" };
  return { text: `${(((p.low - ltp) / p.low) * 100).toFixed(1)}% below buy zone`, tone: "gain" };
}