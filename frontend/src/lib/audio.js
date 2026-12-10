/**
 * Browser Web Audio helpers for Dual-Mode + Zero-Key Voice Operation:
 * 1. PcmMicStreamer: Captures 16kHz Int16 PCM base64 chunks for Gemini Live & Cascaded modes.
 * 2. AudioPlayerQueue: Plays 24kHz raw PCM (Gemini Live) or WAV (Sarvam Bulbul TTS) with instant barge-in stop.
 * 3. BrowserWebSpeech: Zero-key local STT (SpeechRecognition) + TTS (speechSynthesis) fallback for Simulator mode.
 */

const LANG_TO_BCP47 = {
  Hindi: "hi-IN",
  English: "en-IN",
  Gujarati: "gu-IN",
  Marathi: "mr-IN",
  Tamil: "ta-IN",
  Telugu: "te-IN",
  Kannada: "kn-IN",
  Malayalam: "ml-IN",
  Bengali: "bn-IN",
  Odia: "or-IN",
  Assamese: "as-IN",
};

function float32ToPcm16Base64(float32Array, inputSampleRate, targetSampleRate = 16000) {
  if (inputSampleRate === targetSampleRate) {
    const pcm16 = new Int16Array(float32Array.length);
    for (let i = 0; i < float32Array.length; i++) {
      const s = Math.max(-1, Math.min(1, float32Array[i]));
      pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return _int16ToBase64(pcm16);
  }

  // Anti-aliased boxcar-averaged downsampling (prevents consonant/number distortion at 48kHz -> 16kHz)
  const ratio = inputSampleRate / targetSampleRate;
  const newLength = Math.floor(float32Array.length / ratio);
  const pcm16 = new Int16Array(newLength);
  let offsetBuffer = 0;
  for (let i = 0; i < newLength; i++) {
    const nextOffsetBuffer = Math.min(float32Array.length, Math.round((i + 1) * ratio));
    let accum = 0;
    let count = 0;
    for (let j = offsetBuffer; j < nextOffsetBuffer; j++) {
      accum += float32Array[j];
      count++;
    }
    const avg = count > 0 ? accum / count : 0;
    const s = Math.max(-1, Math.min(1, avg));
    pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    offsetBuffer = nextOffsetBuffer;
  }
  return _int16ToBase64(pcm16);
}

function _int16ToBase64(pcm16) {
  const bytes = new Uint8Array(pcm16.buffer);
  let binary = "";
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.byteLength; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

export class PcmMicStreamer {
  constructor(onChunk, { autoCommitOnSilence = false, onAutoCommit = null, maxDurationMs = 25000 } = {}) {
    this.onChunk = onChunk;
    this.autoCommitOnSilence = autoCommitOnSilence;
    this.onAutoCommit = onAutoCommit;
    this.maxDurationMs = maxDurationMs;
    this.ctx = null;
    this.stream = null;
    this.processor = null;
    this.active = false;
    this._hasSpoken = false;
    this._silenceMs = 0;
    this._elapsedMs = 0;
  }

  async start() {
    if (this.active) return;
    this._hasSpoken = false;
    this._silenceMs = 0;
    this._elapsedMs = 0;
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });
    this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    const source = this.ctx.createMediaStreamSource(this.stream);
    this.processor = this.ctx.createScriptProcessor(4096, 1, 1);
    const silentGain = this.ctx.createGain();
    silentGain.gain.value = 0;
    this.processor.onaudioprocess = (event) => {
      if (!this.active) return;
      const input = event.inputBuffer.getChannelData(0);
      const b64 = float32ToPcm16Base64(input, this.ctx.sampleRate, 16000);
      this.onChunk(b64);

      if (this.autoCommitOnSilence && this.onAutoCommit) {
        const frameMs = (input.length / this.ctx.sampleRate) * 1000;
        this._elapsedMs += frameMs;
        if (this._elapsedMs >= this.maxDurationMs) {
          this.active = false;
          this.onAutoCommit();
        }
      }
    };
    source.connect(this.processor);
    this.processor.connect(silentGain);
    silentGain.connect(this.ctx.destination);
    this.active = true;
  }

  stop() {
    this.active = false;
    if (this.processor) {
      this.processor.disconnect();
      this.processor = null;
    }
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    if (this.ctx) {
      this.ctx.close().catch(() => {});
      this.ctx = null;
    }
  }
}

export class AudioPlayerQueue {
  constructor() {
    this.ctx = null;
    this.nextStartTime = 0;
    this.sources = [];
  }

  _ensureCtx() {
    if (!this.ctx) {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
  }

  async enqueue(base64Audio, mimeType = "audio/pcm;rate=24000") {
    this._ensureCtx();
    if (this.ctx.state === "suspended") {
      await this.ctx.resume().catch(() => {});
    }
    const binary = atob(base64Audio);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);

    let audioBuffer;
    if (mimeType.includes("wav") || mimeType.includes("mpeg") || mimeType.includes("mp3") || mimeType.includes("ogg")) {
      audioBuffer = await this.ctx.decodeAudioData(bytes.buffer.slice(0));
    } else {
      const rateMatch = mimeType.match(/rate=(\d+)/);
      const sampleRate = rateMatch ? parseInt(rateMatch[1], 10) : 24000;
      const evenLen = bytes.byteLength - (bytes.byteLength % 2);
      const pcm16 = new Int16Array(bytes.buffer, 0, evenLen / 2);
      audioBuffer = this.ctx.createBuffer(1, pcm16.length, sampleRate);
      const channel = audioBuffer.getChannelData(0);
      for (let i = 0; i < pcm16.length; i++) {
        channel[i] = pcm16[i] / 0x8000;
      }
    }

    const src = this.ctx.createBufferSource();
    src.buffer = audioBuffer;
    src.connect(this.ctx.destination);
    const now = this.ctx.currentTime;
    const startAt = Math.max(now, this.nextStartTime);
    src.start(startAt);
    this.nextStartTime = startAt + audioBuffer.duration;
    this.sources.push(src);
    src.onended = () => {
      this.sources = this.sources.filter((s) => s !== src);
    };
  }

  stopAll() {
    this.sources.forEach((s) => {
      try {
        s.stop();
      } catch {
        // already stopped
      }
    });
    this.sources = [];
    this.nextStartTime = 0;
    if (typeof window !== "undefined" && window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
  }
}

export function speakBrowserTTS(text, language = "Hindi") {
  if (typeof window === "undefined" || !window.speechSynthesis || !text) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = LANG_TO_BCP47[language] || "hi-IN";
  utterance.rate = 1.02;
  window.speechSynthesis.speak(utterance);
}

export function createBrowserSpeechRecognizer({ language = "Hindi", onResult, onError, onEnd }) {
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRec) return null;
  const rec = new SpeechRec();
  rec.lang = LANG_TO_BCP47[language] || "hi-IN";
  rec.interimResults = false;
  rec.continuous = false;
  rec.onresult = (event) => {
    const res = event.results?.[0]?.[0];
    if (res?.transcript) {
      onResult(res.transcript, res.confidence ?? 0.9);
    }
  };
  rec.onerror = (e) => onError?.(e.error || "speech_error");
  rec.onend = () => onEnd?.();
  return rec;
}
