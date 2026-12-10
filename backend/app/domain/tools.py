"""LLM Function-Calling Tool Registry & Dispatcher.

Exposes the exact same 11 deterministic tools (and JSON Schemas) across:
- Mode 1: Gemini 2.5 Flash Live API
- Mode 2: Cascaded Pipeline (Sarvam AI STT/TTS + Gemini 2.5 Flash LLM)
- Mode 0: Zero-Key Deterministic Simulator
"""

from __future__ import annotations

from typing import Any

from app.domain.schemas import ToolExecutionResult
from app.domain.state_machine import OrderStateMachine

TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "verify_retailer_identity",
        "description": (
            "MANDATORY FIRST STEP before disclosing purchase history or taking orders. "
            "Records whether the person answering is the named retailer at the expected city (CS15)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "is_correct_retailer": {
                    "type": "BOOLEAN",
                    "description": "True if caller confirmed store identity, False if wrong person/number.",
                },
                "notes": {"type": "STRING", "description": "Optional verification note."},
            },
            "required": ["is_correct_retailer"],
        },
    },
    {
        "name": "search_catalog",
        "description": (
            "Search the 20-SKU Marico Product_Master by brand, product name, or pack size. "
            "Detects SKU ambiguity (e.g., 'Parachute small bottle' or 'Saffola Gold') so you can clarify pack size (CS12)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Product name, brand, pack size, or SKU ID (e.g. 'Parachute 500 ml', 'Saffola Gold').",
                }
            },
            "required": ["query"],
        },
    },
    {
        "name": "check_inventory",
        "description": (
            "Check real-time Available_Stock_Units at the retailer's mapped distributor for a specific SKU_ID. "
            "Automatically returns in-stock substitutes if SKU is out of stock (CS03)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "sku_id": {"type": "STRING", "description": "Exact SKU_ID such as P001, P006."}
            },
            "required": ["sku_id"],
        },
    },
    {
        "name": "add_or_update_cart_item",
        "description": (
            "Add a validated SKU to the retailer's active order cart or update its quantity (CS01, CS04, CS17). "
            "Automatically enforces box-vs-piece check (CS07), vague quantity check (CS11), distributor stock caps (CS03, CS13), "
            "and Distributor_Billing_Price_INR pricing without unauthorized discounts (CS08)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "sku_id": {"type": "STRING", "description": "Exact SKU_ID (e.g., P001)."},
                "quantity": {
                    "type": "INTEGER",
                    "description": "Exact positive integer quantity in sellable units. Never guess.",
                },
                "unit_expression": {
                    "type": "STRING",
                    "description": "Unit phrase spoken by retailer (e.g., 'piece', '1-litre pack', 'boxes').",
                },
                "is_cross_sell": {
                    "type": "BOOLEAN",
                    "description": "True if added as a result of a cross-sell/trade-up suggestion (CS14).",
                },
                "requested_discount_pct": {
                    "type": "NUMBER",
                    "description": "Non-zero ONLY if retailer asked for an unauthorized extra discount (CS08).",
                },
            },
            "required": ["sku_id", "quantity"],
        },
    },
    {
        "name": "remove_cart_item",
        "description": "Remove a SKU from the retailer's active order cart.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "sku_id": {"type": "STRING", "description": "SKU_ID to remove from cart."}
            },
            "required": ["sku_id"],
        },
    },
    {
        "name": "get_order_summary",
        "description": (
            "Compute the complete itemized cart summary with Distributor_Billing_Price_INR totals. "
            "MUST be called and read aloud before confirm_and_submit_order(), and recalled after any edit (CS04, CS17)."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "confirm_and_submit_order",
        "description": (
            "Finalize the order, decrement distributor inventory, and generate the structured Distributor OMS JSON. "
            "ONLY call AFTER reading back get_order_summary() AND receiving explicit verbal confirmation."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "explicit_verbal_confirmation": {
                    "type": "BOOLEAN",
                    "description": "Must be True only when the retailer explicitly confirmed the latest readback.",
                }
            },
            "required": ["explicit_verbal_confirmation"],
        },
    },
    {
        "name": "schedule_callback",
        "description": (
            "Schedule a follow-up callback when the retailer is busy (CS02) or declines an order now "
            "but agrees to a later callback."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "requested_time": {
                    "type": "STRING",
                    "description": "Preferred callback time stated by retailer (e.g., 'after 5 PM', 'tomorrow morning').",
                },
                "reason": {"type": "STRING", "description": "Brief reason for the callback."},
            },
            "required": ["requested_time", "reason"],
        },
    },
    {
        "name": "log_complaint_or_escalation",
        "description": (
            "Log a structured escalation ticket for a human sales representative when the retailer "
            "complains about a previous order (CS06), requests a human rep (CS10), or insists on an unauthorized discount (CS08)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": "One of: PREVIOUS_ORDER_COMPLAINT, HUMAN_SALES_REP_REQUEST, DISCOUNT_NEGOTIATION, STOCKOUT_ESCALATION.",
                },
                "summary": {
                    "type": "STRING",
                    "description": "Concise factual summary of the retailer's issue or request.",
                },
                "priority": {
                    "type": "STRING",
                    "description": "LOW, MEDIUM, or HIGH.",
                },
            },
            "required": ["category", "summary"],
        },
    },
    {
        "name": "mark_do_not_call",
        "description": (
            "Immediately opt the retailer out (sets Do_Not_Call_Flag=Yes in DB) when they say 'do not call again' (CS16)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "reason": {
                    "type": "STRING",
                    "description": "Retailer's opt-out statement.",
                }
            },
            "required": ["reason"],
        },
    },
    {
        "name": "log_market_insight",
        "description": (
            "Capture field market intelligence such as competitor promotions or pricing signals "
            "when a stocked-up retailer shares market feedback without placing an order (CS19)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "topic": {
                    "type": "STRING",
                    "description": "e.g. COMPETITOR_PROMOTION, DEMAND_SIGNAL, STOCK_OVERHANG.",
                },
                "competitor_name": {
                    "type": "STRING",
                    "description": "Optional competitor brand name if mentioned.",
                },
                "details": {
                    "type": "STRING",
                    "description": "Summary of the insight shared by the retailer.",
                },
            },
            "required": ["topic", "details"],
        },
    },
]


