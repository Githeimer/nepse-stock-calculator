"use server";

import { revalidatePath } from "next/cache";
import { createClient } from "@/lib/supabase/server";

export type PlanState = { error: string | null; savedAt: number };

const MODES = ["watch", "summary", "alert"];
const DIRECTIONS = ["sell", "buy"];

function readPrice(value: FormDataEntryValue | null): number | null {
  const s = String(value ?? "").trim();
  if (s === "") return null;
  const n = Number(s);
  return Number.isFinite(n) && n > 0 && Math.abs(n * 100 - Math.round(n * 100)) < 1e-6 ? n : NaN;
}

function refresh() {
  revalidatePath("/plans");
  revalidatePath("/tracker", "layout");
}

export async function savePlan(_prev: PlanState, formData: FormData): Promise<PlanState> {
  const fail = (error: string): PlanState => ({ error, savedAt: 0 });

  const id = Number(formData.get("id") || 0);
  const symbol = String(formData.get("symbol") ?? "").trim().toUpperCase();
  const direction = String(formData.get("direction") ?? "");
  const mode = String(formData.get("mode") ?? "summary");
  const low = readPrice(formData.get("low"));
  const highInput = readPrice(formData.get("high"));
  const stop = readPrice(formData.get("stop"));
  const nearPct = Number(formData.get("near_pct") || 0);
  const note = String(formData.get("note") ?? "").trim().slice(0, 200) || null;

  if (!/^[A-Z0-9]{1,20}$/.test(symbol)) return fail("Enter a valid stock symbol, like SHIVM.");
  if (!DIRECTIONS.includes(direction)) return fail("Choose a sell target or a buy zone.");
  if (!MODES.includes(mode)) return fail("Choose a mode.");
  if (low === null || Number.isNaN(low)) return fail("Enter the range's lower price.");
  const high = highInput ?? low;
  if (Number.isNaN(high)) return fail("Enter a valid upper price.");
  if (high < low) return fail("The upper price must be at or above the lower one.");
  if (stop !== null && Number.isNaN(stop)) return fail("Enter a valid stop-loss, or leave it empty.");
  if (stop !== null && stop >= low) return fail("The stop-loss must be below the range.");
  if (!Number.isFinite(nearPct) || nearPct < 0 || nearPct > 20) return fail("Near margin must be between 0 and 20%.");

  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) return fail("Your session expired. Sign in again.");

  // Saving re-arms every alert on the plan.
  const row = {
    symbol, direction, low, high, stop, near_pct: nearPct, mode, note,
    zone_fired: false, near_fired: false, stop_fired: false,
  };
  const { error } = id
    ? await supabase.from("plans").update(row).eq("id", id)
    : await supabase.from("plans").insert({ ...row, user_id: user.id });
  if (error) return fail(`Couldn't save the plan: ${error.message}`);

  refresh();
  return { error: null, savedAt: Date.now() };
}

export async function setPlanMode(formData: FormData) {
  const id = Number(formData.get("id"));
  const mode = String(formData.get("mode") ?? "");
  if (!Number.isInteger(id) || !MODES.includes(mode)) return;

  const supabase = await createClient();
  const change =
    mode === "alert" ? { mode, zone_fired: false, near_fired: false, stop_fired: false } : { mode };
  await supabase.from("plans").update(change).eq("id", id);
  refresh();
}

export async function deletePlan(formData: FormData) {
  const id = Number(formData.get("id"));
  if (!Number.isInteger(id)) return;
  const supabase = await createClient();
  await supabase.from("plans").delete().eq("id", id);
  refresh();
}