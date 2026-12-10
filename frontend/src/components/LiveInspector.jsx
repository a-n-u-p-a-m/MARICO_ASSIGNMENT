import {
  ShoppingCart,
  ShieldAlert,
  Wrench,
  Sparkles,
  CheckCircle2,
  PackageX,
  FileJson,
} from "lucide-react";

export default function LiveInspector({ brief, callState, toolEvents, guardrails }) {
  const cart = callState?.cart;

  return (
    <aside className="flex flex-col h-full bg-slate-900/80 border border-slate-800 rounded-xl overflow-hidden">
      <div className="px-3 py-2.5 border-b border-slate-800 flex items-center justify-between">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
          Live Under-The-Hood Inspector
        </h2>
        {callState?.outcome && (
          <span className="px-2 py-0.5 text-[10px] font-semibold rounded bg-marico-teal/20 text-marico-teal border border-marico-teal/30">
            {callState.outcome}
          </span>
        )}
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-3 text-xs">
        {/* 1. Active Cart & Order State Machine */}
        <div className="p-3 rounded-lg bg-slate-950/70 border border-slate-800 space-y-2">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 font-semibold text-white">
              <ShoppingCart className="w-3.5 h-3.5 text-marico-teal" /> Deterministic Cart
            </span>
            <span className="text-[10px] text-slate-400">
              Identity:{" "}
              <strong
                className={
                  callState?.identity_status === "VERIFIED"
                    ? "text-emerald-400"
                    : callState?.identity_status === "WRONG_PERSON"
                    ? "text-rose-400"
                    : "text-amber-300"
                }
              >
                {callState?.identity_status || "UNVERIFIED"}
              </strong>
            </span>
          </div>

          {!cart || cart.items.length === 0 ? (
            <p className="text-[11px] text-slate-500">No validated SKUs in cart yet.</p>
          ) : (
            <>
              <div className="divide-y divide-slate-800">
                {cart.items.map((item) => (
                  <div key={item.sku_id} className="py-1.5 flex items-center justify-between gap-2">
                    <div>
                      <p className="font-medium text-slate-200">
                        {item.product_name} {item.pack_size}
                        {item.is_cross_sell && (
                          <span className="ml-1.5 px-1 py-0.5 text-[9px] rounded bg-purple-500/20 text-purple-300">
                            CROSS-SELL
                          </span>
                        )}
                      </p>
                      <p className="text-[10px] text-slate-400">
                        {item.sku_id} · {item.quantity_units} {item.selling_unit}(s) × ₹
                        {item.unit_billing_price_inr} (Stock: {item.available_stock_units})
                      </p>
                    </div>
                    <span className="font-semibold text-white">₹{item.line_total_inr}</span>
                  </div>
                ))}
              </div>
              <div className="pt-2 border-t border-slate-800 flex items-center justify-between">
                <span className="text-[11px] text-slate-400">
                  Readback:{" "}
                  <strong className={cart.readback_completed ? "text-emerald-400" : "text-amber-300"}>
                    {cart.readback_completed ? "DONE" : "PENDING"}
                  </strong>
                </span>
                <span className="text-sm font-bold text-marico-teal">
                  Total: ₹{cart.total_order_value_inr}
                </span>
              </div>
            </>
          )}
        </div>

        {/* 2. Confirmed OMS JSON Payload */}
        {callState?.oms_order && (
          <div className="p-3 rounded-lg bg-emerald-950/30 border border-emerald-500/30 space-y-1.5">
            <div className="flex items-center justify-between text-emerald-300 font-semibold">
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5" /> OMS Order Dispatched
              </span>
              <span className="inline-flex items-center gap-1 text-[10px]">
                <FileJson className="w-3 h-3" /> {callState.oms_order.order_id}
              </span>
            </div>
            <pre className="text-[10px] text-emerald-100/90 bg-slate-950/90 p-2 rounded overflow-x-auto max-h-40">
              {JSON.stringify(callState.oms_order, null, 2)}
            </pre>
          </div>
        )}

        {/* 3. Policy Guardrails Triggered */}
        {guardrails.length > 0 && (
          <div className="p-3 rounded-lg bg-amber-950/30 border border-amber-500/30 space-y-1.5">
            <span className="inline-flex items-center gap-1.5 font-semibold text-amber-300">
              <ShieldAlert className="w-3.5 h-3.5" /> Guardrails Enforced ({guardrails.length})
            </span>
            {guardrails.map((g, i) => (
              <div key={i} className="text-[11px] text-amber-100/90 bg-slate-950/60 p-2 rounded">
                <span className="font-mono text-[10px] text-amber-300">{g.guardrail}</span>
                <p className="mt-0.5 text-slate-300">{g.message}</p>
              </div>
            ))}
          </div>
        )}

        {/* 4. Pre-Call Intelligence Brief */}
        {brief && (
          <div className="p-3 rounded-lg bg-slate-950/70 border border-slate-800 space-y-2">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 font-semibold text-white">
                <Sparkles className="w-3.5 h-3.5 text-amber-400" /> Pre-Call Brief
              </span>
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                Priority {brief.eligibility.priority_score}/100
              </span>
            </div>

            <div className="space-y-1">
              <p className="text-[10px] uppercase text-slate-500 font-semibold">Top Overdue SKUs</p>
              {brief.top_replenishments.map((r) => (
                <div
                  key={r.sku_id}
                  className="flex items-center justify-between text-[11px] bg-slate-900/90 px-2 py-1 rounded"
                >
                  <span className="text-slate-200 truncate">
                    {r.sku_id} · {r.product_name} {r.pack_size}
                  </span>
                  <span className="text-marico-teal shrink-0">
                    Rec {r.recommended_qty} (Stk {r.available_stock_units})
                  </span>
                </div>
              ))}
            </div>

            {brief.cross_sell_recommendation && (
              <div className="p-2 rounded bg-purple-950/30 border border-purple-500/20">
                <p className="text-[10px] uppercase text-purple-300 font-semibold">
                  1-Per-Call Cross-Sell ({brief.cross_sell_recommendation.strategy})
                </p>
                <p className="text-[11px] text-slate-200 mt-0.5">
                  {brief.cross_sell_recommendation.product_name}{" "}
                  {brief.cross_sell_recommendation.pack_size} · ₹
                  {brief.cross_sell_recommendation.distributor_billing_price_inr} (Stk{" "}
                  {brief.cross_sell_recommendation.available_stock_units})
                </p>
              </div>
            )}

            {brief.out_of_stock_history?.length > 0 && (
              <div className="p-2 rounded bg-rose-950/20 border border-rose-500/20">
                <p className="inline-flex items-center gap-1 text-[10px] uppercase text-rose-300 font-semibold">
                  <PackageX className="w-3 h-3" /> OOS Historical SKUs (Blocked)
                </p>
                {brief.out_of_stock_history.map((o) => (
                  <p key={o.sku_id} className="text-[11px] text-rose-200/80 mt-0.5">
                    {o.sku_id} {o.product_name} {o.pack_size}
                  </p>
                ))}
              </div>
            )}
          </div>
        )}

        {/* 5. Deterministic Tool Audit Stream */}
        <div className="p-3 rounded-lg bg-slate-950/70 border border-slate-800 space-y-1.5">
          <span className="inline-flex items-center gap-1.5 font-semibold text-white">
            <Wrench className="w-3.5 h-3.5 text-blue-400" /> Tool Call Audit ({toolEvents.length})
          </span>
          {toolEvents.length === 0 ? (
            <p className="text-[11px] text-slate-500">Tool invocations appear live here.</p>
          ) : (
            toolEvents.map((ev, i) => (
              <div key={i} className="p-2 rounded bg-slate-900 border border-slate-800 text-[10px]">
                <div className="flex items-center justify-between">
                  <span className="font-mono font-semibold text-blue-300">{ev.tool}()</span>
                  <span
                    className={`px-1.5 py-0.5 rounded font-semibold ${
                      ev.ok ? "bg-emerald-500/20 text-emerald-300" : "bg-rose-500/20 text-rose-300"
                    }`}
                  >
                    {ev.code}
                  </span>
                </div>
                <p className="mt-1 text-slate-400">{ev.message}</p>
              </div>
            ))
          )}
        </div>
      </div>
    </aside>
  );
}
