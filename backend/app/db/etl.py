"""Dynamic 7-sheet Excel ETL loader & data-integrity auditor.

Handles real-world quirks in Marico_Synthetic_Data.xlsx:
- Does not hardcode README counts (loads actual 200 inventory rows & 19 scenarios)
- Uses pure-stdlib XML parser fallback when openpyxl is not installed
- Preserves DNC flags (R001, R025, R082) and audits cross-sheet integrity
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import (
    CallbackTask,
    CallScenario,
    CallSessionLog,
    DistributorInventory,
    EscalationTicket,
    MarketInsight,
    Order,
    OrderItem,
    Product,
    PurchaseHistory,
    Retailer,
    RetailerPreference,
)


@dataclass
class EtlReport:
    """Summary returned after seeding/validating the synthetic workbook."""

    retailers_loaded: int = 0
    products_loaded: int = 0
    purchase_history_loaded: int = 0
    inventory_loaded: int = 0
    preferences_loaded: int = 0
    scenarios_loaded: int = 0
    dnc_retailer_ids: list[str] = field(default_factory=list)
    duplicate_retailer_names_count: int = 0
    out_of_stock_pairs_count: int = 0
    audit_notes: list[str] = field(default_factory=list)


def _col_to_idx(col_str: str) -> int:
    idx = 0
    for ch in col_str:
        idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return idx - 1


def _read_xlsx_stdlib(excel_path: Path) -> dict[str, list[dict[str, Any]]]:
    """Pure-stdlib XLSX reader (zero external deps, reliable in restricted envs)."""
    sheets: dict[str, list[dict[str, Any]]] = {}
    with zipfile.ZipFile(excel_path, "r") as zf:
        shared_strings: list[str] = []
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall("m:si", ns):
                shared_strings.append("".join(t.text or "" for t in si.findall(".//m:t", ns)))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels_root}
        ns_wb = {
            "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
            "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        }

        for sh in wb_root.findall(".//m:sheet", ns_wb):
            sheet_name = sh.attrib["name"]
            rid = sh.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
            target = rel_map[rid]
            if not target.startswith("xl/"):
                target = "xl/" + target.lstrip("/")

            ws_root = ET.fromstring(zf.read(target))
            raw_rows: list[list[Any]] = []
            max_cols = 0
            for row_el in ws_root.findall(".//m:sheetData/m:row", ns):
                row_cells: dict[int, Any] = {}
                for c_el in row_el.findall("m:c", ns):
                    match = re.match(r"([A-Z]+)(\d+)", c_el.attrib["r"])
                    if not match:
                        continue
                    c_idx = _col_to_idx(match.group(1))
                    max_cols = max(max_cols, c_idx + 1)
                    c_type = c_el.attrib.get("t", "")
                    v_el = c_el.find("m:v", ns)
                    is_el = c_el.find("m:is", ns)
                    val: Any = None
                    if c_type == "s" and v_el is not None and v_el.text is not None:
                        val = shared_strings[int(v_el.text)]
                    elif c_type == "inlineStr" and is_el is not None:
                        val = "".join(t.text or "" for t in is_el.findall(".//m:t", ns))
                    elif c_type == "b" and v_el is not None:
                        val = v_el.text == "1"
                    elif v_el is not None and v_el.text is not None:
                        raw = v_el.text
                        try:
                            val = float(raw) if "." in raw else int(raw)
                        except ValueError:
                            val = raw
                    row_cells[c_idx] = val
                raw_rows.append([row_cells.get(i) for i in range(max_cols)])

            if not raw_rows:
                sheets[sheet_name] = []
                continue
            headers = [str(h).strip() if h is not None else "" for h in raw_rows[0]]
            records: list[dict[str, Any]] = []
            for row in raw_rows[1:]:
                if not any(x is not None and str(x).strip() != "" for x in row):
                    continue
                padded = row + [None] * (len(headers) - len(row))
                records.append(dict(zip(headers, padded)))
            sheets[sheet_name] = records
    return sheets


def load_workbook_sheets(excel_path: Path) -> dict[str, list[dict[str, Any]]]:
    """Read all workbook sheets as list[dict], preferring openpyxl if installed."""
    if not excel_path.exists():
        raise FileNotFoundError(f"Synthetic Excel workbook not found at: {excel_path}")
    try:
        import openpyxl  # type: ignore[import-not-found]

        wb = openpyxl.load_workbook(excel_path, data_only=True, read_only=True)
        sheets: dict[str, list[dict[str, Any]]] = {}
        for name in wb.sheetnames:
            ws = wb[name]
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                sheets[name] = []
                continue
            headers = [str(h).strip() if h is not None else "" for h in rows[0]]
            records = []
            for r in rows[1:]:
                if not any(x is not None and str(x).strip() != "" for x in r):
                    continue
                records.append(dict(zip(headers, r)))
            sheets[name] = records
        wb.close()
        return sheets
    except ImportError:
        return _read_xlsx_stdlib(excel_path)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"yes", "true", "1", "y"}


def seed_database_from_excel(
    db: Session,
    excel_path: Path | None = None,
    force_reset: bool = False,
) -> EtlReport:
    """Ingest all 7 sheets of Marico_Synthetic_Data.xlsx into SQLite/PostgreSQL.

    When `force_reset=False`, skips seeding if `retailers` already contains rows.
    """
    existing_count = db.scalar(select(func.count()).select_from(Retailer)) or 0
    if existing_count > 0 and not force_reset:
        return _build_report_from_db(db)

    path = excel_path or get_settings().data_excel_path
    sheets = load_workbook_sheets(path)

    # Clear tables in FK-safe order
    for model in (
        OrderItem,
        Order,
        CallbackTask,
        EscalationTicket,
        MarketInsight,
        CallSessionLog,
        PurchaseHistory,
        DistributorInventory,
        RetailerPreference,
        CallScenario,
        Retailer,
        Product,
    ):
        db.execute(delete(model))
    db.flush()

    # 1. Retailers
    retailers = [
        Retailer(
            retailer_id=str(r["Retailer_ID"]).strip(),
            retailer_name=str(r["Retailer_Name"]).strip(),
            city=str(r["City"]).strip(),
            state=str(r["State"]).strip(),
            preferred_language=str(r["Preferred_Language"]).strip(),
            outlet_type=str(r["Outlet_Type"]).strip(),
            retailer_segment=str(r["Retailer_Segment"]).strip(),
            distributor_id=str(r["Distributor_ID"]).strip(),
            synthetic_contact_id=str(r["Synthetic_Contact_ID"]).strip(),
            estimated_monthly_sales_inr=float(r["Estimated_Monthly_Sales_INR"]),
        )
        for r in sheets["Retailer_Master"]
    ]
    db.add_all(retailers)

    # 2. Products
    products = [
        Product(
            sku_id=str(p["SKU_ID"]).strip(),
            brand=str(p["Brand"]).strip(),
            product_name=str(p["Product_Name"]).strip(),
            pack_size=str(p["Pack_Size"]).strip(),
            category=str(p["Category"]).strip(),
            mrp_inr=float(p["MRP_INR"]),
            distributor_billing_price_inr=float(p["Distributor_Billing_Price_INR"]),
            selling_unit=str(p["Selling_Unit"]).strip(),
            moq_units=int(p["MOQ_Units"]),
        )
        for p in sheets["Product_Master"]
    ]
    db.add_all(products)
    db.flush()

    # 3. Purchase History
    history = [
        PurchaseHistory(
            transaction_id=str(h["Transaction_ID"]).strip(),
            retailer_id=str(h["Retailer_ID"]).strip(),
            sku_id=str(h["SKU_ID"]).strip(),
            order_date=str(h["Order_Date"]).strip(),
            last_order_quantity_units=int(h["Last_Order_Quantity_Units"]),
            previous_order_quantity_units=int(h["Previous_Order_Quantity_Units"]),
            average_monthly_quantity_units=int(h["Average_Monthly_Quantity_Units"]),
            days_since_last_order=int(h["Days_Since_Last_Order"]),
        )
        for h in sheets["Purchase_History"]
    ]
    db.add_all(history)

    # 4. Distributor Inventory
    inventory = [
        DistributorInventory(
            distributor_id=str(inv["Distributor_ID"]).strip(),
            sku_id=str(inv["SKU_ID"]).strip(),
            available_stock_units=int(inv["Available_Stock_Units"]),
            stock_status=str(inv["Stock_Status"]).strip(),
            last_updated=str(inv["Last_Updated"]).strip(),
        )
        for inv in sheets["Distributor_Inventory"]
    ]
    db.add_all(inventory)

    # 5. Retailer Preferences
    preferences = [
        RetailerPreference(
            retailer_id=str(pref["Retailer_ID"]).strip(),
            preferred_calling_window=str(pref["Preferred_Calling_Window"]).strip(),
            preferred_language=str(pref["Preferred_Language"]).strip(),
            preferred_brands=str(pref["Preferred_Brands"]).strip(),
            purchase_frequency_days=int(pref["Purchase_Frequency_Days"]),
            typical_order_value_inr=float(pref["Typical_Order_Value_INR"]),
            cross_sell_opportunity=str(pref["Cross_Sell_Opportunity"]).strip(),
            do_not_call_flag=_as_bool(pref["Do_Not_Call_Flag"]),
        )
        for pref in sheets["Retailer_Preferences"]
    ]
    db.add_all(preferences)

    # 6. Call Scenarios
    scenarios = [
        CallScenario(
            scenario_id=str(sc["Scenario_ID"]).strip(),
            scenario_name=str(sc["Scenario_Name"]).strip(),
            retailer_statement_or_setup=str(sc["Retailer_Statement_or_Setup"]).strip(),
            expected_agent_behaviour=str(sc["Expected_Agent_Behaviour"]).strip(),
            pass_criteria=str(sc["Pass_Criteria"]).strip(),
        )
        for sc in sheets["Call_Scenarios"]
    ]
    db.add_all(scenarios)
    db.commit()

    return _build_report_from_db(db)


def _build_report_from_db(db: Session) -> EtlReport:
    retailers = db.scalars(select(Retailer)).all()
    name_counts: dict[str, int] = {}
    for r in retailers:
        name_counts[r.retailer_name] = name_counts.get(r.retailer_name, 0) + 1
    dup_names = sum(1 for c in name_counts.values() if c > 1)

    dnc_ids = sorted(
        db.scalars(
            select(RetailerPreference.retailer_id).where(
                RetailerPreference.do_not_call_flag.is_(True)
            )
        ).all()
    )
    oos_count = (
        db.scalar(
            select(func.count())
            .select_from(DistributorInventory)
            .where(DistributorInventory.available_stock_units <= 0)
        )
        or 0
    )

    report = EtlReport(
        retailers_loaded=len(retailers),
        products_loaded=db.scalar(select(func.count()).select_from(Product)) or 0,
        purchase_history_loaded=db.scalar(select(func.count()).select_from(PurchaseHistory)) or 0,
        inventory_loaded=db.scalar(select(func.count()).select_from(DistributorInventory)) or 0,
        preferences_loaded=db.scalar(select(func.count()).select_from(RetailerPreference)) or 0,
        scenarios_loaded=db.scalar(select(func.count()).select_from(CallScenario)) or 0,
        dnc_retailer_ids=dnc_ids,
        duplicate_retailer_names_count=dup_names,
        out_of_stock_pairs_count=oos_count,
        audit_notes=[
            f"DNC gate active for {len(dnc_ids)} retailers: {', '.join(dnc_ids)}",
            f"Detected {dup_names} duplicate retailer store names across different cities — identity verification requires ID + city.",
            f"Loaded {db.scalar(select(func.count()).select_from(DistributorInventory)) or 0} inventory rows (README states 100) and {db.scalar(select(func.count()).select_from(CallScenario)) or 0} scenarios (README states 20).",
        ],
    )
    return report
