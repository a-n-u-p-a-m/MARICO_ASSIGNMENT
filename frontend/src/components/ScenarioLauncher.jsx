import { useState } from "react";
import { Play, Zap, CheckCircle } from "lucide-react";

export default function ScenarioLauncher({ scenarios, onLaunchScenario }) {
  const [onlySurprise, setOnlySurprise] = useState(false);

  const visible = onlySurprise
    ? scenarios.filter((s) => s.is_live_surprise)
    : scenarios;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Evaluation Scenario Suite (CS01–CS19)
          </h2>
          <p className="text-xs text-slate-400">
            Launch any of the 19 synthetic test scenarios or filter to the 6 Live Surprise Scenarios with
            pre-matched retailers and quick-test utterances.
          </p>
        </div>
        <button
          onClick={() => setOnlySurprise((v) => !v)}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border ${
            onlySurprise
              ? "bg-amber-500/20 border-amber-500/40 text-amber-200"
              : "bg-slate-900 border-slate-800 text-slate-300 hover:border-slate-700"
          }`}
        >
          <Zap className="w-3.5 h-3.5" />
          {onlySurprise ? "Showing 6 Live Surprise Scenarios" : "Filter: 6 Live Surprise Scenarios"}
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
        {visible.map((sc) => (
          <div
            key={sc.scenario_id}
            className="p-4 rounded-xl bg-slate-900/80 border border-slate-800 flex flex-col justify-between gap-3 hover:border-slate-700"
          >
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-mono font-semibold text-marico-teal">
                  {sc.scenario_id} · {sc.scenario_name}
                </span>
                {sc.is_live_surprise && (
                  <span className="px-2 py-0.5 text-[10px] font-semibold rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/30">
                    LIVE SURPRISE
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-200">{sc.retailer_statement_or_setup}</p>
              <p className="text-[11px] text-slate-400">
                <strong className="text-slate-300">Expected:</strong> {sc.expected_agent_behaviour}
              </p>
              <p className="inline-flex items-center gap-1 text-[11px] text-emerald-300">
                <CheckCircle className="w-3 h-3 shrink-0" /> {sc.pass_criteria}
              </p>
            </div>

            <div className="pt-2 border-t border-slate-800 flex items-center justify-between">
              <span className="text-[11px] text-slate-400">
                Matched Retailer:{" "}
                <strong className="text-slate-200">{sc.recommended_retailer_id}</strong>
              </span>
              <button
                onClick={() => onLaunchScenario(sc)}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-semibold rounded-lg bg-marico-blue hover:bg-blue-600 text-white"
              >
                <Play className="w-3 h-3" /> Launch Call
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
