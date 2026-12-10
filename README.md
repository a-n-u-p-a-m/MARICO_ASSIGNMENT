# Marico AI-Powered General Trade Telecalling Agent

An intelligent, multilingual, dual-mode outbound voice AI telecalling prototype built for Marico's General Trade (GT) distribution ecosystem—powered by a deterministic order state machine, inventory guardrails, and an operations console.

## Architecture Highlights

- **Dual-Mode Voice Engine (Swappable Adapters)**:
  - **Mode 1 — Gemini Live API (`gemini_live`)**: Native Speech-to-Speech over WebSockets with sub-500ms barge-in, natural Hindi/English code-switching, and native function calling.
  - **Mode 2 — Cascaded Indic Pipeline (`cascaded`)**: Streaming **Sarvam AI** Indic STT (10 regional languages + ASR confidence scoring) → **Gemini 2.5 Flash** tool-calling LLM → **Sarvam Bulbul** Indic TTS.
  - **Mode 0 — Zero-Key Simulator (`simulator`)**: Works immediately with no API keys using deterministic intent/tool execution + optional browser Web Speech API so the entire business logic, UI, and 19 scenarios can be verified before adding keys.
- **Deterministic Business & Safety Core**:
  - **Pre-Call Intelligence**: Automated `Do_Not_Call_Flag` gating (catches `R001`, `R025`, `R082`), calling-window checks, urgency-weighted priority queue, inventory-capped replenishment qty formulas, and 1-per-call cross-sell / dormant-brand recommendations.
  - **Guardrailed Order State Machine**: Enforces identity verification before disclosing history (`CS15`), zero hallucinated box-to-piece conversions (`CS07`), strict `Available_Stock_Units` caps (`CS03`/`CS13`), `Distributor_Billing_Price_INR` billing math, no unauthorized discounts (`CS08`), and mandatory readback confirmation (`CS04`/`CS17`).
  - **First-Class Non-Order Outcomes**: Persists structured **Orders**, **Callbacks**, **Complaints/Escalations**, **DNC Updates**, and **Competitor Market Insights**.

## Codebase Structure

```text
marico_project/
├── Marico_Candidate_Challenge (002).docx   # Original challenge document
├── Marico_Synthetic_Data.xlsx              # 7-sheet synthetic dataset
├── .env.example                            # API keys & mode configuration
├── backend/                                # FastAPI + WebSocket Dual-Mode Voice & Business Engine
│   ├── requirements.txt
│   ├── pyproject.toml
│   └── app/
│       ├── db/                             # SQLAlchemy models & 7-sheet Excel ETL
│       ├── domain/                         # Pre-call intelligence, order state machine, guardrails, 11 LLM tools
│       ├── voice/                          # Dual-mode voice adapters (Gemini Live, Cascaded, Simulator) & prompts
│       ├── integrations/                   # Distributor OMS JSON webhook & SIP telephony adapter stub
│       └── api/                            # REST APIs & live bidirectional WebSocket (/ws/call/{session_id})
├── frontend/                               # Lightweight React + Vite + Tailwind Operations & Call Console
│   └── src/
│       ├── lib/                            # REST client & Web Audio PCM / Web Speech helpers
│       ├── hooks/                          # Live call session & dual-mode WebSocket hook
│       └── components/                     # RetailerSidebar, ScenarioLauncher, CallConsole, LiveInspector, OmsDashboard
├── tests/                                  # Automated ETL, Guardrail, and 19-Scenario (CS01-CS19) Test Harness
└── docs/                                   # Deliverables B, C, D, E (HLD, 5L/Day Scale Math, Business Impact, Roadmap)
```

## Quickstart (Once Implementation Is Complete)

### 1. Configure Environment
```powershell
Copy-Item .env.example .env
# Add GEMINI_API_KEY and/or SARVAM_API_KEY when ready for live voice modes
```

### 2. Backend (Python 3.12 + FastAPI)
```powershell
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend (React + Vite + Tailwind — requires Node.js LTS)
```powershell
cd frontend
npm install
npm run dev
```

### 4. Run Automated 37-Test Verification Suite
```powershell
$env:PYTHONPATH="backend"
python -m pytest tests -v
```

For the full setup, API key matrix, 5-minute demo playbook, and troubleshooting steps, see [docs/RUN_AND_TEST_GUIDE.md](docs/RUN_AND_TEST_GUIDE.md).
