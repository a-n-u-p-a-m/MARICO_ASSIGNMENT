import { useEffect, useState } from "react";
import { Phone, LayoutDashboard, FlaskConical, Activity, TrendingUp } from "lucide-react";
import { api } from "./lib/api";
import { useCallSession } from "./hooks/useCallSession";
import RetailerSidebar from "./components/RetailerSidebar";
import CallConsole from "./components/CallConsole";
import LiveInspector from "./components/LiveInspector";
import ScenarioLauncher from "./components/ScenarioLauncher";
import OmsDashboard from "./components/OmsDashboard";
import PriorityQueue from "./components/PriorityQueue";

export default function App() {
  const [tab, setTab] = useState("console"); // console | scenarios | oms
  const [health, setHealth] = useState(null);
  const [retailers, setRetailers] = useState([]);
  const [scenarios, setScenarios] = useState([]);
  const [selectedRetailerId, setSelectedRetailerId] = useState("R002");
  const [previewBrief, setPreviewBrief] = useState(null);
  const [activeScenario, setActiveScenario] = useState(null);
  const [search, setSearch] = useState("");
  const [languageFilter, setLanguageFilter] = useState("All");
  const [omsRefreshSignal, setOmsRefreshSignal] = useState(0);

  const session = useCallSession({
    onCallFinished: () => setOmsRefreshSignal((n) => n + 1),
  });

  useEffect(() => {
    api
      .getHealth()
      .then((h) => {
        setHealth(h);
        if (h?.default_voice_mode && h?.available_voice_modes?.[h.default_voice_mode]) {
          session.setVoiceMode(h.default_voice_mode);
        }
      })
      .catch(() => {});
    api.listScenarios().then(setScenarios).catch(() => {});
  }, []);

  useEffect(() => {
    api
      .listRetailers({
        search,
        language: languageFilter === "All" ? undefined : languageFilter,
      })
      .then(setRetailers)
      .catch(() => {});
  }, [search, languageFilter, omsRefreshSignal]);

  useEffect(() => {
    if (!selectedRetailerId) return;
    api.getRetailerBrief(selectedRetailerId).then(setPreviewBrief).catch(() => {});
  }, [selectedRetailerId, omsRefreshSignal]);

  const selectedRetailer =
    retailers.find((r) => r.retailer_id === selectedRetailerId) ||
    (previewBrief
      ? {
          retailer_id: previewBrief.retailer_id,
          retailer_name: previewBrief.retailer_name,
          city: previewBrief.city,
          state: previewBrief.state,
          preferred_language: previewBrief.preferred_language,
          distributor_id: previewBrief.distributor_id,
          synthetic_contact_id: previewBrief.synthetic_contact_id,
          do_not_call_flag: previewBrief.do_not_call_flag,
        }
      : null);

  const handleLaunchScenario = (sc) => {
    setActiveScenario(sc);
    setSelectedRetailerId(sc.recommended_retailer_id);
    setTab("console");
    session.startCall({
      retailerId: sc.recommended_retailer_id,
      requestedMode: session.voiceMode,
      scenarioId: sc.scenario_id,
    });
  };

  const handleDialFromQueue = (retailerId) => {
    setActiveScenario(null);
    setSelectedRetailerId(retailerId);
    setTab("console");
    session.startCall({
      retailerId,
      requestedMode: session.voiceMode,
    });
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Header */}
      <header className="px-5 py-3 border-b border-slate-800 bg-slate-900/90 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-marico-blue to-marico-teal flex items-center justify-center font-bold text-white text-sm">
            M
          </div>
          <div>
            <h1 className="text-sm font-bold text-white leading-tight">
              Marico AI General Trade Telecalling Console
            </h1>
            <p className="text-[11px] text-slate-400">
              Dual-Mode Multilingual Voice Agent · Deterministic Order State Machine & Distributor OMS
            </p>
          </div>
        </div>

        <nav className="flex items-center gap-1.5">
          {[
            { id: "console", label: "Live Call Console", icon: Phone },
            { id: "queue", label: "Priority Queue & ROI", icon: TrendingUp },
            { id: "scenarios", label: `Scenarios (${scenarios.length || 19})`, icon: FlaskConical },
            { id: "oms", label: "OMS & Outcomes", icon: LayoutDashboard },
          ].map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => setTab(id)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-colors ${
                tab === id
                  ? "bg-marico-blue text-white"
                  : "text-slate-400 hover:bg-slate-800 hover:text-white"
              }`}
            >
              <Icon className="w-3.5 h-3.5" /> {label}
            </button>
          ))}
        </nav>

        <div className="inline-flex items-center gap-1.5 text-[11px] text-slate-400">
          <Activity className="w-3.5 h-3.5 text-emerald-400" />
          <span>
            {health
              ? `${health.etl.retailers_loaded} Retailers · ${health.etl.products_loaded} SKUs`
              : "Connecting API..."}
          </span>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 p-4">
        {tab === "console" && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 h-[calc(100vh-92px)]">
            <div className="lg:col-span-3 h-full min-h-[360px]">
              <RetailerSidebar
                retailers={retailers}
                selectedId={selectedRetailerId}
                onSelect={(id) => {
                  setSelectedRetailerId(id);
                  setActiveScenario(null);
                }}
                search={search}
                onSearchChange={setSearch}
                languageFilter={languageFilter}
                onLanguageChange={setLanguageFilter}
              />
            </div>
            <div className="lg:col-span-5 h-full min-h-[420px]">
              <CallConsole
                selectedRetailer={selectedRetailer}
                activeScenario={activeScenario}
                availableModes={health?.available_voice_modes}
                session={session}
              />
            </div>
            <div className="lg:col-span-4 h-full min-h-[420px]">
              <LiveInspector
                brief={
                  session.status === "active" ||
                  session.brief?.retailer_id === selectedRetailerId
                    ? session.brief || previewBrief
                    : previewBrief
                }
                callState={session.callState}
                toolEvents={session.toolEvents}
                guardrails={session.guardrails}
              />
            </div>
          </div>
        )}

        {tab === "queue" && <PriorityQueue onDialRetailer={handleDialFromQueue} />}

        {tab === "scenarios" && (
          <ScenarioLauncher scenarios={scenarios} onLaunchScenario={handleLaunchScenario} />
        )}

        {tab === "oms" && (
          <OmsDashboard
            refreshSignal={omsRefreshSignal}
            onDbReset={() => setOmsRefreshSignal((n) => n + 1)}
          />
        )}
      </main>
    </div>
  );
}
