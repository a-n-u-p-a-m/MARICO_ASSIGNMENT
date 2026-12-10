# Deliverable B: Product & Technology Architecture + 5 Lakh Outlets/Day Scale Blueprint

## 1. Prototype & Modular Production Technology Stack

| Layer | Prototype Implementation | Production (5 Lakh/Day) Evolution |
| :--- | :--- | :--- |
| **Voice Interface & Telephony** | Browser WebRTC PCM capture (16kHz) + WAV/PCM playback with barge-in + Web Speech zero-key fallback (`frontend/src/lib/audio.js`). | Geo-distributed India SIP SBCs (Mumbai, Chennai, Delhi) + Multi-carrier SIP Trunks (Exotel / Tata / Airtel) supporting 7,000+ channels. |
| **Real-Time Voice Engine (Dual-Mode)** | **Mode 1**: Gemini 2.5 Flash Live API (`gemini_live.py`) — native S2S audio + barge-in.<br>**Mode 2**: Cascaded Indic (`cascaded.py`) — Sarvam AI Saarika STT → Gemini 2.5 Flash LLM → Sarvam Bulbul TTS.<br>**Mode 0**: Zero-Key Deterministic Simulator (`simulator.py`). | Self-hosted / enterprise Indic STT (IndicConformer / Whisper-v3-turbo on Triton GPUs) + Prompt-cached Gemini Flash / Fine-tuned 8B-14B SLM + Indic Neural TTS for 3–5× lower per-minute cost. |
| **Conversation & Order State Machine** | Deterministic Python `OrderStateMachine` (`state_machine.py`) + `guardrails.py` + 11 function-calling tools (`tools.py`). | Stateless gRPC Order & Inventory Microservice backed by Redis Cluster (session state + short-lived inventory reservations). |
| **Pre-Call Recommendation Engine** | `intelligence.py` — DNC gating, calling-window check, urgency/value priority score, weighted qty formula, 1-per-call cross-sell & OOS substitution. | Nightly Spark/Airflow batch scoring + real-time delta triggers on distributor stock & DMS order events; Phase 2 ML uplift models. |
| **Data & OMS Integration** | SQLite seeded dynamically from 7-sheet `Marico_Synthetic_Data.xlsx` (`etl.py`) + structured OMS JSON webhook (`oms.py`). | PostgreSQL / SAP DMS CDC sync + Kafka event bus (`orders`, `callbacks`, `escalations`, `market_insights`, `dnc_updates`) with idempotent order keys. |

---

## 2. Scaling to 5 Lakh (500,000) Outlets Called Per Day

### 2.1 Peak Concurrency & Capacity Math
Using the empirical calling-window skew observed in `Retailer_Preferences` (**40% prefer 17:00–19:00 IST**, 29% 12:00–14:00, 19% 15:00–17:00, 12% 10:00–12:00):

- **Daily Target**: `500,000` unique outlets dialed/day.
- **Total Dial Attempts (with retries)**: At 60% first-attempt answer rate and up to 2 retries → **~750,000 dial attempts/day** (~400,000 connected calls).
- **Peak 2-Hour Window (`17:00–19:00 IST`)**:
  - 40% of load = `200,000` outlets → `~300,000` dial attempts in `7,200` seconds (**~42 calls/sec**).
  - Blended attempt duration (~150s connected, ~25s unanswered → ~100s average):
    - **Steady Peak Concurrency**: `(300,000 × 100s) / 7,200s ≈ 4,167 concurrent calls`.
  - **Provisioned Burst Capacity (1.5× month-end/festive headroom)**: **6,500–7,000 concurrent voice sessions**.

### 2.2 Infrastructure Sizing & Unit Economics (5L/Day)
- **Stateless Voice Workers (Kubernetes)**: ~130 pods (50 concurrent WebSocket/RTP streams per 4-vCPU pod), HPA auto-scaled on Kafka lag & calling-window schedules.
- **GPU Inference Pool (Cascaded Indic STT + TTS)**: ~45–60 L4/A10G GPUs auto-scaled across Mumbai & Hyderabad availability zones during `10:00–19:00 IST` (scaled near-zero overnight to save ~60% compute!).
- **Estimated Cost per 2.5-Minute Connected Call**:
  - Bulk India SIP Trunking: ₹0.35–₹0.45/min → **₹1.00**
  - Enterprise / Self-hosted Indic STT + TTS: ₹0.40–₹0.60/min → **₹1.25**
  - Cached LLM / Fine-tuned SLM (11 tool calls): ₹0.25–₹0.45/min → **₹0.85**
  - **Total Connected Call Cost**: **₹2.50 – ₹3.75** (vs ₹25–₹45 for human telecalling → **85–90% cost reduction**).
- **Cost per Captured Order** (at 35% conversion, ₹6,336 average order value): **₹7 – ₹11 per order (<0.2% of order value)**.
