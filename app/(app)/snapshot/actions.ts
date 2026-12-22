"use server";

import { revalidatePath } from "next/cache";
import { createClient } from "@/lib/supabase/server";
import { parseSnapshotFiles } from "@/lib/meroshare";

export type UploadState = { error: string | null; notes: string[]; savedAt: number };

const MAX_FILE_BYTES = 512 * 1024;

export async function uploadSnapshot(_prev: UploadState, formData: FormData): Promise<UploadState> {
  const fail = (error: string): UploadState => ({ error, notes: [], savedAt: 0 });

  const files = formData
    .getAll("files")
    .filter((f): f is File => f instanceof File && f.size > 0);
  if (files.length === 0) return fail("Choose your Meroshare CSV files first.");
  if (files.length > 2) return fail("Upload two files at most: the shares file and the WACC report.");
  if (files.some((f) => f.size > MAX_FILE_BYTES)) {
    return fail("These files are much larger than Meroshare exports usually are.");
  }

  const parsed = parseSnapshotFiles(await Promise.all(files.map((f) => f.text())));
  if ("error" in parsed) return fail(parsed.error);

  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) return fail("Your session expired. Sign in again.");

  const { data: snapshot, error: snapshotError } = await supabase
    .from("snapshots")
    .insert({ user_id: user.id })
    .select("id")
    .single();
  if (snapshotError || !snapshot) return fail(`Couldn't save the snapshot: ${snapshotError?.message}`);

  const { error: holdingsError } = await supabase.from("snapshot_holdings").insert(
    parsed.holdings.map((h) => ({
      user_id: user.id,
      snapshot_id: snapshot.id,
      symbol: h.symbol,
      quantity: h.quantity,
      wacc: h.wacc,
      wacc_quantity: h.waccQuantity,
      wacc_date: h.waccDate,
    }))
  );
  if (holdingsError) {
    await supabase.from("snapshots").delete().eq("id", snapshot.id);
    return fail(`Couldn't save the holdings: ${holdingsError.message}`);
  }

  await supabase.from("snapshots").delete().neq("id", snapshot.id);

  revalidatePath("/snapshot");
  revalidatePath("/tracker", "layout");
  return { error: null, notes: parsed.notes, savedAt: Date.now() };
}

export type WaccState = { error: string | null; savedAt: number };

export async function setWacc(_prev: WaccState, formData: FormData): Promise<WaccState> {
  const symbol = String(formData.get("symbol") ?? "").trim().toUpperCase();
  const wacc = Number(formData.get("wacc"));

  if (!/^[A-Z0-9]{1,20}$/.test(symbol)) return { error: "Unknown stock.", savedAt: 0 };
  if (!Number.isFinite(wacc) || wacc <= 0) return { error: "Enter a WACC above zero.", savedAt: 0 };

  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) return { error: "Your session expired. Sign in again.", savedAt: 0 };

  const { error } = await supabase.from("wacc_overrides").upsert(
    { user_id: user.id, symbol, wacc: Math.round(wacc * 10000) / 10000, updated_at: new Date().toISOString() },
    { onConflict: "user_id,symbol" }
  );
  if (error) return { error: `Couldn't save: ${error.message}`, savedAt: 0 };

  revalidatePath("/snapshot");
  return { error: null, savedAt: Date.now() };
}

export async function resetWacc(formData: FormData) {
  const symbol = String(formData.get("symbol") ?? "").trim().toUpperCase();
  if (!/^[A-Z0-9]{1,20}$/.test(symbol)) return;
  const supabase = await createClient();
  await supabase.from("wacc_overrides").delete().eq("symbol", symbol);
  revalidatePath("/snapshot");
}