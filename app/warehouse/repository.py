"""
Warehouse Ingestion & Analytical Query Repository (Star Schema Layer).
Rebuilt from scratch to delegate 100% of auditing, VAT checking, confidence scoring,
and split/duplicate detection to `app.intelligence.audit_engine.evaluate_invoice_audit`.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence

import pandas as pd
from sqlalchemy import create_engine, func
from sqlalchemy.engine import Engine as _SAEngine
from sqlalchemy.orm import Session, sessionmaker

from app.intelligence.audit_engine import evaluate_invoice_audit
from app.warehouse.models import Base, DimDate, DimVendor, FactInvoice, FactInvoiceLine


def _get(obj: Any, *names: str, default: Any = None) -> Any:
    if obj is None:
        return default
    for name in names:
        if isinstance(obj, dict):
            if name in obj and obj[name] is not None:
                return obj[name]
        else:
            val = getattr(obj, name, None)
            if val is not None:
                return val
    return default


def _float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None:
            return default
        num = float(val)
        return default if num != num else num
    except (TypeError, ValueError):
        return default


def _parse_date_safe(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, date):
        return val
    txt = str(val).strip()
    if not txt:
        return None
    part = txt.split()[0]
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(part[:10], fmt).date()
        except ValueError:
            continue
    m = re.match(r"^1([12]\d)[-/](\d{1,2})[-/](\d{4})$", part)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def _as_session(session_or_engine):
    if isinstance(session_or_engine, _SAEngine):
        session_local = sessionmaker(
            bind=session_or_engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        return session_local(), True
    return session_or_engine, False


def _get_or_create_vendor(
    session: Session,
    vendor_name: str,
    tax_id: Optional[str],
    bank_account: Optional[str],
) -> DimVendor:
    clean_name = (vendor_name or "Unknown Vendor").strip()
    norm_key = clean_name.lower()
    vendor = session.query(DimVendor).filter(func.lower(DimVendor.canonical_name) == norm_key).first()
    if vendor is None:
        vendor = DimVendor(
            canonical_name=clean_name,
            tax_identifier=tax_id,
        )
        if bank_account and hasattr(DimVendor, "bank_account"):
            vendor.bank_account = bank_account
        session.add(vendor)
        session.flush()
    else:
        if tax_id and not getattr(vendor, "tax_identifier", None):
            vendor.tax_identifier = tax_id
        if (
            bank_account
            and hasattr(DimVendor, "bank_account")
            and not getattr(vendor, "bank_account", None)
        ):
            vendor.bank_account = bank_account
    return vendor


def _get_or_create_date(session: Session, dt: Optional[date]) -> Optional[DimDate]:
    if dt is None:
        return None
    date_key = int(dt.strftime("%Y%m%d"))
    dim_dt = session.query(DimDate).filter(DimDate.date_key == date_key).first()
    if dim_dt is None:
        dim_dt = DimDate(
            date_key=date_key,
            full_date=dt,
            year=dt.year,
            month=dt.month,
            day=dt.day,
            quarter=(dt.month - 1) // 3 + 1,
        )
        session.add(dim_dt)
        session.flush()
    return dim_dt


def is_duplicate_file_hash(session_or_engine, file_sha256: str) -> bool:
    if not file_sha256:
        return False
    sess, owned = _as_session(session_or_engine)
    try:
        return (
            sess.query(FactInvoice.invoice_key)
            .filter(FactInvoice.file_sha256 == file_sha256)
            .first()
            is not None
        )
    finally:
        if owned:
            sess.close()


def ingest_invoice_record(
    session: Session,
    invoice: Any,
    lines: Sequence[Any],
    file_sha256: Optional[str] = None,
    source_filename: str = "uploaded_invoice",
    price_spike_threshold_pct: float = 25.0,
    near_duplicate_days: int = 7,
    procurement_threshold: float = 100000.0,
    expected_vat_pct: Optional[float] = None,
    vat_tolerance_pct: float = 0.5,
    rule_weights: Optional[Dict[str, int]] = None,
    reference_po_items: Optional[Sequence[Any]] = None,
    po_reference_number: str = "PO-REF",
    po_vendor_name: str = "",
    plan_tier: Optional[str] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """
    Single clean ingestion & audit pipeline:
    1. Deduplicates by SHA-256 file hash.
    2. Loads vendor historical context (prior invoices & line item unit prices).
    3. Executes `evaluate_invoice_audit` as the sole decision maker.
    4. Persists DimVendor, DimDate, FactInvoice, and FactInvoiceLine into SQLite.
    """
    if file_sha256 and is_duplicate_file_hash(session, file_sha256):
        return {"status": "DUPLICATE_FILE", "file_sha256": file_sha256}

    vendor_name = str(_get(invoice, "vendor_name", default="Unknown Vendor") or "Unknown Vendor").strip()
    tax_id = str(_get(invoice, "tax_identifier", "vendor_nif", "tax_id", default="") or "").strip() or None
    bank_acc = str(_get(invoice, "bank_account", "vendor_bank_account", "iban", default="") or "").strip() or None
    inv_number = str(_get(invoice, "invoice_number", default="N/A") or "N/A").strip()
    currency = str(_get(invoice, "currency", default="SAR") or "SAR").strip()
    subtotal = _float(_get(invoice, "subtotal_amount", default=0.0))
    tax_amt = _float(_get(invoice, "tax_amount", default=0.0))
    discount_amt = _float(_get(invoice, "discount_amount", default=0.0))
    grand_total = _float(_get(invoice, "grand_total_amount", default=0.0))
    raw_dt = _get(invoice, "issue_date", "invoice_date", default=None)
    parsed_dt = _parse_date_safe(raw_dt)

    vendor = _get_or_create_vendor(session, vendor_name, tax_id, bank_acc)
    dim_date = _get_or_create_date(session, parsed_dt)

    prior_invoices = (
        session.query(FactInvoice)
        .filter(FactInvoice.vendor_key == vendor.vendor_key)
        .all()
    )
    recent_vendor_invoices: List[Dict[str, Any]] = []
    has_near_duplicate = False
    for p_inv in prior_invoices:
        p_amt = float(getattr(p_inv, "grand_total_amount", 0.0) or 0.0)
        p_dt = _parse_date_safe(getattr(p_inv, "invoice_date", None))
        recent_vendor_invoices.append(
            {
                "invoice_number": getattr(p_inv, "invoice_number", ""),
                "grand_total_amount": p_amt,
                "invoice_date": p_dt,
            }
        )
        if abs(p_amt - grand_total) <= 0.05 and grand_total > 0:
            if parsed_dt is None or p_dt is None or abs((parsed_dt - p_dt).days) <= near_duplicate_days:
                has_near_duplicate = True

    hist_prices: Dict[str, float] = {}
    if prior_invoices:
        prior_keys = [p.invoice_key for p in prior_invoices]
        prior_lines = (
            session.query(FactInvoiceLine)
            .filter(FactInvoiceLine.invoice_key.in_(prior_keys))
            .all()
        )
        grouped_prices: Dict[str, List[float]] = {}
        for pl in prior_lines:
            desc_k = str(getattr(pl, "description", "") or "").strip().lower()
            up_v = float(getattr(pl, "unit_price", 0.0) or 0.0)
            if desc_k and up_v > 0:
                grouped_prices.setdefault(desc_k, []).append(up_v)
        hist_prices = {k: sum(v) / len(v) for k, v in grouped_prices.items() if v}

    verdict = evaluate_invoice_audit(
        invoice=invoice,
        lines=lines,
        historical_avg_prices=hist_prices,
        recent_vendor_invoices=recent_vendor_invoices,
        known_vendor_nif=getattr(vendor, "tax_identifier", None),
        known_vendor_bank=getattr(vendor, "bank_account", None),
        price_spike_threshold_pct=price_spike_threshold_pct,
        near_duplicate_days=near_duplicate_days,
        procurement_threshold=procurement_threshold,
        expected_vat_pct=expected_vat_pct,
        vat_tolerance_pct=vat_tolerance_pct,
        reference_po_items=reference_po_items,
        po_reference_number=po_reference_number,
        po_vendor_name=po_vendor_name,
        has_near_duplicate=has_near_duplicate,
        rule_weights=rule_weights,
        plan_tier=plan_tier,
    )

    effective_hash = file_sha256 or hashlib.sha256(
        f"{vendor_name}|{inv_number}|{grand_total}|{source_filename}".encode("utf-8")
    ).hexdigest()

    inv_payload = {
        "vendor_key": vendor.vendor_key,
        "date_key": dim_date.date_key if dim_date else None,
        "invoice_number": inv_number,
        "invoice_date": dim_date,
        "currency": currency,
        "subtotal_amount": subtotal,
        "tax_amount": tax_amt,
        "discount_amount": discount_amt,
        "grand_total_amount": grand_total,
        "expected_grand_total": verdict.expected_grand_total,
        "expected_total": verdict.expected_grand_total,
        "discrepancy_amount": verdict.discrepancy_amount,
        "audit_status": verdict.audit_status,
        "risk_score": verdict.risk_score,
        "risk_level": verdict.risk_level,
        "summary_notes": verdict.summary_notes,
        "file_sha256": effective_hash,
        "source_filename": source_filename,
    }
    fact_inv = FactInvoice(**{k: v for k, v in inv_payload.items() if hasattr(FactInvoice, k)})
    session.add(fact_inv)
    session.flush()

    for line_item in verdict.lines:
        desc_val = line_item.item_description or line_item.description or f"Item {line_item.line_number}"
        norm_val = line_item.normalized_item or desc_val.strip().lower()
        line_payload = {
            "invoice_key": fact_inv.invoice_key,
            "line_number": line_item.line_number,
            "item_description": desc_val,
            "description": desc_val,
            "normalized_item": norm_val,
            "quantity": line_item.quantity,
            "unit_price": line_item.unit_price,
            "line_total": line_item.line_total,
            "expected_line_total": line_item.expected_line_total,
            "is_line_valid": line_item.is_line_valid,
            "historical_avg_price": line_item.historical_avg_price,
            "price_deviation_pct": line_item.price_deviation_pct,
            "is_price_anomaly": line_item.is_price_anomaly,
        }
        session.add(FactInvoiceLine(**{k: v for k, v in line_payload.items() if hasattr(FactInvoiceLine, k)}))

    session.commit()
    return {
        "status": "INGESTED",
        "invoice_key": fact_inv.invoice_key,
        "risk_level": verdict.risk_level,
        "risk_score": verdict.risk_score,
        "audit_status": verdict.audit_status,
        "risk_flags": verdict.risk_flags,
    }


def fetch_invoices_dataframe(session_or_engine) -> pd.DataFrame:
    """Return all ingested invoices joined with vendor names for dashboard & export."""
    sess, owned = _as_session(session_or_engine)
    try:
        rows = (
            sess.query(FactInvoice, DimVendor.canonical_name, DimVendor.tax_identifier)
            .outerjoin(DimVendor, FactInvoice.vendor_key == DimVendor.vendor_key)
            .order_by(FactInvoice.invoice_key.desc())
            .all()
        )
        records: List[Dict[str, Any]] = []
        for inv, v_name, v_nif in rows:
            notes_txt = str(getattr(inv, "summary_notes", "") or "")
            flags = list(dict.fromkeys(re.findall(r"\[([A-Z0-9_]+)\]", notes_txt)))
            records.append(
                {
                    "invoice_key": inv.invoice_key,
                    "invoice_number": inv.invoice_number,
                    "vendor_name": v_name or "Unknown",
                    "vendor_nif": v_nif or "",
                    "invoice_date": (inv.invoice_date.full_date.isoformat() if hasattr(inv.invoice_date, "full_date") and inv.invoice_date.full_date else str(inv.invoice_date or "")),
                    "source_filename": getattr(inv, "source_filename", "") or "",
                    "currency": inv.currency or "SAR",
                    "subtotal_amount": float(inv.subtotal_amount or 0.0),
                    "tax_amount": float(inv.tax_amount or 0.0),
                    "discount_amount": float(inv.discount_amount or 0.0),
                    "grand_total_amount": float(inv.grand_total_amount or 0.0),
                    "expected_grand_total": float(getattr(inv, "expected_grand_total", None) or getattr(inv, "expected_total", None) or 0.0),
                    "discrepancy_amount": float(inv.discrepancy_amount or 0.0),
                    "audit_status": getattr(inv, "audit_status", "PASSED") or "PASSED",
                    "risk_score": float(inv.risk_score or 0.0),
                    "risk_level": inv.risk_level or "LOW",
                    "risk_flags": ", ".join(flags) if flags else "—",
                    "review_status": getattr(inv, "review_status", "PENDING") or "PENDING",
                    "reviewer_note": getattr(inv, "reviewer_note", "") or "",
                    "summary_notes": notes_txt,
                }
            )
        return pd.DataFrame(records)
    finally:
        if owned:
            sess.close()


def fetch_invoice_lines_dataframe(session_or_engine, invoice_key: Optional[int] = None) -> pd.DataFrame:
    """Return line-level audit details for a specific invoice or all invoices."""
    sess, owned = _as_session(session_or_engine)
    try:
        q = sess.query(FactInvoiceLine)
        if invoice_key is not None:
            q = q.filter(FactInvoiceLine.invoice_key == int(invoice_key))
        rows = q.order_by(FactInvoiceLine.invoice_key.asc(), FactInvoiceLine.line_number.asc()).all()
        return pd.DataFrame(
            [
                {
                    "invoice_key": r.invoice_key,
                    "line_number": r.line_number,
                    "description": getattr(r, "item_description", None) or getattr(r, "description", ""),
                    "quantity": float(r.quantity or 0.0),
                    "unit_price": float(r.unit_price or 0.0),
                    "line_total": float(r.line_total or 0.0),
                    "expected_line_total": float(r.expected_line_total or 0.0),
                    "is_price_anomaly": bool(getattr(r, "is_price_anomaly", False)),
                }
                for r in rows
            ]
        )
    finally:
        if owned:
            sess.close()


def get_engine(db_url: str):
    connect_args = {"check_same_thread": False} if str(db_url).startswith("sqlite") else {}
    return create_engine(db_url, connect_args=connect_args, future=True)


def init_db(engine) -> None:
    Base.metadata.create_all(bind=engine)


def init_schema(engine) -> None:
    init_db(engine)


def get_session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_session(engine):
    session_local = get_session_factory(engine)
    return session_local()


def reset_warehouse(session_or_engine) -> None:
    sess, owned = _as_session(session_or_engine)
    try:
        sess.query(FactInvoiceLine).delete()
        sess.query(FactInvoice).delete()
        sess.query(DimVendor).delete()
        sess.query(DimDate).delete()
        sess.commit()
    finally:
        if owned:
            sess.close()


def clear_all_invoices(session_or_engine) -> None:
    reset_warehouse(session_or_engine)


def fetch_lines_for_invoice(session_or_engine, invoice_key: int) -> pd.DataFrame:
    return fetch_invoice_lines_dataframe(session_or_engine, invoice_key=invoice_key)


def fetch_vendor_spend_dataframe(session_or_engine) -> pd.DataFrame:
    df = fetch_invoices_dataframe(session_or_engine)
    if df.empty:
        return pd.DataFrame(columns=["vendor_name", "invoice_count", "total_spend", "high_risk_count"])
    return (
        df.groupby("vendor_name", as_index=False)
        .agg(
            invoice_count=("invoice_key", "count"),
            total_spend=("grand_total_amount", "sum"),
            high_risk_count=("risk_level", lambda s: int((s == "HIGH").sum())),
        )
        .sort_values(by="total_spend", ascending=False)
        .reset_index(drop=True)
    )


def fetch_dashboard_kpis(session_or_engine) -> Dict[str, Any]:
    df = fetch_invoices_dataframe(session_or_engine)
    if df.empty:
        return {
            "total_invoices": 0,
            "total_spend": 0.0,
            "high_risk_count": 0,
            "medium_risk_count": 0,
            "low_risk_count": 0,
            "total_discrepancy": 0.0,
        }
    return {
        "total_invoices": int(len(df)),
        "total_spend": float(df["grand_total_amount"].sum()),
        "high_risk_count": int((df["risk_level"] == "HIGH").sum()),
        "medium_risk_count": int((df["risk_level"] == "MEDIUM").sum()),
        "low_risk_count": int((df["risk_level"] == "LOW").sum()),
        "total_discrepancy": float(df["discrepancy_amount"].abs().sum()),
    }