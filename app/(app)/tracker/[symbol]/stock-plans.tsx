import Link from "next/link";
import { createClient } from "@/lib/supabase/server";
import { MODE_LABELS, PLAN_COLUMNS, formatRange, planStatus, type Plan } from "@/lib/plans";
import { PlanDialog } from "../../plans/plan-dialog";

export async function StockPlans({ symbol, ltp }: { symbol: string; ltp: number | null }) {
  const supabase = await createClient();
  const { data } = await supabase.from("plans").select(PLAN_COLUMNS).eq("symbol", symbol).order("low");
  const plans = (data ?? []) as Plan[];

  return (
    <section className="stock-plans">
      <div className="stock-plans-head">
        <h2>Plans</h2>
        <PlanDialog symbol={symbol} label="Add plan" className="link small" />
      </div>
      {plans.length === 0 ? (
        <p className="muted small">No targets or buy zones for {symbol} yet.</p>
      ) : (
        <ul className="stock-plan-list">
          {plans.map((p) => {
            const s = planStatus(p, ltp);
            return (
              <li key={p.id}>
                <span>
                  {p.direction === "sell" ? "Sell target" : "Buy zone"} {formatRange(p)}
                  {p.stop !== null && <span className="muted"> · stop {p.stop.toFixed(2)}</span>}
                </span>
                <span className={s.tone}>{s.text}</span>
                <span className="muted small">{MODE_LABELS[p.mode]}</span>
              </li>
            );
          })}
        </ul>
      )}
      {plans.length > 0 && (
        <Link className="link small" href="/plans">
          Manage plans
        </Link>
      )}
    </section>
  );
}