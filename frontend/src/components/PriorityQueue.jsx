import { useEffect, useState } from "react";
import { Clock, PhoneCall, ShieldBan, TrendingUp, Calculator } from "lucide-react";
import { api } from "../lib/api";

const TIME_SLOTS = [
  { label: "10:30 IST (Morning)", value: "10:30" },
  { label: "13:00 IST (Midday)", value: "13:00" },
  { label: "16:00 IST (Afternoon)", value: "16:00" },
  { label: "17:30 IST (Peak 40% Load)", value: "17:30" },
];

export default function PriorityQueue({ onDialRetailer }) {
  const [timeIst, setTimeIst] = useState("17:30");
  const [onlyInWindow, setOnlyInWindow] = useState(true);
  const [includeDnc, setIncludeDnc] = useState(true);
  const [queue, setQueue] = useState([]);
  const [loading, setLoading] = useState(false);

  // Interactive 5L/day Commercial Impact Calculator controls
  const [dailyOutlets, setDailyOutlets] = useState(500000);
  const [conversionPct, setConversionPct] = useState(34);
  const [aovLiftPct, setAovLiftPct] = useState(12);

  useEffect(() => {
    setLoading(true);
    api
      .getPriorityQueue({
        time_ist: timeIst,
        only_in_window: onlyInWindow,
        include_dnc: includeDnc,
        limit: 50,
      })
      .then(setQueue)
      .finally(() => setLoading(false));
  }, [timeIst, onlyInWindow, includeDnc]);

  // 5 Lakh/day scale math (mirrors docs/ARCHITECTURE_AND_SCALE.md)
  const connectRate = 0.6;
  const connectedCalls = Math.round(dailyOutlets * connectRate);
  const peakWindowAttempts = Math.round(dailyOutlets * 0.4 * 1.5);
  const peakConcurrent = Math.round((peakWindowAttempts * 100) / 7200);
  const ordersPerDay = Math.round(connectedCalls * (conversionPct / 100));
  const baselineAov = 6336;
  const projectedAov = Math.round(baselineAov * (1 + aovLiftPct / 100));
  const aiCostPerCall = 3.1;
  const humanCostPerCall = 35;
  const costPerOrderAi = ordersPerDay > 0 ? ((connectedCalls * aiCostPerCall) / ordersPerDay).toFixed(1) : "0";
  const dailySavingsCr = (((connectedCalls * (humanCostPerCall - aiCostPerCall)) / 1e7)).toFixed(2);
  const dailyGmvCr = ((ordersPerDay * projectedAov) / 1e7).toFixed(1);

  return (
    <div className="space-y-5">
      {/* Section 1: Interactive 5-Lakh/Day Commercial Impact & Scale Simulator */}
      <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="inline-flex items-center gap-2 text-base font-semibold text-white">
              <Calculator className="w-4 h-4 text-marico-teal" /> 5 Lakh Outlets/Day Scale & Commercial Impact Model
            </h2>
            <p className="text-xs text-slate-400">
              Anchored to Marico dataset metrics (40% peak load in 17:00–19:00 IST, ₹6,336 baseline AOV, 20% retailer margin).
            </p>
          </div>
          <span className="px-2.5 py-1 text-[11px] font-semibold rounded-lg bg-marico-teal/15 text-marico-teal border border-marico-teal/30">
            Deliverables B & D Live Simulator
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
          <label className="space-y-1">
            <div className="flex justify-between text-slate-300">
              <span>Daily Outlets Dialed</span>
              <strong className="text-white">{dailyOutlets.toLocaleString()}</strong>
            </div>
            <input
              type="range"
              min={50000}
              max={1000000}
              step={50000}
              value={dailyOutlets}
              onChange={(e) => setDailyOutlets(Number(e.target.value))}
              className="w-full accent-teal-400"
            />
          </label>
          <label className="space-y-1">
            <div className="flex justify-between text-slate-300">
              <span>Connected Order Conversion</span>
              <strong className="text-white">{conversionPct}%</strong>
            </div>
            <input
              type="range"
              min={20}
              max={50}
              step={1}
              value={conversionPct}
              onChange={(e) => setConversionPct(Number(e.target.value))}
              className="w-full accent-teal-400"
            />
          </label>
          <label className="space-y-1">
            <div className="flex justify-between text-slate-300">
              <span>Cross-Sell / Trade-Up AOV Lift</span>
              <strong className="text-white">+{aovLiftPct}% (₹{projectedAov.toLocaleString()})</strong>
            </div>
            <input
              type="range"
              min={0}
              max={25}
              step={1}
              value={aovLiftPct}
              onChange={(e) => setAovLiftPct(Number(e.target.value))}
              className="w-full accent-teal-400"
            />
          </label>
        </div>

        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          {[
            { label: "Peak Concurrency (17–19 IST)", value: `${peakConcurrent.toLocaleString()} ch`, sub: "Provision 1.5× burst" },
            { label: "Daily Captured Orders", value: ordersPerDay.toLocaleString(), sub: `${connectedCalls.toLocaleString()} connected calls` },
            { label: "Projected Daily GMV", value: `₹${dailyGmvCr} Cr`, sub: `AOV ₹${projectedAov.toLocaleString()}` },
            { label: "AI Cost per Order", value: `₹${costPerOrderAi}`, sub: "vs ₹100–₹180 human" },
            { label: "Daily OpEx Savings", value: `₹${dailySavingsCr} Cr`, sub: "~90% lower calling cost" },
          ].map((m) => (
            <div key={m.label} className="p-3 rounded-lg bg-slate-950/70 border border-slate-800">
              <p className="text-[11px] text-slate-400">{m.label}</p>
              <p className="text-lg font-bold text-white mt-0.5">{m.value}</p>
              <p className="text-[10px] text-marico-teal mt-0.5">{m.sub}</p>
            </div>
          ))}
        </div>
      </div>

      {/* Section 2: Window-Aware Outbound Priority Queue (Deliverable C) */}
      <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="inline-flex items-center gap-2 text-base font-semibold text-white">
              <TrendingUp className="w-4 h-4 text-amber-400" /> Outbound Priority Call Queue (Deliverable C)
            </h2>
            <p className="text-xs text-slate-400">
              Ranked by 0.50 × Replenishment Urgency + 0.30 × Outlet Value + 0.20 × Assortment Gap, gated by DNC & Calling Window.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-xs">
            <div className="inline-flex items-center gap-1.5">
              <Clock className="w-3.5 h-3.5 text-slate-400" />
              <select
                value={timeIst}
                onChange={(e) => setTimeIst(e.target.value)}
                className="px-2.5 py-1.5 bg-slate-950 border border-slate-700 rounded-lg text-white"
              >
                {TIME_SLOTS.map((s) => (
                  <option key={s.value} value={s.value}>
                    {s.label}
                  </option>
                ))}
              </select>
            </div>

            <label className="inline-flex items-center gap-1.5 text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={onlyInWindow}
                onChange={(e) => setOnlyInWindow(e.target.checked)}
              />
              Only In-Window
            </label>

            <label className="inline-flex items-center gap-1.5 text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={includeDnc}
                onChange={(e) => setIncludeDnc(e.target.checked)}
              />
              Show DNC Blocked
            </label>
          </div>
        </div>

        <div className="overflow-x-auto rounded-lg border border-slate-800">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-950 text-slate-400">
              <tr>
                <th className="p-2.5">Retailer</th>
                <th className="p-2.5">Language & Window</th>
                <th className="p-2.5">Priority</th>
                <th className="p-2.5">Top Overdue SKU</th>
                <th className="p-2.5">Cross-Sell Opportunity</th>
                <th className="p-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800 bg-slate-900/50">
              {loading ? (
                <tr>
                  <td colSpan={6} className="p-4 text-center text-slate-500">
                    Computing priority scores...
                  </td>
                </tr>
              ) : (
                queue.slice(0, 25).map((b) => {
                  const top = b.top_replenishments[0];
                  return (
                    <tr key={b.retailer_id} className="hover:bg-slate-800/40">
                      <td className="p-2.5">
                        <div className="font-semibold text-white">
                          {b.retailer_id} · {b.retailer_name}
                        </div>
                        <div className="text-[11px] text-slate-400">
                          {b.city} · {b.retailer_segment} · {b.distributor_id}
                        </div>
                      </td>
                      <td className="p-2.5">
                        <div className="text-slate-200">{b.preferred_language}</div>
                        <div className="text-[11px] text-slate-400">
                          {b.eligibility.preferred_calling_window}
                        </div>
                      </td>
                      <td className="p-2.5">
                        {b.do_not_call_flag ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-500/20 text-rose-300 font-semibold text-[11px]">
                            <ShieldBan className="w-3 h-3" /> BLOCKED (DNC)
                          </span>
                        ) : (
                          <div>
                            <span className="font-bold text-marico-teal text-sm">
                              {b.eligibility.priority_score}
                            </span>
                            <span className="text-[10px] text-slate-500"> / 100</span>
                            <div className="text-[10px] text-slate-400">
                              U:{b.eligibility.urgency_score} · V:{b.eligibility.value_score}
                            </div>
                          </div>
                        )}
                      </td>
                      <td className="p-2.5">
                        {top ? (
                          <div>
                            <div className="text-slate-200">
                              {top.product_name} {top.pack_size}
                            </div>
                            <div className="text-[10px] text-slate-400">
                              Rec {top.recommended_qty} units · {top.days_since_last_order}d ago (Stk {top.available_stock_units})
                            </div>
                          </div>
                        ) : (
                          <span className="text-slate-500">—</span>
                        )}
                      </td>
                      <td className="p-2.5">
                        {b.cross_sell_recommendation ? (
                          <div>
                            <div className="text-purple-300">
                              {b.cross_sell_recommendation.product_name}{" "}
                              {b.cross_sell_recommendation.pack_size}
                            </div>
                            <div className="text-[10px] text-slate-500">
                              {b.cross_sell_recommendation.strategy}
                            </div>
                          </div>
                        ) : (
                          <span className="text-slate-500">None</span>
                        )}
                      </td>
                      <td className="p-2.5 text-right">
                        <button
                          onClick={() => onDialRetailer(b.retailer_id)}
                          className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-semibold ${
                            b.do_not_call_flag
                              ? "bg-rose-950/70 text-rose-300 border border-rose-500/30 hover:bg-rose-900"
                              : "bg-marico-teal text-slate-950 hover:bg-teal-500"
                          }`}
                        >
                          <PhoneCall className="w-3 h-3" />
                          {b.do_not_call_flag ? "Test Gate" : "Dial"}
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
