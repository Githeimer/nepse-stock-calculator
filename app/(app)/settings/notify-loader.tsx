import { connection } from "next/server";
import { createClient } from "@/lib/supabase/server";
import { NotifyForm } from "./notify-form";

export async function NotifyLoader() {
  await connection();
  const supabase = await createClient();
  const [{ data: auth }, settings, link] = await Promise.all([
    supabase.auth.getUser(),
    supabase.from("notify_settings").select("email_on, telegram_on, summary_on, alert_emails").maybeSingle(),
    supabase.from("telegram_links").select("linked_at").maybeSingle(),
  ]);

  return (
    <NotifyForm
      loginEmail={auth.user?.email ?? ""}
      initial={{
        email_on: settings.data?.email_on ?? true,
        telegram_on: settings.data?.telegram_on ?? true,
        summary_on: settings.data?.summary_on ?? true,
        alert_emails: (settings.data?.alert_emails as string[] | null) ?? [],
      }}
      linkedAt={link.data?.linked_at ?? null}
    />
  );
}