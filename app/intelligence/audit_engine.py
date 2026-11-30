"""
Unified Deterministic Invoice Auditing & Risk Scoring Engine (Clean Architecture v2).
Single source of truth for:
1. Pre-audit normalization (multi-format dates, tax-inclusive line_total reconciliation).
2. Extraction confidence verification (zero false positives on clean invoices).
3. Deterministic arithmetic & VAT rate verification (VAT_RATE_DEVIATION -> HIGH).
4. Causal Split-Invoice & Near-Duplicate detection (flags the splitting/follow-up
   invoice rather than penalizing the original clean baseline invoice).
5. Vendor behavioral profiling, 2-Way PO matching, and structured Arabic audit alerts.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence

from pydantic import BaseModel, Field

from app.extraction.confidence_scorer import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    ExtractionConfidenceReport,
    evaluate_extraction_confidence,
)
from app.intelligence.po_matcher import (
    POMatchingReport,
    ReferenceLineItem,
    match_invoice_against_po,
)
from app.security.plan_entitlements import (
    enforce_po_matching_entitlement,
    enforce_vendor_profiling_entitlement,
    get_plan_policy,
)

DEFAULT_RULE_WEIGHTS: Dict[str, int] = {
    "ARITHMETIC_MISMATCH": 45,
    "VAT_RATE_DEVIATION": 40,
    "PRICE_SPIKE": 30,
    "NEAR_DUPLICATE_INVOICE": 30,
    "SPLIT_INVOICE_PATTERN": 35,
    "HIGH_RISK_RED_FLAGS": 25,
    "THIRD_PARTY_OR_OFFSHORE_PAYEE": 35,
    "ROUND_HIGH_VALUE_TOTAL": 15,
    "NIF_MISMATCH": 30,
    "INVALID_NIF_FORMAT": 20,
    "BANK_ACCOUNT_CHANGED": 35,
    "NON_POSITIVE_GRAND_TOTAL": 40,
    "FUTURE_ISSUE_DATE": 35,
    "LOW_EXTRACTION_CONFIDENCE": 20,
    "PO_PRICE_MISMATCH": 35,
    "PO_QTY_EXCEEDED": 35,
    "UNAPPROVED_ITEM": 30,
    "VENDOR_VOLUME_SPIKE": 35,
}

RULE_ARABIC_NAMES: Dict[str, str] = {
    "ARITHMETIC_MISMATCH": "فرق في المطابقة الحسابية",
    "VAT_RATE_DEVIATION": "اختلاف نسبة ضريبة القيمة المضافة عن النسبة القياسية",
    "PRICE_SPIKE": "ارتفاع غير معتاد في سعر الوحدة",
    "NEAR_DUPLICATE_INVOICE": "اشتباه تكرار فاتورة لنفس المورّد",
    "SPLIT_INVOICE_PATTERN": "اشتباه تجزئة الفواتير / أمر الشراء لتجاوز سقف الاعتماد",
    "HIGH_RISK_RED_FLAGS": "مؤشرات رقابية تستوجب التحقق المستندي",
    "THIRD_PARTY_OR_OFFSHORE_PAYEE": "تحويل الدفع لطرف ثالث أو حساب خارجي",
    "ROUND_HIGH_VALUE_TOTAL": "مبلغ إجمالي مرتفع ومقرّب بالكامل",
    "NIF_MISMATCH": "اختلاف الرقم الضريبي عن سجل المورّد",
    "INVALID_NIF_FORMAT": "صيغة الرقم الضريبي غير مكتملة أو غير صحيحة",
    "BANK_ACCOUNT_CHANGED": "تغيير بيانات الحساب البنكي للمورّد",
    "NON_POSITIVE_GRAND_TOTAL": "فاتورة بإجمالي صفري أو سالب",
    "FUTURE_ISSUE_DATE": "تاريخ إصدار غير واقعي (مستقبلي)",
    "LOW_EXTRACTION_CONFIDENCE": "انخفاض ثقة القراءة الآلية (NEEDS_HUMAN_REVIEW)",
    "PO_PRICE_MISMATCH": "تجاوز سعر الوحدة لأمر الشراء / عرض السعر",
    "PO_QTY_EXCEEDED": "تجاوز الكمية المفوترة لأمر الشراء",
    "UNAPPROVED_ITEM": "بند غير مدرج في أمر الشراء / عرض السعر",
    "VENDOR_VOLUME_SPIKE": "قفزة غير معتادة في قيمة فاتورة المورّد التاريخية",
}


class StructuredAuditAlert(BaseModel):
    rule_code: str
    severity: str = Field(default="MEDIUM")  # LOW | MEDIUM | HIGH
    weight_applied: int = Field(default=0)
    rule_triggered: str
    evidence_comparison: str
    recommended_action: str


class AuditedLineItem(BaseModel):
    line_number: int = 1
    item_description: str = ""
    description: str = ""
    normalized_item: str = ""
    quantity: float = 0.0
    unit_price: float = 0.0
    line_total: float = 0.0
    expected_line_total: float = 0.0
    historical_avg_price: Optional[float] = None
    price_deviation_pct: Optional[float] = None
    is_price_anomaly: bool = False
    is_line_valid: bool = True


class AuditResult(BaseModel):
    expected_grand_total: float
    expected_total: float = 0.0
    discrepancy_amount: float
    risk_score: float
    risk_level: str
    audit_status: str = "PASSED"
    risk_flags: List[str] = Field(default_factory=list)
    lines: List[AuditedLineItem] = Field(default_factory=list)
    extraction_confidence_score: float = 100.0
    needs_human_review: bool = False
    extraction_review_tag: str = "VERIFIED_EXTRACTION"
    extraction_report: Optional[ExtractionConfidenceReport] = None
    po_matching_report: Optional[POMatchingReport] = None
    alerts: List[StructuredAuditAlert] = Field(default_factory=list)
    summary_notes: str = ""


IntelligenceVerdict = AuditResult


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


def _parse_date(val: Any) -> Optional[date]:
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
    return None


def _alert(
    rule_code: str,
    severity: str,
    weight_applied: int,
    evidence_comparison: str,
    recommended_action: str,
) -> StructuredAuditAlert:
    return StructuredAuditAlert(
        rule_code=rule_code,
        severity=severity,
        weight_applied=weight_applied,
        rule_triggered=RULE_ARABIC_NAMES.get(rule_code, rule_code),
        evidence_comparison=evidence_comparison,
        recommended_action=recommended_action,
    )


def _has_explicit_split_markers(invoice: Any, lines: Sequence[Any]) -> bool:
    """
    Detect explicit invoice-splitting / secondary-batch indicators in invoice number,
    notes, payment terms, or line descriptions (e.g., '-B', 'دفعة (2/2)', 'تجزئة').
    """
    inv_num = str(_get(invoice, "invoice_number", default="") or "").strip().upper()
    if re.search(r"[-/](B|2|PART2|SPLIT)$", inv_num):
        return True
    blob = " ".join(
        [
            inv_num,
            str(_get(invoice, "notes", default="") or ""),
            str(_get(invoice, "payment_terms", default="") or ""),
            *(str(_get(l, "description", "item_description", default="") or "") for l in lines),
        ]
    ).lower()
    markers = (
        "تجزئة",
        "مجزأة",
        "فوترة جزئية",
        "إعادة فوترة",
        "دفعة (2",
        "دفعة 2",
        "(2/2)",
        "split invoice",
        "partial billing",
    )
    return any(m in blob for m in markers)


def evaluate_invoice_audit(
    invoice: Any,
    lines: Sequence[Any],
    historical_avg_prices: Optional[Dict[str, float]] = None,
    recent_vendor_invoices: Optional[Sequence[Dict[str, Any]]] = None,
    known_vendor_nif: Optional[str] = None,
    known_vendor_bank: Optional[str] = None,
    price_spike_threshold_pct: float = 25.0,
    near_duplicate_days: int = 7,
    procurement_threshold: float = 100000.0,
    expected_vat_pct: Optional[float] = None,
    vat_tolerance_pct: float = 0.5,
    extraction_confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    reference_po_items: Optional[Sequence[ReferenceLineItem]] = None,
    po_reference_number: str = "PO-REF",
    po_vendor_name: str = "",
    vendor_historical_avg_invoice: Optional[float] = None,
    vendor_historical_invoice_count: int = 0,
    vendor_volume_spike_multiplier: float = 2.5,
    has_near_duplicate: bool = False,
    split_invoice_candidates: Optional[Sequence[Dict[str, Any]]] = None,
    rule_weights: Optional[Dict[str, int]] = None,
    plan_tier: Optional[str] = None,
) -> AuditResult:
    """
    Clean, deterministic single-pass audit engine.
    Produces accurate risk_level, audit_status, risk_flags, and structured alerts.
    """
    policy = get_plan_policy(plan_tier) if plan_tier else None
    if policy is not None and not policy.allow_custom_rule_weights:
        weights = dict(DEFAULT_RULE_WEIGHTS)
    else:
        weights = {**DEFAULT_RULE_WEIGHTS, **(rule_weights or {})}

    hist_prices = {str(k).strip().lower(): float(v) for k, v in (historical_avg_prices or {}).items() if v}
    recent_invs = list(recent_vendor_invoices or [])
    split_cands = list(split_invoice_candidates or [])

    currency = str(_get(invoice, "currency", default="SAR") or "SAR").strip()
    inv_number = str(_get(invoice, "invoice_number", default="") or "").strip()
    subtotal = _float(_get(invoice, "subtotal_amount", default=0.0))
    tax_amount = _float(_get(invoice, "tax_amount", default=0.0))
    discount_amount = _float(_get(invoice, "discount_amount", default=0.0))
    grand_total = _float(_get(invoice, "grand_total_amount", default=0.0))
    vendor_nif = str(_get(invoice, "vendor_nif", "tax_identifier", "tax_id", default="") or "").strip()
    vendor_bank = str(_get(invoice, "vendor_bank_account", "bank_account", "iban", default="") or "").strip()
    raw_issue_date = _get(invoice, "issue_date", "invoice_date", default=None)
    raw_invalid_dt = str(_get(invoice, "raw_invalid_issue_date", default="") or "").strip()
    issue_dt = _parse_date(raw_issue_date)

    # ------------------------------------------------------------------
    # Step 1: Normalize Line Items (reconcile tax-inclusive PDF extractions)
    # ------------------------------------------------------------------
    normalized_lines: List[Dict[str, Any]] = []
    for idx, raw_l in enumerate(lines, start=1):
        desc = str(_get(raw_l, "description", "item_description", default="") or "").strip()
        qty = _float(_get(raw_l, "quantity", default=0.0))
        price = _float(_get(raw_l, "unit_price", default=0.0))
        lt = _float(_get(raw_l, "line_total", default=qty * price))
        normalized_lines.append(
            {
                "line_number": idx,
                "description": desc,
                "quantity": qty,
                "unit_price": price,
                "line_total": lt,
                "expected_line_total": round(qty * price, 2),
            }
        )

    if normalized_lines and subtotal > 0:
        sum_qp = round(sum(x["expected_line_total"] for x in normalized_lines), 2)
        sum_lt = round(sum(x["line_total"] for x in normalized_lines), 2)
        # If Gemini extracted gross (tax-inclusive) line_total while qty*price == subtotal:
        if abs(sum_qp - subtotal) <= 0.05 and abs(sum_lt - grand_total) <= 0.05 and abs(sum_lt - subtotal) > 0.05:
            for x in normalized_lines:
                x["line_total"] = x["expected_line_total"]

    total_score = 0.0
    alerts: List[StructuredAuditAlert] = []

    # ------------------------------------------------------------------
    # Step 2: Extraction Confidence Check (using normalized lines)
    # ------------------------------------------------------------------
    confidence_report = evaluate_extraction_confidence(
        invoice=invoice,
        lines=normalized_lines,
        confidence_threshold=extraction_confidence_threshold,
    )
    w_conf = int(weights.get("LOW_EXTRACTION_CONFIDENCE", 0))
    if w_conf > 0 and confidence_report.needs_human_review:
        total_score += w_conf
        alerts.append(
            _alert(
                rule_code="LOW_EXTRACTION_CONFIDENCE",
                severity="MEDIUM",
                weight_applied=w_conf,
                evidence_comparison=(
                    f"درجة ثقة القراءة الآلية: {confidence_report.confidence_score:.1f}% "
                    f"(الحد الأدنى المعتمد: {confidence_report.threshold_pct:g}%)"
                ),
                recommended_action="مراجعة المستند الأصلي يدوياً للتحقق من الحقول الناقصة أو غير القياسية.",
            )
        )

    # ------------------------------------------------------------------
    # Step 3: Non-Positive Total & Malformed / Future Issue Date
    # ------------------------------------------------------------------
    w_non_pos = int(weights.get("NON_POSITIVE_GRAND_TOTAL", 0))
    if w_non_pos > 0 and grand_total <= 0.0:
        total_score += w_non_pos
        alerts.append(
            _alert(
                rule_code="NON_POSITIVE_GRAND_TOTAL",
                severity="HIGH",
                weight_applied=w_non_pos,
                evidence_comparison=f"المبلغ الإجمالي المسجّل: {grand_total:,.2f} {currency}",
                recommended_action="رفض الفاتورة ذات الإجمالي الصفري أو السالب.",
            )
        )

    w_future_dt = int(weights.get("FUTURE_ISSUE_DATE", 0))
    if w_future_dt > 0 and raw_invalid_dt:
        total_score += w_future_dt
        alerts.append(
            _alert(
                rule_code="FUTURE_ISSUE_DATE",
                severity="HIGH",
                weight_applied=w_future_dt,
                evidence_comparison=f"تاريخ الإصدار الخام في المستند غير صالح تقويمياً: '{raw_invalid_dt}'",
                recommended_action="تجميد الفاتورة وطلب نسخة ضريبية صحيحة ومعتمدة من المورّد.",
            )
        )

    # ------------------------------------------------------------------
    # Step 4: Deterministic Line-by-Line Math & Price Spike Check
    # ------------------------------------------------------------------
    audited_lines: List[AuditedLineItem] = []
    lines_math_discrepancy = 0.0
    w_spike = int(weights.get("PRICE_SPIKE", 0))
    spike_alerts_added = 0

    for item in normalized_lines:
        qty = item["quantity"]
        price = item["unit_price"]
        lt = item["line_total"]
        exp_lt = item["expected_line_total"]
        line_diff = abs(round(lt - exp_lt, 2))
        is_valid = line_diff <= 0.05
        if not is_valid:
            lines_math_discrepancy += line_diff

        norm_desc = item["description"].lower()
        hist_avg = hist_prices.get(norm_desc)
        dev_pct: Optional[float] = None
        is_anomaly = False
        if hist_avg and hist_avg > 0 and price > 0:
            dev_pct = round(((price - hist_avg) / hist_avg) * 100.0, 2)
            if dev_pct > price_spike_threshold_pct:
                is_anomaly = True
                if w_spike > 0 and spike_alerts_added == 0:
                    total_score += w_spike
                    spike_alerts_added += 1
                    alerts.append(
                        _alert(
                            rule_code="PRICE_SPIKE",
                            severity="HIGH",
                            weight_applied=w_spike,
                            evidence_comparison=(
                                f"البند '{item['description']}': السعر المفوتر {price:,.2f} {currency} "
                                f"مقابل المتوسط التاريخي {hist_avg:,.2f} {currency} (+{dev_pct:.1f}%)"
                            ),
                            recommended_action="مراجعة قائمة الأسعار التعاقدية قبل اعتماد الصرف.",
                        )
                    )

        audited_lines.append(
            AuditedLineItem(
                line_number=item["line_number"],
                item_description=item["description"],
                description=item["description"],
                normalized_item=norm_desc,
                quantity=qty,
                unit_price=price,
                line_total=lt,
                expected_line_total=exp_lt,
                historical_avg_price=hist_avg,
                price_deviation_pct=dev_pct,
                is_price_anomaly=is_anomaly,
                is_line_valid=is_valid,
            )
        )

    computed_subtotal = round(sum(x["expected_line_total"] for x in normalized_lines), 2) if normalized_lines else subtotal
    effective_subtotal = subtotal if subtotal > 0 else computed_subtotal
    subtotal_diff = abs(round(computed_subtotal - effective_subtotal, 2)) if normalized_lines else 0.0
    expected_grand_total = round(effective_subtotal - discount_amount + tax_amount, 2)
    grand_total_diff = abs(round(grand_total - expected_grand_total, 2))
    discrepancy_amount = round(max(lines_math_discrepancy, subtotal_diff, grand_total_diff), 2)

    w_math = int(weights.get("ARITHMETIC_MISMATCH", 0))
    if w_math > 0 and discrepancy_amount > 0.05:
        total_score += w_math
        alerts.append(
            _alert(
                rule_code="ARITHMETIC_MISMATCH",
                severity="HIGH",
                weight_applied=w_math,
                evidence_comparison=(
                    f"الإجمالي المسجّل في الفاتورة: {grand_total:,.2f} {currency} مقابل "
                    f"الإجمالي المحسوب: {expected_grand_total:,.2f} {currency} (فرق {discrepancy_amount:,.2f} {currency})"
                ),
                recommended_action="إعادة الفاتورة للمورّد لتصحيح الخطأ الحسابي قبل الصرف.",
            )
        )

    # ------------------------------------------------------------------
    # Step 5: VAT Rate Deviation Check (e.g., 5% mixed rate vs 15% standard)
    # ------------------------------------------------------------------
    w_vat = int(weights.get("VAT_RATE_DEVIATION", 0))
    std_vat = expected_vat_pct if expected_vat_pct is not None else (15.0 if currency == "SAR" else 0.0)
    if w_vat > 0 and std_vat > 0 and effective_subtotal > 0 and tax_amount > 0:
        actual_vat_pct = round((tax_amount / effective_subtotal) * 100.0, 2)
        if abs(actual_vat_pct - std_vat) > vat_tolerance_pct:
            expected_tax = round(effective_subtotal * (std_vat / 100.0), 2)
            total_score += w_vat
            alerts.append(
                _alert(
                    rule_code="VAT_RATE_DEVIATION",
                    severity="HIGH",
                    weight_applied=w_vat,
                    evidence_comparison=(
                        f"نسبة ضريبة القيمة المضافة الفعلية ({actual_vat_pct:.2f}% بمبلغ {tax_amount:,.2f} {currency}) "
                        f"تختلف عن النسبة القياسية المعتمدة ({std_vat:g}% المتوقعة {expected_tax:,.2f} {currency})"
                    ),
                    recommended_action="إيقاف الصرف ومطالبة المورّد بتصحيح نسبة الضريبة وفق نظام ضريبة القيمة المضافة.",
                )
            )

    # ------------------------------------------------------------------
    # Step 6: Near-Duplicate & Causal Split-Invoice Detection
    # ------------------------------------------------------------------
    w_dup = int(weights.get("NEAR_DUPLICATE_INVOICE", 0))
    if w_dup > 0 and has_near_duplicate:
        total_score += w_dup
        alerts.append(
            _alert(
                rule_code="NEAR_DUPLICATE_INVOICE",
                severity="HIGH",
                weight_applied=w_dup,
                evidence_comparison=f"تطابق المورّد والمبلغ ({grand_total:,.2f} {currency}) خلال نافذة {near_duplicate_days} أيام",
                recommended_action="التحقق من عدم ازدواجية القيد أو تكرار الصرف لنفس التوريد.",
            )
        )

    w_split = int(weights.get("SPLIT_INVOICE_PATTERN", 0))
    effective_split_invs = split_cands if split_cands else recent_invs
    has_split_marker = _has_explicit_split_markers(invoice, normalized_lines)

    if w_split > 0 and 0 < grand_total < procurement_threshold:
        window_sum = grand_total
        same_day_sum = grand_total
        matched_nums: List[str] = []
        same_day_nums: List[str] = []

        for idx_prev, prev in enumerate(effective_split_invs, start=1):
            if isinstance(prev, (int, float)):
                prev_amt = _float(prev)
                prev_dt = None
                prev_num = f"PREV-{idx_prev}"
            else:
                prev_amt = _float(_get(prev, "grand_total_amount", default=0.0))
                prev_dt = _parse_date(_get(prev, "invoice_date", default=None))
                prev_num = str(_get(prev, "invoice_number", default=f"PREV-{idx_prev}"))
            if issue_dt and prev_dt and abs((issue_dt - prev_dt).days) > near_duplicate_days:
                continue
            if 0 < prev_amt < procurement_threshold:
                window_sum += prev_amt
                matched_nums.append(prev_num)
                if issue_dt and prev_dt and issue_dt == prev_dt:
                    same_day_sum += prev_amt
                    same_day_nums.append(prev_num)

        # Causal rule: flag ONLY if this invoice has explicit split/batch-2 markers OR is a subsequent same-day/window invoice pushing total near/over limit
        cumulative_breach = bool(matched_nums) and window_sum >= procurement_threshold
        same_day_near_limit = bool(same_day_nums) and same_day_sum >= (procurement_threshold * 0.75)

        if has_split_marker or cumulative_breach or same_day_near_limit:
            total_score += w_split
            count_invs = len(matched_nums) + 1
            alerts.append(
                _alert(
                    rule_code="SPLIT_INVOICE_PATTERN",
                    severity="HIGH",
                    weight_applied=w_split,
                    evidence_comparison=(
                        f"الفاتورة ({inv_number}): رصد نمط تجزئة/فوترة جزئية ({count_invs} فواتير بإجمالي "
                        f"{window_sum:,.2f} {currency} مقابل سقف الاعتماد {procurement_threshold:,.2f} {currency})"
                    ),
                    recommended_action="دمج الفواتير المجزأة وإحالتها لصاحب الصلاحية الأعلى للتحقق من عدم التحايل على سقف الاعتماد.",
                )
            )

    # ------------------------------------------------------------------
    # Step 7: NIF, Bank Change, Offshore/Red Flags, PO Matching, Vendor Spike
    # ------------------------------------------------------------------
    w_nif_fmt = int(weights.get("INVALID_NIF_FORMAT", 0))
    if w_nif_fmt > 0 and vendor_nif:
        cleaned_nif = re.sub(r"\s+", "", vendor_nif)
        if not re.fullmatch(r"[A-Za-z0-9]{10,20}", cleaned_nif):
            total_score += w_nif_fmt
            alerts.append(
                _alert(
                    rule_code="INVALID_NIF_FORMAT",
                    severity="MEDIUM",
                    weight_applied=w_nif_fmt,
                    evidence_comparison=f"الرقم الضريبي المسجّل: '{vendor_nif}' غير مطابق للصيغة النظامية",
                    recommended_action="طلب شهادة التسجيل الضريبي المحدّثة من المورّد.",
                )
            )

    w_nif_mis = int(weights.get("NIF_MISMATCH", 0))
    if w_nif_mis > 0 and vendor_nif and known_vendor_nif and vendor_nif != known_vendor_nif:
        total_score += w_nif_mis
        alerts.append(
            _alert(
                rule_code="NIF_MISMATCH",
                severity="HIGH",
                weight_applied=w_nif_mis,
                evidence_comparison=f"الرقم الضريبي ({vendor_nif}) يختلف عن المسجّل مسبقاً ({known_vendor_nif})",
                recommended_action="تجميد الصرف والتحقق من الهوية الضريبية للمورّد.",
            )
        )

    w_bank = int(weights.get("BANK_ACCOUNT_CHANGED", 0))
    if w_bank > 0 and vendor_bank and known_vendor_bank and vendor_bank != known_vendor_bank:
        total_score += w_bank
        alerts.append(
            _alert(
                rule_code="BANK_ACCOUNT_CHANGED",
                severity="HIGH",
                weight_applied=w_bank,
                evidence_comparison=f"الحساب البنكي ({vendor_bank}) يختلف عن الحساب المعتمد ({known_vendor_bank})",
                recommended_action="التحقق المباشر من الآيبان مع المورّد قبل التحويل.",
            )
        )

    po_report: Optional[POMatchingReport] = None
    if reference_po_items:
        if plan_tier is not None:
            enforce_po_matching_entitlement(plan_tier)
        po_report = match_invoice_against_po(
            invoice=invoice,
            invoice_lines=normalized_lines,
            po_items=reference_po_items,
            po_reference_number=po_reference_number,
            po_vendor_name=po_vendor_name,
        )
        for finding in po_report.findings:
            w_po = int(weights.get(finding.rule_code, 0))
            if w_po > 0:
                total_score += w_po
                alerts.append(
                    _alert(
                        rule_code=finding.rule_code,
                        severity=finding.severity,
                        weight_applied=w_po,
                        evidence_comparison=f"{finding.item_description}: {finding.variance_detail}",
                        recommended_action="مطابقة البند مع أمر الشراء المعتمد قبل الصرف.",
                    )
                )

    w_vol = int(weights.get("VENDOR_VOLUME_SPIKE", 0))
    if (
        w_vol > 0
        and vendor_historical_invoice_count >= 3
        and vendor_historical_avg_invoice is not None
        and vendor_historical_avg_invoice > 0
        and grand_total >= (vendor_historical_avg_invoice * vendor_volume_spike_multiplier)
    ):
        if plan_tier is not None:
            enforce_vendor_profiling_entitlement(plan_tier)
        multiple = grand_total / vendor_historical_avg_invoice
        total_score += w_vol
        alerts.append(
            _alert(
                rule_code="VENDOR_VOLUME_SPIKE",
                severity="HIGH",
                weight_applied=w_vol,
                evidence_comparison=(
                    f"قيمة الفاتورة ({grand_total:,.2f} {currency}) تبلغ {multiple:.1f}x "
                    f"من المتوسط التاريخي للمورّد ({vendor_historical_avg_invoice:,.2f} {currency})"
                ),
                recommended_action="طلب موافقة استثنائية ومراجعة محاضر الاستلام.",
            )
        )

    # ------------------------------------------------------------------
    # Step 8: Final Risk Level, Audit Status, Risk Flags & Arabic Summary
    # ------------------------------------------------------------------
    final_score = min(100.0, round(total_score, 2))
    if final_score >= 60.0 or any(a.severity == "HIGH" for a in alerts):
        risk_level = "HIGH"
    elif final_score >= 25.0 or alerts:
        risk_level = "MEDIUM"
    else:
        risk_level = "LOW"

    risk_flags = list(dict.fromkeys(a.rule_code for a in alerts))
    failed_codes = {"ARITHMETIC_MISMATCH", "VAT_RATE_DEVIATION", "NON_POSITIVE_GRAND_TOTAL"}
    audit_status = "FAILED" if any(c in failed_codes for c in risk_flags) else "PASSED"

    if alerts:
        summary_notes = " || ".join(
            f"[{a.rule_code}] {a.rule_triggered}: {a.evidence_comparison} -> الإجراء: {a.recommended_action}"
            for a in alerts
        )
    else:
        summary_notes = "اجتازت الفاتورة جميع فحوصات المطابقة الحسابية والضريبية والرقابية بنجاح."

    return AuditResult(
        expected_grand_total=expected_grand_total,
        expected_total=expected_grand_total,
        discrepancy_amount=discrepancy_amount,
        risk_score=final_score,
        risk_level=risk_level,
        audit_status=audit_status,
        risk_flags=risk_flags,
        lines=audited_lines,
        extraction_confidence_score=confidence_report.confidence_score,
        needs_human_review=confidence_report.needs_human_review,
        extraction_review_tag=confidence_report.review_tag,
        extraction_report=confidence_report,
        po_matching_report=po_report,
        alerts=alerts,
        summary_notes=summary_notes,
    )


def evaluate_invoice_intelligence(
    invoice: Any,
    lines: Sequence[Any],
    historical_avg_prices: Optional[Dict[str, float]] = None,
    historical_item_prices: Optional[Dict[str, float]] = None,
    recent_vendor_invoices: Optional[Sequence[Dict[str, Any]]] = None,
    has_near_duplicate: bool = False,
    split_invoice_candidates: Optional[Sequence[Dict[str, Any]]] = None,
    known_vendor_nif: Optional[str] = None,
    known_vendor_bank: Optional[str] = None,
    price_spike_threshold_pct: float = 25.0,
    near_duplicate_days: int = 7,
    procurement_threshold: float = 100000.0,
    expected_vat_pct: Optional[float] = None,
    vat_tolerance_pct: float = 0.5,
    rule_weights: Optional[Dict[str, int]] = None,
    plan_tier: Optional[str] = None,
    **kwargs: Any,
) -> AuditResult:
    merged_hist_prices = historical_avg_prices if historical_avg_prices is not None else historical_item_prices
    return evaluate_invoice_audit(
        invoice=invoice,
        lines=lines,
        historical_avg_prices=merged_hist_prices,
        recent_vendor_invoices=recent_vendor_invoices,
        has_near_duplicate=has_near_duplicate,
        split_invoice_candidates=split_invoice_candidates,
        known_vendor_nif=known_vendor_nif,
        known_vendor_bank=known_vendor_bank,
        price_spike_threshold_pct=price_spike_threshold_pct,
        near_duplicate_days=near_duplicate_days,
        procurement_threshold=procurement_threshold,
        expected_vat_pct=expected_vat_pct,
        vat_tolerance_pct=vat_tolerance_pct,
        rule_weights=rule_weights,
        plan_tier=plan_tier,
        **kwargs,
    )