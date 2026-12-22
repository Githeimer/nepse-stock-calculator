"use server";

import { revalidatePath } from "next/cache";
import { createClient } from "@/lib/supabase/server";
import { TELEGRAM_BOT } from "@/lib/config";

export type NotifyState = { error: string | null; savedAt: number };
export type LinkState = { link: string | null; error: string | null };

const MAX_EMAILS = 3;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export async function saveNotify(_prev: NotifyState, formData: FormData): Promise<NotifyState> {
  const emails = [
    ...new Set(
      formData
        .getAll("alert_email")
        .map((v) => String(v).trim().toLowerCase())
        .filter(Boolean)
    ),
  ];
  if (emails.length > MAX_EMAILS) return { error: `Add ${MAX_EMAILS} addresses at most.`, savedAt: 0 };
  const bad = emails.find((e) => !EMAIL.test(e) || e.length > 254);
  if (bad) return { error: `"${bad}" isn't a valid email address.`, savedAt: 0 };

  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) return { error: "Your session expired. Sign in again.", savedAt: 0 };

  const { error } = await supabase.from("notify_settings").upsert(
    {
      user_id: user.id,
      email_on: formData.get("email_on") === "on",
      telegram_on: formData.get("telegram_on") === "on",
      summary_on: formData.get("summary_on") === "on",
      alert_emails: emails,
      updated_at: new Date().toISOString(),
    },
    { onConflict: "user_id" }
  );
  if (error) return { error: `Couldn't save: ${error.message}`, savedAt: 0 };

  revalidatePath("/settings");
  return { error: null, savedAt: Date.now() };
}

export async function connectTelegram(): Promise<LinkState> {
  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) return { link: null, error: "Your session expired. Sign in again." };

  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const bytes = crypto.getRandomValues(new Uint8Array(10));
  const code = Array.from(bytes, (b) => alphabet[b % alphabet.length]).join("");

  const { error } = await supabase.from("notify_settings").upsert(
    {
      user_id: user.id,
      telegram_code: code,
      telegram_code_expires: new Date(Date.now() + 15 * 60 * 1000).toISOString(),
    },
    { onConflict: "user_id" }
  );
  if (error) return { link: null, error: `Couldn't create a code: ${error.message}` };

  return { link: `https://t.me/${TELEGRAM_BOT}?start=${code}`, error: null };
}

export async function disconnectTelegram() {
  const supabase = await createClient();
  await supabase.from("telegram_links").delete().neq("chat_id", 0);
  revalidatePath("/settings");
}