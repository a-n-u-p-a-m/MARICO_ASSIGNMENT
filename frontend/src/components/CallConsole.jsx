import { useEffect, useRef, useState } from "react";
import {
  PhoneCall,
  PhoneOff,
  Mic,
  MicOff,
  Volume2,
  VolumeX,
  Send,
  Radio,
  AlertTriangle,
  Sparkles,
  Hand,
} from "lucide-react";

const MODES = [
  { id: "gemini_live", label: "Gemini Live (S2S)", desc: "Native Audio WebSocket" },
  { id: "cascaded", label: "Cascaded Indic", desc: "Sarvam STT/TTS + Gemini" },
  { id: "simulator", label: "Zero-Key Simulator", desc: "Deterministic + Browser Voice" },
];

export default function CallConsole({
  selectedRetailer,
  activeScenario,
  availableModes,
  session,
}) {
  const [inputText, setInputText] = useState("");
  const [simulateUnclear, setSimulateUnclear] = useState(false);
  const transcriptEndRef = useRef(null);

  const isDnc = selectedRetailer?.do_not_call_flag;
  const isConnecting = session.status === "connecting";
  const isActive = session.status === "active";
  const isTerminalOutcome = ["BLOCKED_DNC", "WRONG_RETAILER", "DO_NOT_CALL"].includes(
    session.callState?.outcome
  );
  const canConverse = isActive && !isTerminalOutcome;

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [session.transcript.length]);

  const handleSend = (e) => {
    e.preventDefault();
    if (!inputText.trim() || !canConverse) return;
    session.sendText(inputText.trim(), {
      asrConfidence: simulateUnclear ? 0.38 : 0.96,
    });
    setInputText("");
  };

  return (
    <section className="flex flex-col h-full bg-slate-900/80 border border-slate-800 rounded-xl overflow-hidden">
      {/* Top Bar: Dual-Mode Selector + Call Controls */}
      <div className="p-3 border-b border-slate-800 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold text-white">
                {selectedRetailer
                  ? `${selectedRetailer.retailer_name} (${selectedRetailer.retailer_id})`
                  : "Select a Retailer"}
              </h2>
              {activeScenario && (
                <span className="px-2 py-0.5 text-[10px] font-semibold rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/30">
                  {activeScenario.scenario_id}: {activeScenario.scenario_name}
                </span>
              )}
            </div>
            {selectedRetailer && (
              <p className="text-xs text-slate-400">
                {selectedRetailer.city}, {selectedRetailer.state} · {selectedRetailer.preferred_language} ·
                Distributor {selectedRetailer.distributor_id} · Contact {selectedRetailer.synthetic_contact_id}
              </p>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => session.setBrowserTtsEnabled((v) => !v)}
              title="Toggle Browser Voice Playback (Simulator Mode)"
              className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300"
            >
              {session.browserTtsEnabled ? (
                <Volume2 className="w-4 h-4 text-marico-teal" />
              ) : (
                <VolumeX className="w-4 h-4 text-slate-500" />
              )}
            </button>

            {!isActive ? (
              <button
                disabled={!selectedRetailer || isConnecting}
                onClick={() =>
                  session.startCall({
                    retailerId: selectedRetailer.retailer_id,
                    requestedMode: session.voiceMode,
                    scenarioId: activeScenario?.scenario_id || null,
                  })
                }
                className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold rounded-lg bg-marico-teal hover:bg-teal-500 text-slate-950 disabled:opacity-40"
              >
                <PhoneCall className="w-4 h-4" />
                {isConnecting
                  ? "Connecting..."
                  : isDnc
                  ? "Test DNC Gate"
                  : "Start Outbound Call"}
              </button>
            ) : (
              <>
                <button
                  disabled={!canConverse}
                  onClick={session.toggleMic}
                  className={`inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-lg disabled:opacity-40 ${
                    session.micActive
                      ? "bg-amber-500 text-slate-950 animate-pulse"
                      : "bg-marico-blue hover:bg-blue-600 text-white"
                  }`}
                >
                  {session.micActive ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
                  {session.micActive
                    ? session.activeMode === "cascaded"
                      ? "Stop & Send Audio"
                      : "Stop Mic"
                    : "Speak"}
                </button>
                <button
                  onClick={session.bargeIn}
                  title="Interrupt Agent Audio (Barge-In)"
                  className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-amber-300"
                >
                  <Hand className="w-4 h-4" />
                </button>
                <button
                  onClick={session.endCall}
                  className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-lg bg-rose-600 hover:bg-rose-500 text-white"
                >
                  <PhoneOff className="w-4 h-4" /> End
                </button>
              </>
            )}
          </div>
        </div>

        {/* Dual-Mode Switcher */}
        <div className="grid grid-cols-3 gap-2">
          {MODES.map((m) => {
            const configured = availableModes?.[m.id] ?? (m.id === "simulator");
            const selected = session.voiceMode === m.id;
            return (
              <button
                key={m.id}
                disabled={isActive}
                onClick={() => session.setVoiceMode(m.id)}
                className={`px-2.5 py-1.5 rounded-lg border text-left transition-all disabled:opacity-60 ${
                  selected
                    ? "bg-marico-blue/20 border-marico-teal text-white"
                    : "bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold">{m.label}</span>
                  <span
                    className={`w-2 h-2 rounded-full ${
                      configured ? "bg-emerald-400" : "bg-amber-500/70"
                    }`}
                    title={configured ? "Ready" : "Key not set in .env (falls back to Simulator)"}
                  />
                </div>
                <p className="text-[10px] text-slate-500 truncate">{m.desc}</p>
              </button>
            );
          })}
        </div>

        {session.fallbackNotice && (
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-200">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
            <span>{session.fallbackNotice}</span>
          </div>
        )}
        {session.error && (
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-[11px] text-rose-200">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
            <span>{session.error}</span>
          </div>
        )}
      </div>

      {/* Live Bilingual Transcript */}
      <div className="flex-1 overflow-y-auto p-4 space-y-3">
        {session.transcript.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center text-slate-500 space-y-2">
            <Radio className="w-8 h-8 text-slate-700" />
            <p className="text-sm text-slate-400">
              Click <span className="text-marico-teal font-medium">Start Outbound Call</span> to initiate a
              live multilingual retailer conversation.
            </p>
            <p className="text-xs max-w-md">
              Supports real-time voice via Gemini Live / Sarvam Indic pipeline, or zero-key Browser Web
              Speech & text simulation.
            </p>
          </div>
        ) : (
          session.transcript.map((turn, idx) => {
            const isAgent = turn.speaker === "agent";
            return (
              <div key={idx} className={`flex ${isAgent ? "justify-start" : "justify-end"}`}>
                <div
                  className={`max-w-[82%] rounded-xl px-3.5 py-2.5 text-xs leading-relaxed ${
                    isAgent
                      ? "bg-slate-800 text-slate-100 border border-slate-700"
                      : "bg-marico-blue text-white"
                  }`}
                >
                  <div className="flex items-center gap-2 mb-1 text-[10px] opacity-75">
                    <span className="font-semibold uppercase">
                      {isAgent ? "Marico AI Agent" : "Retailer"}
                    </span>
                    {turn.language && (
                      <span className="px-1.5 py-0.2 rounded bg-black/20">{turn.language}</span>
                    )}
                    {turn.asr_confidence != null && (
                      <span className="px-1.5 py-0.2 rounded bg-black/20">
                        ASR {(turn.asr_confidence * 100).toFixed(0)}%
                      </span>
                    )}
                  </div>
                  <p>{turn.text}</p>
                </div>
              </div>
            );
          })
        )}
        <div ref={transcriptEndRef} />
      </div>

      {/* Quick Scenario Utterance Chips + Text Fallback Input */}
      <div className="p-3 border-t border-slate-800 bg-slate-950/60 space-y-2">
        {canConverse && activeScenario?.sample_utterances?.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 text-[10px] text-amber-300 font-medium">
              <Sparkles className="w-3 h-3" /> Quick Test:
            </span>
            {activeScenario.sample_utterances.map((utt, i) => (
              <button
                key={i}
                onClick={() =>
                  session.sendText(utt, {
                    asrConfidence: activeScenario.asr_confidence ?? 0.96,
                  })
                }
                className="px-2 py-1 text-[11px] rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 truncate max-w-[260px]"
                title={utt}
              >
                “{utt}”
              </button>
            ))}
          </div>
        )}

        <form onSubmit={handleSend} className="flex items-center gap-2">
          <input
            type="text"
            disabled={!canConverse}
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            placeholder={
              canConverse
                ? "Type retailer reply (Hindi, English, or regional) or use Speak mic..."
                : isTerminalOutcome
                ? `Call halted (${session.callState?.outcome}). Click End to finish.`
                : "Start a call to converse..."
            }
            className="flex-1 px-3 py-2 text-xs bg-slate-900 border border-slate-800 rounded-lg text-slate-100 placeholder-slate-500 focus:outline-none focus:border-marico-teal disabled:opacity-50"
          />
          <label className="inline-flex items-center gap-1 text-[10px] text-slate-400 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={simulateUnclear}
              onChange={(e) => setSimulateUnclear(e.target.checked)}
              className="rounded border-slate-700 bg-slate-900"
            />
            Low ASR
          </label>
          <button
            type="submit"
            disabled={!canConverse || !inputText.trim()}
            className="inline-flex items-center gap-1 px-3 py-2 text-xs font-semibold rounded-lg bg-marico-teal text-slate-950 hover:bg-teal-500 disabled:opacity-40"
          >
            <Send className="w-3.5 h-3.5" /> Send
          </button>
        </form>
      </div>
    </section>
  );
}