class ToolDispatcher:
    """Executes LLM tool invocations against an active OrderStateMachine."""

    def __init__(self, machine: OrderStateMachine) -> None:
        self.machine = machine

    def execute(self, tool_name: str, arguments: dict[str, Any] | None = None) -> ToolExecutionResult:
        args = arguments or {}
        if tool_name == "verify_retailer_identity":
            return self.machine.verify_retailer_identity(
                is_correct_retailer=bool(args.get("is_correct_retailer", False)),
                notes=str(args.get("notes", "")),
            )
        if tool_name == "search_catalog":
            return self.machine.search_catalog(query=str(args.get("query", "")))
        if tool_name == "check_inventory":
            return self.machine.check_inventory(sku_id=str(args.get("sku_id", "")))
        if tool_name == "add_or_update_cart_item":
            return self.machine.add_or_update_cart_item(
                sku_id=str(args.get("sku_id", "")),
                quantity=args.get("quantity"),
                unit_expression=args.get("unit_expression"),
                is_cross_sell=bool(args.get("is_cross_sell", False)),
                requested_discount_pct=float(args.get("requested_discount_pct", 0.0) or 0.0),
                asr_confidence=args.get("asr_confidence"),
            )
        if tool_name == "remove_cart_item":
            return self.machine.remove_cart_item(sku_id=str(args.get("sku_id", "")))
        if tool_name == "get_order_summary":
            return self.machine.get_order_summary()
        if tool_name == "confirm_and_submit_order":
            return self.machine.confirm_and_submit_order(
                explicit_verbal_confirmation=bool(args.get("explicit_verbal_confirmation", False))
            )
        if tool_name == "schedule_callback":
            return self.machine.schedule_callback(
                requested_time=str(args.get("requested_time", "")),
                reason=str(args.get("reason", "")),
            )
        if tool_name == "log_complaint_or_escalation":
            return self.machine.log_complaint_or_escalation(
                category=str(args.get("category", "HUMAN_SALES_REP_REQUEST")),
                summary=str(args.get("summary", "")),
                priority=str(args.get("priority", "MEDIUM")),
            )
        if tool_name == "mark_do_not_call":
            return self.machine.mark_do_not_call(
                reason=str(args.get("reason", "Retailer opted out"))
            )
        if tool_name == "log_market_insight":
            return self.machine.log_market_insight(
                topic=str(args.get("topic", "MARKET_SIGNAL")),
                details=str(args.get("details", "")),
                competitor_name=args.get("competitor_name"),
            )

        return ToolExecutionResult(
            tool_name=tool_name,
            ok=False,
            code="UNKNOWN_TOOL",
            message=f"Tool '{tool_name}' is not registered.",
        )
