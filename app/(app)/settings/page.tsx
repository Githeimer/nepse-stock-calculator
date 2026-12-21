import { Suspense } from "react";
import { SettingsLoader } from "./settings-loader";
import { NotifyLoader } from "./notify-loader";

export default function SettingsPage() {
  return (
    <div className="settings">
      <h1>Settings</h1>
      <Suspense fallback={<p className="muted">Loading notifications…</p>}>
        <NotifyLoader />
      </Suspense>
      <h2 className="settings-sub">Fees and tax</h2>
      <p className="muted">
        These rates pre-fill new buys and sales. Transactions you've already saved keep the amounts they were saved
        with.
      </p>
      <Suspense fallback={<p className="muted">Loading settings…</p>}>
        <SettingsLoader />
      </Suspense>
    </div>
  );
}