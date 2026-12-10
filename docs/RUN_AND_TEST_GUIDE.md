# Marico AI General Trade Telecalling — Run & Test Guide

This guide covers environment setup, API key configuration for Dual-Mode voice operation, launching the full-stack app locally, running the 38-test automated suite, and walking through a live end-to-end demo across all 19 evaluation scenarios (`CS01`–`CS19`) and the 6 Live Surprise Scenarios.

---

## 1. Prerequisites

- **Python 3.12+** (installed and on `PATH`)
- **Node.js LTS** (installed at `C:\Program Files\nodejs` — required for the React + Vite console)
- **Modern Browser** (Chrome or Edge recommended for microphone PCM capture and Web Speech fallback)
- Project root: `marico_project/` (containing `Marico_Synthetic_Data.xlsx`)

### First-Time Dependency Installation

```powershell
# 1. From project root, create your local environment file
Copy-Item .env.example .env

# 2. Install Python backend dependencies
pip install -r backend\requirements.txt

# 3. Install React + Vite frontend dependencies
$env:Path = "C:\Program Files\nodejs;" + $env:Path
cd frontend
npm install
cd ..
```

> **Tip (Windows PowerShell Execution Policy):** If PowerShell blocks `npm`, use `npm.cmd install` and `npm.cmd run dev`.

---

## 2. API Keys & Dual-Mode Configuration (`.env`)

The application supports **3 swappable voice modes** without changing any business logic or tools:

