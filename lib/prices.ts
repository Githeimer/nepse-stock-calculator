import type { SupabaseClient } from "@supabase/supabase-js";
import type { PriceRow } from "./types";

// The market price, unless this user set their own price after the last trade.
export async function loadPrices(
  supabase: SupabaseClient,
  symbols: string[]
): Promise<Map<string, PriceRow>> {
  const prices = new Map<string, PriceRow>();
  if (symbols.length === 0) return prices;

  const [market, manual] = await Promise.all([
    supabase
      .from("market_prices")
      .select("symbol, ltp, previous_close, price_time, source")
      .in("symbol", symbols),
    supabase.from("manual_prices").select("symbol, ltp, set_at").in("symbol", symbols),
  ]);
  if (market.error) throw new Error(market.error.message);
  if (manual.error) throw new Error(manual.error.message);

  for (const row of (market.data ?? []) as PriceRow[]) prices.set(row.symbol, row);

  for (const m of manual.data ?? []) {
    const current = prices.get(m.symbol);
    if (!current || Date.parse(m.set_at) > Date.parse(current.price_time)) {
      prices.set(m.symbol, {
        symbol: m.symbol,
        ltp: m.ltp,
        previous_close: current?.previous_close ?? null,
        price_time: m.set_at,
        source: "manual",
      });
    }
  }
  return prices;
}