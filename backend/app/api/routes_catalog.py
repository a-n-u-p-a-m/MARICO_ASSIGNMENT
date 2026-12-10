"""REST routes: 20 Marico SKUs & real-time distributor-level inventory snapshot."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.database import get_db
from app.db.models import DistributorInventory, Product

router = APIRouter(prefix="/api/catalog", tags=["Catalog & Inventory"])


@router.get("/products")
def list_products(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    products = db.scalars(select(Product).order_by(Product.sku_id)).all()
    return [
        {
            "sku_id": p.sku_id,
            "brand": p.brand,
            "product_name": p.product_name,
            "pack_size": p.pack_size,
            "category": p.category,
            "mrp_inr": p.mrp_inr,
            "distributor_billing_price_inr": p.distributor_billing_price_inr,
            "retailer_margin_pct": round((p.mrp_inr - p.distributor_billing_price_inr) / p.mrp_inr * 100, 1),
            "selling_unit": p.selling_unit,
            "moq_units": p.moq_units,
        }
        for p in products
    ]


@router.get("/inventory/{distributor_id}")
def get_distributor_inventory(distributor_id: str, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(DistributorInventory)
        .options(selectinload(DistributorInventory.product))
        .where(DistributorInventory.distributor_id == distributor_id.upper())
        .order_by(DistributorInventory.sku_id)
    ).all()
    return [
        {
            "distributor_id": inv.distributor_id,
            "sku_id": inv.sku_id,
            "brand": inv.product.brand if inv.product else "",
            "product_name": inv.product.product_name if inv.product else "",
            "pack_size": inv.product.pack_size if inv.product else "",
            "selling_unit": inv.product.selling_unit if inv.product else "",
            "distributor_billing_price_inr": inv.product.distributor_billing_price_inr if inv.product else 0,
            "available_stock_units": inv.available_stock_units,
            "stock_status": inv.stock_status,
            "last_updated": inv.last_updated,
        }
        for inv in rows
    ]
