"use client";

import { useActionState, useState } from "react";
import {
  connectTelegram,
  disconnectTelegram,
  saveNotify,
  type LinkState,
  type NotifyState,
} from "./notify-actions";

interface Props {
  loginEmail: string;
  initial: { email_on: boolean; telegram_on: boolean; summary_on: boolean; alert_emails: string[] };
  linkedAt: string | null;
}

const MAX_EMAILS = 3;
const initialNotify: NotifyState = { error: null, savedAt: 0 };
const initialLink: LinkState = { link: null, error: null };

export function NotifyForm({ loginEmail, initial, linkedAt }: Props) {
  const [state, formAction, pending] = useActionState(saveNotify, initialNotify);
  const [linkState, linkAction, linking] = useActionState(() => connectTelegram(), initialLink);
  const [emails, setEmails] = useState<string[]>(initial.alert_emails.length ? initial.alert_emails : [""]);

  function update(i: number, value: string) {
    setEmails(emails.map((e, j) => (j === i ? value : e)));
  }

  return (
    <section className="notify">
      <h2>Notifications</h2>

      <form action={formAction} className="notify-form">
        <div className="field">
          Send emails to
          {emails.map((email, i) => (
            <div key={i} className="email-row">
              <input
                name="alert_email"
                type="email"
                value={email}
                placeholder={i === 0 ? loginEmail : "another address"}
                onChange={(e) => update(i, e.target.value)}
                aria-label={`Email address ${i + 1}`}
              />
              {emails.length > 1 && (
                <button
                  className="link small danger"
                  type="button"
                  onClick={() => setEmails(emails.filter((_, j) => j !== i))}
                >
                  Remove
                </button>
              )}
            </div>
          ))}
          {emails.length < MAX_EMAILS && (
            <button className="link small add-email" type="button" onClick={() => setEmails([...emails, ""])}>
              Add another address
            </button>
          )}
          <span className="muted small">
            Leave empty to use your sign-in email ({loginEmail}). Every address gets the same alerts and summary.
          </span>
        </div>

        <label className="check">
          <input type="checkbox" name="email_on" defaultChecked={initial.email_on} />
          Email alerts (near a target, or when Telegram isn't connected)
        </label>
        <label className="check">
          <input type="checkbox" name="telegram_on" defaultChecked={initial.telegram_on} />
          Telegram alerts when a range or stop-loss is hit
        </label>
        <label className="check">
          <input type="checkbox" name="summary_on" defaultChecked={initial.summary_on} />
          Daily summary email after the market closes
        </label>

        {state.error && <p className="error small">{state.error}</p>}
        {!state.error && state.savedAt > 0 && <p className="gain small">Saved.</p>}
        <div>
          <button className="btn primary" type="submit" disabled={pending}>
            {pending ? "Saving…" : "Save"}
          </button>
        </div>
      </form>

      <div className="telegram">
        <h3>Telegram</h3>
        {linkedAt ? (
          <form action={disconnectTelegram} className="telegram-row">
            <span className="gain">Connected</span>
            <button className="link small danger" type="submit">
              Disconnect
            </button>
          </form>
        ) : linkState.link ? (
          <div className="telegram-steps">
            <a className="btn primary" href={linkState.link} target="_blank" rel="noreferrer">
              Open Telegram
            </a>
            <p className="muted small">
              Press Start in the chat that opens. Within two minutes the bot replies "Connected"; then refresh this
              page. The link works once and expires in 15 minutes.
            </p>
          </div>
        ) : (
          <form action={linkAction} className="telegram-row">
            <span className="muted">Not connected. Without Telegram, alerts come by email.</span>
            <button className="btn" type="submit" disabled={linking}>
              {linking ? "Creating link…" : "Connect Telegram"}
            </button>
          </form>
        )}
        {linkState.error && <p className="error small">{linkState.error}</p>}
      </div>
    </section>
  );
}