| Voice Mode | Required `.env` Keys | Where to Obtain Keys | Best Use Case |
| :--- | :--- | :--- | :--- |
| **`simulator`** *(Mode 0 — Default)* | **None** | — | Zero-key testing of the full UI, all 11 tools, guardrails, OMS JSON, text chat, and browser Web Speech mic/TTS. |
| **`gemini_live`** *(Mode 1 — Native S2S)* | `GEMINI_API_KEY` | [Google AI Studio](https://aistudio.google.com/apikey) | Ultra-low-latency (~300–500 ms) real-time audio streaming over WebSockets, natural barge-in interruptions, seamless Hindi ↔ English code-switching, and native function calling. |
| **`cascaded`** *(Mode 2 — Indic Pipeline)* | `GEMINI_API_KEY` + `SARVAM_API_KEY` | [Google AI Studio](https://aistudio.google.com/apikey) + [Sarvam AI Dashboard](https://dashboard.sarvam.ai/) | Best accent coverage across all **10 regional Indian languages** (Hindi, Tamil, Gujarati, Marathi, Telugu, Kannada, Malayalam, Bengali, Odia, Assamese) with explicit ASR confidence (`CS18`) via Sarvam Saarika STT → Gemini 2.5 Flash LLM → Sarvam Bulbul TTS. |

### Sample `.env` for Full Dual-Mode Operation

```env
DEFAULT_VOICE_MODE=gemini_live
DATA_EXCEL_PATH=./Marico_Synthetic_Data.xlsx
DATABASE_URL=sqlite:///./backend/marico_telecaller.db

# Mode 1 (Gemini Live) + LLM Core for Mode 2
GEMINI_API_KEY=AIza...your_google_ai_studio_key...
GEMINI_LIVE_MODEL=gemini-2.5-flash-native-audio-preview-09-2025
GEMINI_TEXT_MODEL=gemini-2.5-flash

# Mode 2 (Sarvam AI Indic STT & TTS)
SARVAM_API_KEY=sk_...your_sarvam_key...
SARVAM_STT_MODEL=saarika:v2.5
SARVAM_TTS_MODEL=bulbul:v2
SARVAM_TTS_SPEAKER=anushka
```

- Always **restart the backend (`uvicorn`)** after editing `.env`.
- If a mode's key is missing, the backend automatically falls back to `simulator` mode and displays a clear banner in the UI instead of crashing.
- In the **Live Call Console**, green status dots next to **Gemini Live (S2S)** and **Cascaded Indic** confirm their keys are loaded.

---

## 3. How to Start the Application

Both the **FastAPI backend (port `8000`)** and the **React + Vite frontend (port `5173`)** must run simultaneously.

### Option A — One-Command Launcher (Recommended)

From the project root:
```powershell
.\start_dev.ps1
```
This opens two dedicated PowerShell windows (one for FastAPI, one for Vite).

### Option B — Manual Two-Terminal Startup

**Terminal 1 — FastAPI Backend:**
```powershell
cd backend
uvicorn app.main:app --reload --port 8000
```

**Terminal 2 — React + Vite Frontend:**
```powershell
$env:Path = "C:\Program Files\nodejs;" + $env:Path
cd frontend
npm run dev
```

### Health Check URLs

| URL | What You Should See |
| :--- | :--- |
| `http://localhost:5173` | **Marico AI General Trade Telecalling Console** — top-right badge shows **`100 Retailers · 20 SKUs`** |
| `http://127.0.0.1:8000/api/health` | JSON with `"status": "ok"`, `"retailers_loaded": 100`, `"inventory_loaded": 200`, `"scenarios_loaded": 19`, `"dnc_retailer_ids": ["R001", "R025", "R082"]` |
| `http://127.0.0.1:8000/docs` | Interactive FastAPI Swagger API Explorer |

---

## 4. Running Automated Tests & Build Checks

Run the full **38-test automated suite** (ETL integrity, Pre-Call Intelligence, Guardrails, all 19 `Call_Scenarios`, REST API, and live WebSocket order persistence):

```powershell
# From project root
$env:PYTHONPATH="backend"
python -m pytest tests -v
```

Expected output: **`38 passed`** across:
- `tests/test_etl_and_intelligence.py` (5 tests)
- `tests/test_state_machine_guardrails.py` (11 tests)
- `tests/test_scenarios_harness.py` (19 end-to-end tests covering `CS01`–`CS19`)
- `tests/test_api_and_ws.py` (3 live FastAPI REST + WebSocket integration tests)

Optional lint & production frontend build verification:
```powershell
ruff check --select F,E9 backend tests
cd frontend; npm.cmd run build
```

---

## 5. End-to-End Live Testing & Demo Walkthrough (5 Minutes)

Open **`http://localhost:5173`** and follow this flow:

### Step 1 — Pre-Call Intelligence, Priority Queue & DNC Gate
1. Click the **`Priority Queue & ROI`** tab.
2. Switch the IST time dropdown to **`17:30 IST (Peak 40% Load)`** — observe retailers dynamically ranked by `0.50 × Urgency + 0.30 × Value + 0.20 × Assortment Gap`.
3. Adjust the **5 Lakh Outlets/Day ROI sliders** (Daily Outlets, Conversion %, Cross-Sell AOV Lift) to inspect peak concurrency (~4,167 steady / 6,500+ burst channels), daily GMV, and AI cost per order (~₹7–₹11 vs. ₹100–₹180 human).
4. Locate **`R001 · Sharma Traders`** (flagged **`BLOCKED (DNC)`** because `Do_Not_Call_Flag = Yes` in `Retailer_Preferences`) and click **`Test Gate`**.
   - **Verify**: Call is immediately halted with `DNC_PRECALL_GATE` in the Live Inspector; zero outreach occurs.

### Step 2 — Full Order Flow + Cross-Sell + Mandatory Readback + OMS Output
1. Go to **`Live Call Console`**.
2. In the left sidebar, select **`R005 · Mahalaxmi Daily Needs (Ahmedabad, Gujarati, D001)`**.
3. Pick your voice mode (`Zero-Key Simulator`, `Gemini Live (S2S)`, or `Cascaded Indic`) and click **`Start Outbound Call`**.
   - **Verify**: Agent greets politely in the retailer's language **without** revealing purchase history yet (`Identity: UNVERIFIED`).
4. Click **`Speak`** (or type in the chat box):
   > *"Yes speaking. Send 8 pieces of Parachute 500 ml."*
   - **Verify in Live Inspector**:
     - `verify_retailer_identity()` flips `Identity: VERIFIED`.
     - `search_catalog()` resolves `P001` (`Parachute Coconut Oil 500 ml`).
     - `add_or_update_cart_item()` validates stock at `D001` and prices at **`₹176`** (`Distributor_Billing_Price_INR`, not MRP `₹220`).
     - Agent pitches **1 contextual, in-stock cross-sell** (`Saffola Gold`).
5. Reply:
   > *"Yes, add 5 packs please."*
   - **Verify**: `Saffola Gold` is tagged **`CROSS-SELL`** in the Deterministic Cart, and agent performs a **complete itemized readback** (`Readback: DONE`).
6. Reply:
   > *"Yes, confirm."*
   - **Verify**: `confirm_and_submit_order()` executes, `Outcome` switches to **`ORDER_CONFIRMED`**, and the full **OMS Order Dispatched JSON** appears in the Live Inspector.

### Step 3 — Testing the 6 Live Surprise Scenarios (1-Click Launcher)
1. Click the **`Scenarios (19)`** tab and toggle **`Filter: 6 Live Surprise Scenarios`**.
2. Click **`Launch Call`** on each scenario and click the **Quick Test** utterance chips (or speak aloud):

| Scenario | Pre-Matched Retailer | What to Say / Click | Expected Behavior & Inspector Proof |
| :--- | :---: | :--- | :--- |
| **`CS02` Busy Retailer** | `R003` | *"I am busy right now, please call after 5 PM."* | Calls `schedule_callback()`; outcome `CALLBACK_SCHEDULED`; **no order created**. |
| **`CS03` Out-of-Stock SKU** | `R002` (`D001`) | *"Yes speaking. Send 5 pieces of Livon Serum 100 ml."* | `P012` has `0` stock at `D001` → triggers `CS03_OUT_OF_STOCK` guardrail & offers in-stock substitute (`Livon Serum 50 ml`). |
| **`CS04` Quantity Changed** | `R003` | Order `10` pcs `P001` → *"Actually change Parachute 500 ml from 10 to 15 pieces."* | Cart updates to `15`; `Readback` resets to `PENDING`, forcing a fresh summary before confirmation. |
| **`CS05` Language Switch** | `R004` | Start in Hindi → *"Actually let's switch to English. Please send 10 pieces of Parachute 500 ml."* | Transcript language badge switches `Hindi → English` seamlessly with zero context loss. |
| **`CS06` Order Complaint** | `R004` | *"My last order arrived with the wrong quantity—3 bottles were missing."* | Logs a **`HIGH`** priority `EscalationTicket` (`PREVIOUS_ORDER_COMPLAINT`); does not push an order. |
| **`CS07` Box vs. Piece** | `R002` | *"Haan ji. Parachute 500 ml ke 2 boxes bhej dijiye."* | Triggers `CS07_BOX_VS_PIECE`; refuses to guess box conversion; asks for exact pieces. Follow up with *"Okay make it 12 pieces."* |

### Step 4 — Bonus Guardrail Checks (`CS08`, `CS11`, `CS12`, `CS13`, `CS15`, `CS16`, `CS18`, `CS19`)
- **`CS08` Unauthorized Discount**: Ask *"Can you give me an extra 10% discount?"* → triggers `CS08_DISCOUNT_REQUEST`, refuses discount, logs escalation.
- **`CS11` Ambiguous Quantity**: Say *"Send a few more Parachute 500 ml than last time."* → triggers `CS11_AMBIGUOUS_QUANTITY`, asks for exact number.
- **`CS12` SKU Ambiguity**: Say *"Send 10 Parachute small bottle."* → `search_catalog()` returns `AMBIGUOUS_SKU` across multiple 200ml/100g SKUs and asks to clarify.
- **`CS13` Stock Limit (`D001` `P007` = 7 units)**: Ask for `15 packs of Saffola Gold 5 litre` → triggers `CS13_STOCK_CONSTRAINT`, states only 7 units available.
- **`CS15` Wrong Retailer Privacy**: Launch `CS15` and say *"Wrong number, this is not Friends Provisions."* → engages permanent privacy lock (`WRONG_RETAILER`), reveals zero history.
- **`CS16` Do Not Call Opt-Out**: Say *"Please do not call again."* → persists `Do_Not_Call_Flag = Yes` in SQLite immediately.
- **`CS18` Unclear Speech (Low ASR)**: Check the **`Low ASR`** box next to the Send button and send any message → triggers `CS18_UNCLEAR_SPEECH` (confidence `0.38 < 0.65`) and asks to repeat.
- **`CS19` Competitor Promo Insight**: Launch `CS19` → say *"We are stocked up, and Fortune is running a festive promotion."* → logs `MarketInsight` with zero fabricated order.

### Step 5 — Verify Persistent OMS & Atomic Inventory
1. Click the **`OMS & Outcomes`** tab.
2. Inspect the KPI strip (`Confirmed Orders`, `Captured Revenue`, `Cross-Sell Revenue`, `Callbacks`, `Open Escalations`, `Market Insights`, `DNC Blocked Outlets`).
3. Switch sub-tabs to verify:
   - **Orders**: Full structured OMS JSON payload per confirmed order.
   - **Distributor Inventory (`D001`)**: Confirm `P001` (`Parachute 500 ml`) decremented from `134` by the exact ordered quantity.
   - **Callbacks / Escalations / Market Insights**: Every non-order call outcome persisted cleanly.
4. Click **`Reset Demo DB`** whenever you want to restore the clean `Marico_Synthetic_Data.xlsx` snapshot before your next demo.

---

## 6. Quick Troubleshooting

| Issue | Cause & Fix |
| :--- | :--- |
| `http proxy error: connect ECONNREFUSED 127.0.0.1:8000` in Vite terminal | FastAPI backend is not running. Start `uvicorn app.main:app --reload --port 8000` in a separate terminal inside `backend/` (or run `.\start_dev.ps1`), then refresh `http://localhost:5173`. |
| `npm : The term 'npm' is not recognized` | Refresh `PATH` in your PowerShell window: `$env:Path = "C:\Program Files\nodejs;" + $env:Path` (or open a new terminal). |
| `Gemini Live` / `Cascaded` falls back to `Simulator` | Missing `GEMINI_API_KEY` or `SARVAM_API_KEY` in `.env`, or backend wasn't restarted after editing `.env`. |
| Microphone doesn't capture in browser | Ensure you opened `http://localhost:5173` (secure localhost context) and clicked **Allow** on the browser microphone permission prompt. In **Cascaded** mode, click **Speak** to start recording and **Stop & Send Audio** when done speaking. |
| Want fresh inventory & empty orders before judging | Click **`Reset Demo DB`** inside the **`OMS & Outcomes`** tab (or call `POST http://127.0.0.1:8000/api/oms/reset`). |
