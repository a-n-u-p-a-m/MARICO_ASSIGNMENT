# Deliverable E: Prototype-to-Production Rollout Roadmap for Marico

## Phase 1: Controlled Distributor Pilot (Days 1–60)
- **Scope**: 2–3 urban/semi-urban distributors (~1,500–2,500 GT outlets), 2 primary languages (Hindi + Marathi/Tamil).
- **Key Engineering Milestones**:
  - Integrate real **Marico DMS / SAP ERP** read-only inventory & purchase history snapshots (hourly CDC sync) and idempotent order-creation webhook with distributor approval gate.
  - Complete **TRAI DLT registration**, explicit retailer opt-in consent workflow, and automated **NDNC / DNC scrubbing** before every dial.
  - Connect **India SIP Trunking (Exotel / Tata)** with local caller IDs & call recording consent disclosure.
  - Shadow-QA every call with automated LLM-as-a-Judge scoring (hallucination check, stock compliance, polite tone, readback accuracy) + human spot checks.
- **Exit Criteria**: >98% order accuracy (zero stock/price errors), >30% conversion on overdue outlets, CSAT ≥ 4.2/5 from participating retailers.

## Phase 2: Multi-Region & 10-Language Expansion (Months 3–6)
- **Scope**: 50–100 distributors (~50,000–100,000 outlets) across all 10 regional languages (`Hindi`, `Tamil`, `Gujarati`, `Marathi`, `Telugu`, `Kannada`, `Malayalam`, `Bengali`, `Odia`, `Assamese`).
- **Key Engineering Milestones**:
  - Migrate voice execution from pure API to **hybrid self-hosted Indic STT/TTS GPU pools** + prompt-cached LLM routing to cut per-call cost below ₹3.50.
  - Add **Master Case / Box-to-Piece Conversion Tables** (`Units_Per_Box` per SKU) from Marico's ERP so colloquial *"2 peti"* orders resolve seamlessly while keeping verbal confirmation.
  - Integrate **approved trade schemes & dynamic slab discounts** (read-only from ERP Pricing Engine) so legitimate scheme queries are answered accurately while still blocking unauthorized discounts.
  - Add **WhatsApp Business Order Confirmation Receipts** automatically sent right after verbal order confirmation.

## Phase 3: Pan-India 5 Lakh Outlets/Day Scale & ML Optimization (Months 6–12)
- **Scope**: Pan-India GT universe (500,000+ outlets called/day across peak `17:00–19:00 IST` window).
- **Key Engineering Milestones**:
  - Deploy geo-distributed active-active SIP SBCs + Kubernetes auto-scaling voice worker clusters (6,500+ concurrent channels) + Kafka regional partitioning.
  - Upgrade heuristic recommendation rules to **contextual ML uplift models** (XGBoost / Two-Tower collaborative filtering trained on live call outcomes, seasonality, local festivals, and competitor promo insights captured via `CS19`).
  - Close the **Human-AI Hybrid Loop**: Field sales reps focus on new outlet acquisition, merchandising, credit resolution, and high-priority AI escalations (`CS06`, `CS10`), while AI handles high-frequency replenishment & long-tail rural coverage.
  - Continuous governance: real-time drift monitoring, regional accent WER dashboards, automated rollback guardrails, and monthly commercial ROI attribution by territory.
