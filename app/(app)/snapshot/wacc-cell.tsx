"use client";

import { useActionState, useEffect, useRef, useState } from "react";
import { resetWacc, setWacc, type WaccState } from "./actions";

interface Props {
  symbol: string;
  wacc: number | null;          // the value in use: yours if edited, else Meroshare's
  meroshare: number | null;     // Meroshare's value from the CSV
  edited: boolean;
}

const initialState: WaccState = { error: null, savedAt: 0 };

function fmt(n: number): string {
  return n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function WaccCell({ symbol, wacc, meroshare, edited }: Props) {
  const [editing, setEditing] = useState(false);
  const [state, formAction, pending] = useActionState(setWacc, initialState);
  const handled = useRef(0);

  useEffect(() => {
    if (state.savedAt && state.savedAt !== handled.current) {
      handled.current = state.savedAt;
      setEditing(false);
    }
  }, [state]);

  if (editing) {
    return (
      <form action={formAction} className="wacc-form">
        <input type="hidden" name="symbol" value={symbol} />
        <input
          name="wacc"
          type="number"
          min="0.0001"
          step="0.0001"
          inputMode="decimal"
          defaultValue={wacc ?? ""}
          aria-label={`WACC of ${symbol}`}
          autoFocus
          required
        />
        <button className="btn primary small" type="submit" disabled={pending}>
          Save
        </button>
        <button className="btn small" type="button" onClick={() => setEditing(false)}>
          Cancel
        </button>
        {state.error && <span className="error small">{state.error}</span>}
      </form>
    );
  }

  return (
    <div className="wacc-cell">
      <span>{wacc !== null ? fmt(wacc) : "—"}</span>
      {edited && (
        <span className="wacc-edited muted small">
          edited{meroshare !== null ? `, Meroshare ${fmt(meroshare)}` : ""}
        </span>
      )}
      <span className="wacc-links">
        <button className="link small" type="button" onClick={() => setEditing(true)}>
          {wacc === null ? "Add" : "Edit"}
        </button>
        {edited && (
          <form action={resetWacc}>
            <input type="hidden" name="symbol" value={symbol} />
            <button className="link small" type="submit">
              Reset
            </button>
          </form>
        )}
      </span>
    </div>
  );
}