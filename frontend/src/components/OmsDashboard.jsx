import { useEffect, useState } from "react";
import { RefreshCw, RotateCcw, Package, PhoneForwarded, AlertOctagon, Lightbulb } from "lucide-react";
import { api } from "../lib/api";

export default function OmsDashboard({ refreshSignal, onDbReset }) {
  const [summary, setSummary] = useState(null);
  const [orders, setOrders] = useState([]);
  const [callbacks, setCallbacks] = useState([]);
  const [escalations, setEscalations] = useState([]);
  const [insights, setInsights] = useState([]);
  const [distributorId, setDistributorId] = useState("D001");
  const [inventory, setInventory] = useState([]);
  const [subTab, setSubTab] = useState("orders");
  const [loading, setLoading] = useState(false);

  const loadAll = async () => {
    setLoading(true);
    try {
      const [s, o, c, e, i, inv] = await Promise.all([
        api.getOmsSummary(),
        api.listOrders(),
        api.listCallbacks(),
        api.listEscalations(),
        api.listInsights(),
        api.getDistributorInventory(distributorId),
      ]);
      setSummary(s);
      setOrders(o);
      setCallbacks(c);
      setEscalations(e);
      setInsights(i);
      setInventory(inv);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [refreshSignal, distributorId]);

  const handleReset = async () => {
    if (!window.confirm("Reset demo database back to the clean Excel snapshot?")) return;
    await api.resetDemoDb();
    await loadAll();
    onDbReset?.();
  };

  const kpis = [
    { label: "Confirmed Orders", value: summary?.total_orders ?? 0 },
    { label: "Captured Revenue", value: `₹${(summary?.total_order_value_inr ?? 0).toLocaleString()}` },
    { label: "Cross-Sell Revenue", value: `₹${(summary?.cross_sell_value_inr ?? 0).toLocaleString()}` },
    { label: "Avg Order Value", value: `₹${(summary?.average_order_value_inr ?? 0).toLocaleString()}` },
    { label: "Callbacks Scheduled", value: summary?.callbacks_scheduled ?? 0 },
    { label: "Open Escalations", value: summary?.escalations_open ?? 0 },
    { label: "Market Insights", value: summary?.market_insights_logged ?? 0 },
    { label: "DNC Blocked Outlets", value: summary?.dnc_retailers_count ?? 3 },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold text-white">Distributor OMS & Call Outcomes</h2>
          <p className="text-xs text-slate-400">
            Structured OMS payloads, atomic distributor inventory ledger, callbacks, human escalations,
            and field market insights.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={loadAll}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
          <button
            onClick={handleReset}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-lg bg-rose-950/70 hover:bg-rose-900 border border-rose-500/30 text-rose-200"
          >
            <RotateCcw className="w-3.5 h-3.5" /> Reset Demo DB
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {kpis.map((k) => (
          <div key={k.label} className="p-3 rounded-xl bg-slate-900/80 border border-slate-800">
            <p className="text-[11px] text-slate-400">{k.label}</p>
            <p className="text-lg font-bold text-white mt-0.5">{k.value}</p>
          </div>
        ))}
      </div>

      {/* Sub-navigation */}
      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-2">
        {[
          { id: "orders", label: `Orders (${orders.length})`, icon: Package },
          { id: "callbacks", label: `Callbacks (${callbacks.length})`, icon: PhoneForwarded },
          { id: "escalations", label: `Escalations (${escalations.length})`, icon: AlertOctagon },
          { id: "insights", label: `Market Insights (${insights.length})`, icon: Lightbulb },
          { id: "inventory", label: `Distributor Inventory (${distributorId})`, icon: Package },
        ].map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setSubTab(id)}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg ${
              subTab === id
                ? "bg-marico-blue text-white"
                : "bg-slate-900 text-slate-400 hover:text-white"
            }`}
          >
            <Icon className="w-3.5 h-3.5" /> {label}
          </button>
        ))}
      </div>

      {subTab === "orders" && (
        <div className="space-y-3">
          {orders.length === 0 ? (
            <p className="text-xs text-slate-500">No confirmed orders yet. Complete a call to populate OMS records.</p>
          ) : (
            orders.map((o) => (
              <div key={o.order_id} className="p-4 rounded-xl bg-slate-900/80 border border-slate-800 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs">
                    <span className="font-mono font-bold text-marico-teal">{o.order_id}</span>
                    <span className="ml-2 text-slate-300">
                      Retailer {o.retailer_id} → Distributor {o.distributor_id}
                    </span>
                  </div>
                  <span className="text-sm font-bold text-white">
                    ₹{o.total_order_value_inr} ({o.total_units} units) · {o.oms_sync_status}
                  </span>
                </div>
                <pre className="text-[10px] bg-slate-950 p-2.5 rounded-lg text-slate-300 overflow-x-auto">
                  {JSON.stringify(o.oms_payload, null, 2)}
                </pre>
              </div>
            ))
          )}
        </div>
      )}

      {subTab === "callbacks" && (
        <div className="space-y-2">
          {callbacks.length === 0 ? (
            <p className="text-xs text-slate-500">No callbacks scheduled yet.</p>
          ) : (
            callbacks.map((c) => (
              <div key={c.callback_id} className="p-3 rounded-lg bg-slate-900 border border-slate-800 text-xs flex justify-between">
                <div>
                  <span className="font-mono text-marico-teal">{c.callback_id}</span> · Retailer{" "}
                  <strong>{c.retailer_id}</strong> — <span>{c.requested_time}</span>
                  <p className="text-slate-400 mt-0.5">{c.reason}</p>
                </div>
                <span className="text-amber-300 font-semibold">{c.status}</span>
              </div>
            ))
          )}
        </div>
      )}

      {subTab === "escalations" && (
        <div className="space-y-2">
          {escalations.length === 0 ? (
            <p className="text-xs text-slate-500">No human escalations logged yet.</p>
          ) : (
            escalations.map((e) => (
              <div key={e.ticket_id} className="p-3 rounded-lg bg-slate-900 border border-slate-800 text-xs flex justify-between">
                <div>
                  <span className="font-mono text-rose-300">{e.ticket_id}</span> ·{" "}
                  <strong>{e.category}</strong> ({e.retailer_id} / {e.distributor_id})
                  <p className="text-slate-300 mt-0.5">{e.summary}</p>
                </div>
                <span className="px-2 py-0.5 h-fit rounded bg-rose-500/20 text-rose-300 font-semibold">
                  {e.priority}
                </span>
              </div>
            ))
          )}
        </div>
      )}

      {subTab === "insights" && (
        <div className="space-y-2">
          {insights.length === 0 ? (
            <p className="text-xs text-slate-500">No competitor / market insights captured yet.</p>
          ) : (
            insights.map((i) => (
              <div key={i.insight_id} className="p-3 rounded-lg bg-slate-900 border border-slate-800 text-xs">
                <span className="font-mono text-purple-300">{i.insight_id}</span> ·{" "}
                <strong>{i.topic}</strong> {i.competitor_name ? `(${i.competitor_name})` : ""} ·{" "}
                {i.retailer_id}
                <p className="text-slate-300 mt-0.5">{i.details}</p>
              </div>
            ))
          )}
        </div>
      )}

      {subTab === "inventory" && (
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <label className="text-xs text-slate-400">Distributor:</label>
            <select
              value={distributorId}
              onChange={(e) => setDistributorId(e.target.value)}
              className="px-2.5 py-1 text-xs bg-slate-900 border border-slate-700 rounded-lg text-white"
            >
              {Array.from({ length: 10 }, (_, idx) => `D0${String(idx + 1).padStart(2, "0")}`).map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </div>
          <div className="overflow-x-auto rounded-xl border border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-900 text-slate-400">
                <tr>
                  <th className="p-2.5">SKU</th>
                  <th className="p-2.5">Product</th>
                  <th className="p-2.5">Pack</th>
                  <th className="p-2.5">Billing (₹)</th>
                  <th className="p-2.5">Stock Units</th>
                  <th className="p-2.5">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800 bg-slate-950/60">
                {inventory.map((row) => (
                  <tr key={row.sku_id}>
                    <td className="p-2.5 font-mono text-slate-300">{row.sku_id}</td>
                    <td className="p-2.5 text-white">{row.product_name}</td>
                    <td className="p-2.5 text-slate-400">{row.pack_size}</td>
                    <td className="p-2.5 text-slate-200">₹{row.distributor_billing_price_inr}</td>
                    <td className="p-2.5 font-semibold text-white">{row.available_stock_units}</td>
                    <td className="p-2.5">
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] font-semibold ${
                          row.stock_status === "Out of stock"
                            ? "bg-rose-500/20 text-rose-300"
                            : row.stock_status === "Low stock"
                            ? "bg-amber-500/20 text-amber-300"
                            : "bg-emerald-500/20 text-emerald-300"
                        }`}
                      >
                        {row.stock_status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
