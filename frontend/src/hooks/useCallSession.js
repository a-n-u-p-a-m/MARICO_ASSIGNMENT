import { useCallback, useEffect, useRef, useState } from "react";
import {
  AudioPlayerQueue,
  PcmMicStreamer,
  createBrowserSpeechRecognizer,
  speakBrowserTTS,
} from "../lib/audio";

function makeSessionId() {
  return `CALL-${Math.random().toString(36).slice(2, 10).toUpperCase()}`;
}

export function useCallSession({ onCallFinished } = {}) {
  const [status, setStatus] = useState("idle"); // idle | connecting | active | ended
  const [sessionId, setSessionId] = useState(null);
  const [voiceMode, setVoiceMode] = useState("simulator"); // simulator | gemini_live | cascaded
  const [activeMode, setActiveMode] = useState("simulator");
  const [fallbackNotice, setFallbackNotice] = useState(null);
  const [brief, setBrief] = useState(null);
  const [transcript, setTranscript] = useState([]);
  const [toolEvents, setToolEvents] = useState([]);
  const [guardrails, setGuardrails] = useState([]);
  const [callState, setCallState] = useState(null);
  const [micActive, setMicActive] = useState(false);
  const [browserTtsEnabled, setBrowserTtsEnabled] = useState(true);
  const [error, setError] = useState(null);

  const wsRef = useRef(null);
  const playerRef = useRef(null);
  const micRef = useRef(null);
  const speechRecRef = useRef(null);
  const activeModeRef = useRef("simulator");
  const browserTtsRef = useRef(true);

  useEffect(() => {
    browserTtsRef.current = browserTtsEnabled;
  }, [browserTtsEnabled]);

  if (!playerRef.current && typeof window !== "undefined") {
    playerRef.current = new AudioPlayerQueue();
  }

  const stopMic = useCallback(() => {
    if (micRef.current) {
      micRef.current.stop();
      micRef.current = null;
    }
    if (speechRecRef.current) {
      try {
        speechRecRef.current.stop();
      } catch {
        // noop
      }
      speechRecRef.current = null;
    }
    setMicActive(false);
  }, []);

  const startCall = useCallback(
    ({ retailerId, requestedMode, scenarioId = null, allowDncOverride = false }) => {
      stopMic();
      playerRef.current?.stopAll();
      if (wsRef.current) {
        const oldWs = wsRef.current;
        oldWs.onopen = null;
        oldWs.onmessage = null;
        oldWs.onerror = null;
        oldWs.onclose = null;
        oldWs.close();
      }

      const sid = makeSessionId();
      const modeToUse = requestedMode || voiceMode;
      setSessionId(sid);
      setStatus("connecting");
      setError(null);
      setFallbackNotice(null);
      setTranscript([]);
      setToolEvents([]);
      setGuardrails([]);
      setCallState(null);

      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const wsUrl = `${protocol}//${window.location.host}/ws/call/${sid}`;
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onopen = () => {
        ws.send(
          JSON.stringify({
            type: "start_session",
            retailer_id: retailerId,
            voice_mode: modeToUse,
            scenario_id: scenarioId,
            allow_dnc_override: allowDncOverride,
          })
        );
      };

      ws.onmessage = (evt) => {
        if (wsRef.current !== ws) return;
        const msg = JSON.parse(evt.data);

        if (msg.type === "session_started") {
          setStatus("active");
          activeModeRef.current = msg.voice_mode;
          setActiveMode(msg.voice_mode);
          setFallbackNotice(msg.fallback_notice || null);
          setBrief(msg.brief || null);
        } else if (msg.type === "transcript") {
          setTranscript((prev) => [...prev, msg]);
          if (
            msg.speaker === "agent" &&
            browserTtsRef.current &&
            activeModeRef.current === "simulator"
          ) {
            speakBrowserTTS(msg.text, msg.language || "Hindi");
          }
        } else if (msg.type === "audio_out") {
          playerRef.current?.enqueue(msg.audio_base64, msg.mime_type);
        } else if (msg.type === "tts_fallback") {
          if (browserTtsRef.current) {
            speakBrowserTTS(msg.text, msg.language || "Hindi");
          }
        } else if (msg.type === "playback_stop") {
          playerRef.current?.stopAll();
        } else if (msg.type === "tool_call") {
          setToolEvents((prev) => [...prev, msg]);
        } else if (msg.type === "guardrail_alert") {
          setGuardrails((prev) => [...prev, msg]);
        } else if (msg.type === "state_update") {
          setCallState(msg);
          if (
            ["ORDER_CONFIRMED", "CALLBACK_SCHEDULED", "ESCALATED_TO_HUMAN", "DO_NOT_CALL", "MARKET_INSIGHT_CAPTURED"].includes(
              msg.outcome
            )
          ) {
            onCallFinished?.(msg);
          }
        } else if (msg.type === "session_ended") {
          setStatus("ended");
          stopMic();
          onCallFinished?.(msg);
        } else if (msg.type === "error") {
          setError(msg.message);
        }
      };

      ws.onerror = () => {
        if (wsRef.current !== ws) return;
        setError("WebSocket connection failed. Ensure FastAPI backend is running on port 8000.");
        setStatus("idle");
      };

      ws.onclose = () => {
        if (wsRef.current !== ws) return;
        stopMic();
        setStatus((prev) => (prev === "active" || prev === "connecting" ? "ended" : prev));
      };
    },
    [voiceMode, browserTtsEnabled, activeMode, stopMic, onCallFinished]
  );

  const sendText = useCallback((text, { asrConfidence = null, language = null } = {}) => {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
    playerRef.current?.stopAll();
    wsRef.current.send(
      JSON.stringify({
        type: "user_text",
        text,
        asr_confidence: asrConfidence,
        language,
      })
    );
  }, []);

  const toggleMic = useCallback(async () => {
    if (micActive) {
      if (
        (activeModeRef.current === "cascaded" || activeModeRef.current === "gemini_live") &&
        wsRef.current?.readyState === WebSocket.OPEN
      ) {
        wsRef.current.send(JSON.stringify({ type: "audio_commit" }));
      }
      stopMic();
      return;
    }

    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      setError("Call WebSocket is closed. Click Start Outbound Call to begin a new session.");
      return;
    }
    setError(null);
    playerRef.current?.stopAll();
    wsRef.current.send(JSON.stringify({ type: "barge_in" }));

    if (activeModeRef.current === "simulator") {
      const rec = createBrowserSpeechRecognizer({
        language: callState?.active_language || brief?.preferred_language || "Hindi",
        onResult: (text, confidence) => {
          sendText(text, { asrConfidence: confidence });
        },
        onError: (err) => setError(`Browser speech mic error: ${err}`),
        onEnd: () => setMicActive(false),
      });
      if (!rec) {
        setError("Browser SpeechRecognition unavailable here; use text input or Gemini Live / Cascaded mode.");
        return;
      }
      speechRecRef.current = rec;
      rec.start();
      setMicActive(true);
      return;
    }

    try {
      const isCascaded = activeModeRef.current === "cascaded";
      const streamer = new PcmMicStreamer(
        (pcmB64) => {
          if (wsRef.current?.readyState === WebSocket.OPEN) {
            wsRef.current.send(
              JSON.stringify({
                type: "audio_chunk",
                audio_base64: pcmB64,
                mime_type: "audio/pcm;rate=16000",
              })
            );
          }
        },
        {
          autoCommitOnSilence: isCascaded,
          maxDurationMs: 25000,
          onAutoCommit: () => {
            if (wsRef.current?.readyState === WebSocket.OPEN) {
              wsRef.current.send(JSON.stringify({ type: "audio_commit" }));
            }
            stopMic();
          },
        }
      );
      await streamer.start();
      micRef.current = streamer;
      setMicActive(true);
    } catch (err) {
      setError(`Microphone access error: ${err.message}`);
    }
  }, [micActive, activeMode, callState, brief, sendText, stopMic]);

  const bargeIn = useCallback(() => {
    playerRef.current?.stopAll();
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "barge_in" }));
    }
  }, []);

  const endCall = useCallback(() => {
    stopMic();
    playerRef.current?.stopAll();
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "end_call" }));
    }
    setStatus("ended");
  }, [stopMic]);

  useEffect(() => {
    return () => {
      stopMic();
      playerRef.current?.stopAll();
      wsRef.current?.close();
    };
  }, [stopMic]);

  return {
    status,
    sessionId,
    voiceMode,
    setVoiceMode,
    activeMode,
    fallbackNotice,
    brief,
    transcript,
    toolEvents,
    guardrails,
    callState,
    micActive,
    browserTtsEnabled,
    setBrowserTtsEnabled,
    error,
    startCall,
    sendText,
    toggleMic,
    bargeIn,
    endCall,
  };
}
