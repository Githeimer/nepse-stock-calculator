"use client";

import { useActionState, useEffect, useRef, useState } from "react";
import { savePlan, type PlanState } from "./actions";
import type { Plan, PlanDirection, PlanMode } from "@/lib/plans";

interface Props {
  plan?: Plan;
  symbol?: string;
  label: string;
  className?: string;
}

export function PlanDialog({ plan, symbol, label, className }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [key, setKey] = useState(0);

  function open() {
    setKey((k) => k + 1);
    ref.current?.showModal();
  }

  return (
    <>
      <button className={className ?? "btn"} type="button" onClick={open}>
        {label}
      </button>
      <dialog ref={ref} className="dialog" aria-label={plan ? "Edit plan" : "Add plan"}>
        {key > 0 && <PlanForm key={key} plan={plan} symbol={symbol} onDone={() => ref.current?.close()} />}
      </dialog>
    </>
  );
}

const initialState: PlanState = { error: null, savedAt: 0 };

function PlanForm({ plan, symbol, onDone }: { plan?: Plan; symbol?: string; onDone: () => void }) {
  const [state, formAction, pending] = useActionState(savePlan, initialState);
  const [direction, setDirection] = useState<PlanDirection>(plan?.direction ?? "sell");
  const [low, setLow] = useState(plan ? String(plan.low) : "");
  const [high, setHigh] = useState(plan && plan.high !== plan.low ? String(plan.high) : "");
  const [near, setNear] = useState(String(plan?.near_pct ?? 2));
  const handled = useRef(0);

  useEffect(() => {
    if (state.savedAt && state.savedAt !== handled.current) {
      handled.current = state.savedAt;
      onDone();
    }
  }, [state, onDone]);

  // Where the heads-up email triggers, shown live as the numbers change.
  const lowNum = Number(low);
  const highNum = high.trim() === "" ? lowNum : Number(high);
  const nearNum = Number(near);
  let nearPreview: string | null = null;
  if (lowNum > 0 && highNum > 0 && Number.isFinite(nearNum)) {
    if (nearNum === 0) {
      nearPreview = "No heads-up email.";
    } else if (nearNum > 0) {
      const at = direction === "sell" ? lowNum * (1 - nearNum / 100) : highNum * (1 + nearNum / 100);
      const from = direction === "sell" ? `below ${lowNum.toFixed(2)}` : `above ${highNum.toFixed(2)}`;
      nearPreview = `You'll get an email when the price reaches ${at.toFixed(2)} (${nearNum}% ${from}).`;
    }
  }

  const fixedSymbol = plan?.symbol ?? symbol;

  return (
    <form action={formAction} className="form">
      <h2>{plan ? "Edit plan" : "Add plan"}</h2>
      {plan && <input type="hidden" name="id" value={plan.id} />}

      <div className="form-row">
        <label className="field">
          Symbol
          <input
            name="symbol"
            className="uppercase"
            defaultValue={fixedSymbol ?? ""}
            readOnly={Boolean(fixedSymbol)}
            autoComplete="off"
            required
          />
        </label>
        <label className="field">
          Kind
          <select name="direction" value={direction} onChange={(e) => setDirection(e.target.value as PlanDirection)}>
            <option value="sell">Sell target (above)</option>
            <option value="buy">Buy zone (below)</option>
          </select>
        </label>
      </div>

      <div className="form-row">
        <label className="field">
          {direction === "sell" ? "Target from" : "Buy zone from"}
          <input
            name="low"
            type="number"
            min="0.01"
            step="0.01"
            value={low}
            onChange={(e) => setLow(e.target.value)}
            required
          />
        </label>
        <label className="field">
          To (optional)
          <input
            name="high"
            type="number"
            min="0.01"
            step="0.01"
            value={high}
            onChange={(e) => setHigh(e.target.value)}
          />
        </label>
      </div>

      <div className="form-row">
        <label className="field">
          Stop-loss (optional)
          <input name="stop" type="number" min="0.01" step="0.01" defaultValue={plan?.stop ?? ""} />
        </label>
        <label className="field">
          Email me when within (%)
          <input
            name="near_pct"
            type="number"
            min="0"
            max="20"
            step="0.5"
            value={near}
            onChange={(e) => setNear(e.target.value)}
          />
        </label>
      </div>
      {nearPreview && <p className="muted small form-note">{nearPreview}</p>}

      <label className="field">
        Mode
        <select name="mode" defaultValue={(plan?.mode as PlanMode) ?? "summary"}>
          <option value="alert">Alert: email when near, Telegram when hit</option>
          <option value="summary">Summary: daily summary only</option>
          <option value="watch">Watch: no alerts</option>
        </select>
      </label>

      <label className="field">
        Note (optional)
        <input name="note" maxLength={200} defaultValue={plan?.note ?? ""} />
      </label>

      {state.error && (
        <p className="error" role="alert">
          {state.error}
        </p>
      )}

      <div className="form-actions">
        <button className="btn" type="button" onClick={onDone}>
          Cancel
        </button>
        <button className="btn primary" type="submit" disabled={pending}>
          {pending ? "Saving…" : "Save plan"}
        </button>
      </div>
    </form>
  );
}