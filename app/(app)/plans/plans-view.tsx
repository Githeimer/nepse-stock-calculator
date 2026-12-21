import Link from "next/link";
import { connection } from "next/server";
import { createClient } from "@/lib/supabase/server";
import { getTrackerData } from "@/lib/data";
import { loadPrices } from "@/lib/prices";
import { MODE_LABELS, PLAN_COLUMNS, formatRange, planStatus, type Plan, type PlanMode } from "@/lib/plans";
import { PlanDialog } from "./plan-dialog";
import { deletePlan, setPlanMode } from "./actions";

const GROUPS: { mode: PlanMode; title: string; line: string }[] = [
  { mode: "alert", title: "Alert", line: "Email when near, Telegram when the range or stop-loss is hit." },
  { mode: "summary", title: "Summary", line: "In the daily summary only." },
  { mode: "watch", title: "Watch", line: "No alerts. Listed at the end of the summary." },
];

export async function PlansView() {
  await connection();
  const supabase = await createClient();
  const { data, error } = await supabase.from("plans").select(PLAN_COLUMNS).order("symbol");
  if (error) return <p className="error">Couldn't load plans: {error.message}</p>;

  const plans = (data ?? []) as Plan[];
  if (plans.length === 0) {
    return <p className="muted">No plans yet. Add one for a stock you want to sell, buy, or average down.</p>;
  }

  const [prices, tracker] = await Promise.all([
    loadPrices(supabase, [...new Set(plans.map((p) => p.symbol))]),
    getTrackerData(),
  ]);
  const held = new Map(tracker.holdings.map((h) => [h.symbol, h.summary.held]));

  return (
    <>
      {GROUPS.map((g) => {
        const rows = plans.filter((p) => p.mode === g.mode);
        if (rows.length === 0) return null;
        return (
          <section key={g.mode} className="plan-group">
            <h2>{g.title}</h2>
            <p className="muted small">{g.line}</p>
            <div className="table-wrap">
              <table className="data plan-table">
                <thead>
                  <tr>
                    <th>Stock</th>
                    <th>Plan</th>
                    <th className="num">Range</th>
                    <th className="num">Stop</th>
                    <th className="num">LTP</th>
                    <th>Status</th>
                    <th>Mode</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => {
                    const price = prices.get(p.symbol);
                    const ltp = price ? price.ltp : null;
                    const status = planStatus(p, ltp);
                    const kitta = held.get(p.symbol);
                    return (
                      <tr key={p.id}>
                        <td>
                          {kitta !== undefined ? (
                            <Link href={`/tracker/${p.symbol}`}>{p.symbol}</Link>
                          ) : (
                            p.symbol
                          )}
                          <span className="muted small"> {kitta ? `${kitta} kitta` : "not held"}</span>
                          {p.note && <span className="plan-note muted small">{p.note}</span>}
                        </td>
                        <td>{p.direction === "sell" ? "Sell target" : "Buy zone"}</td>
                        <td className="num">{formatRange(p)}</td>
                        <td className="num">{p.stop !== null ? p.stop.toFixed(2) : "—"}</td>
                        <td className="num">{ltp !== null ? ltp.toFixed(2) : "—"}</td>
                        <td className={status.tone}>{status.text}</td>
                        <td>
                          <form action={setPlanMode} className="mode-switch">
                            <input type="hidden" name="id" value={p.id} />
                            {(["alert", "summary", "watch"] as PlanMode[]).map((m) => (
                              <button
                                key={m}
                                type="submit"
                                name="mode"
                                value={m}
                                aria-pressed={p.mode === m}
                                className="mode-btn"
                              >
                                {MODE_LABELS[m]}
                              </button>
                            ))}
                          </form>
                        </td>
                        <td>
                          <div className="row-actions">
                            <PlanDialog plan={p} label="Edit" className="link small" />
                            <form action={deletePlan}>
                              <input type="hidden" name="id" value={p.id} />
                              <button className="link small danger" type="submit">
                                Delete
                              </button>
                            </form>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        );
      })}
    </>
  );
}