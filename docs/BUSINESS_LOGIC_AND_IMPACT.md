# Deliverables C & D: Business Logic Engine & Commercial Impact Assessment

## 1. Business Logic — How the AI Agent Decides (Deliverable C)

All 5 core commercial decisions are implemented deterministically in `backend/app/domain/intelligence.py`, `guardrails.py`, and `state_machine.py` (100% auditable, zero LLM math hallucinations):

### Decision 1: When to Call a Retailer
- **Hard Compliance Gate**: Immediately blocks any retailer with `Do_Not_Call_Flag = Yes` (blocks `R001` Sharma Traders, `R025` Ganesh Daily Needs, and `R082` Patel Super Store in the synthetic dataset).
- **Window Respect**: Honors each retailer's `Preferred_Calling_Window` (`10:00–12:00`, `12:00–14:00`, `15:00–17:00`, or `17:00–19:00 IST`) and explicit callback requests (`CS02`).
- **Priority Ranking (0–100)**:
  - `Priority = 0.50 × Urgency_Score + 0.30 × Value_Score + 0.20 × Assortment_Gap_Score`
  - `Urgency_Score`: Derived from `max(Days_Since_Last_Order / Purchase_Frequency_Days)` across the retailer's SKU history (739/1,000 synthetic history rows are overdue).
  - `Value_Score`: Weighted blend of `Typical_Order_Value_INR` and `Retailer_Segment` (`High > Medium > Low > Rural/Semi-urban`).

### Decision 2: What Products to Recommend
- Ranks historical SKUs strictly filtered by `Distributor_Inventory.Available_Stock_Units > 0` at the retailer's mapped `Distributor_ID`, weighted by `Overdue_Ratio × Avg_Monthly_Qty × Distributor_Billing_Price_INR`.
- Out-of-stock SKUs (`16` distributor-SKU pairs at `0` units) are excluded from proactive pitches and pre-mapped to tiered in-stock substitutes (same product different pack → same brand & category → same category).

### Decision 3: How Much to Recommend
- Weighted demand anchor scaled to purchase cadence:
  - `Base_Qty = round(0.5 × Last_Order_Qty + 0.3 × Prev_Order_Qty + 0.2 × (Avg_Monthly_Qty × Purchase_Freq_Days / 30))`
- **Hard Inventory Cap**: `Recommended_Qty = min(max(Base_Qty, MOQ_Units), Available_Stock_Units)`.

### Decision 4: When & What to Cross-Sell (Max 1 Per Call)
- Triggered **only after** core replenishment items are captured, and suppressed if the retailer is busy, annoyed, complaining, or declined ordering.
- **Selection Hierarchy** (always verified in stock):
  1. Explicit `Cross_Sell_Opportunity` tag (`Parachute 200 ml → 500 ml trade-up`, `Saffola Gold replenishment`, `Saffola Oats cross-sell`, `Livon / Set Wet personal care cross-sell`).
  2. **Dormant Preferred Brand Reactivation**: Brands listed in `Preferred_Brands` absent from recent `Purchase_History` (identified on **32/100 retailers** in the dataset).

### Decision 5: When to Escalate to a Human Representative
Automatically creates a structured `EscalationTicket` for the mapped distributor's sales rep on:
1. Explicit retailer request for a human rep (`CS10`).
2. Previous delivery / billing / short-quantity complaint (`CS06`, auto-tagged `HIGH` priority).
3. Unauthorized extra discount or custom trade-scheme negotiation (`CS08`).
4. Repeated unclear speech / ASR failure (`CS18`).
5. High-segment outlet experiencing major stockouts (`CS13`).

---

## 2. Commercial & Business Impact Assessment (Deliverable D)

Baseline anchored to the synthetic dataset (`Typical_Order_Value_INR` avg = **₹6,336**, exact **20% retailer margin**):

| Metric | Manual Human Telecalling | AI Telecalling Channel (Projected) | Commercial Driver |
| :--- | :--- | :--- | :--- |
| **Daily Calling Productivity** | 50–70 connected calls / agent / day | **500,000 outlets/day** (elastic concurrency) | Removes human staffing bottleneck & hits peak `17:00–19:00` window simultaneously. |
| **Retailer Connect & Engagement** | ~35–40% connect (arbitrary dial times) | **55–65% connect** (+15–25 pts) | Window-aligned calling + 10 native regional languages + respectful zero-pressure callbacks. |
| **Order Conversion Rate** | ~20–25% of connected calls | **30–38% of connected calls** (+8–13 pts) | Overdue SKU prompting anchored to exact last-order quantities + live in-stock substitutes. |
| **Average Order Value (AOV)** | ₹6,336 baseline | **₹7,000 – ₹7,400 (+10–17% lift)** | Consistent 1-per-call cross-sell (`Saffola Oats`, `Livon/Set Wet`) & `200ml → 500ml` pack trade-ups. |
| **Assortment Penetration (ECO / Lines per Bill)** | 2.2 – 2.5 SKUs/order | **3.0 – 3.5 SKUs/order (+25–40%)** | Systematic reactivation of dormant preferred brands (32% of outlets) without human fatigue. |
| **Cost per Captured Order** | ₹100 – ₹180 (salary, telecom, overhead) | **₹7 – ₹11 (>90% reduction)** | Makes Long-Tail (`Low` & `Rural / Semi-urban`, 35% of outlets) profitably serviceable! |
| **Field Market Intelligence** | Unstructured / lost in calls | **100% structured capture** | Competitor promo insights (`CS19`) & stockout demand signals feed regional trade marketing automatically. |
