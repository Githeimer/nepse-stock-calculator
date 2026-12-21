import { Suspense } from "react";
import { PlanDialog } from "./plan-dialog";
import { PlansView } from "./plans-view";

export default function PlansPage() {
  return (
    <div className="plans">
      <div className="plans-head">
        <div>
          <h1>Plans</h1>
          <p className="muted">Targets and buy zones for any stock, owned or not.</p>
        </div>
        <PlanDialog label="Add plan" className="btn primary" />
      </div>
      <Suspense fallback={<p className="muted">Loading plans…</p>}>
        <PlansView />
      </Suspense>
    </div>
  );
}