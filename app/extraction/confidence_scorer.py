from __future__ import annotations
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence
from pydantic import BaseModel, Field

DEFAULT_CONFIDENCE_THRESHOLD: float = 85.0

class ExtractionConfidenceReport(BaseModel):
    confidence_score: float = Field(..., ge=0.0, le=100.0)
    threshold_pct: float = Field(default=DEFAULT_CONFIDENCE_THRESHOLD)
    needs_human_review: bool = Field(default=False)
    review_tag: str = Field(default="VERIFIED_EXTRACTION")
    missing_fields: List[str] = Field(default_factory=list)
    suspect_fields: List[str] = Field(default_factory=list)
    checks_breakdown: Dict[str, Any] = Field(default_factory=dict)
    arabic_summary: str = Field(default="")

def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        num = float(val)
        return None if num != num else num
    except (TypeError, ValueError):
        return None

def _is_valid_date_str(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, date):
        return True
    txt = str(val).strip()
    if not txt:
        return False
    part = txt.split()[0]
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            datetime.strptime(part[:10], fmt)
            return True
        except ValueError:
            continue
    return False

def _get_val(obj: Any, *names: str, default: Any = None) -> Any:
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

def evaluate_extraction_confidence(
    invoice: Any,
    lines: Sequence[Any],
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> ExtractionConfidenceReport:
    score = 0.0
    missing_fields: List[str] = []
    suspect_fields: List[str] = []
    breakdown: Dict[str, Any] = {}

    inv_number = str(_get_val(invoice, "invoice_number", default="") or "").strip()
    raw_date = _get_val(invoice, "issue_date", "invoice_date", default=None)
    vendor_name = str(_get_val(invoice, "vendor_name", default="") or "").strip()
    vendor_nif = str(
        _get_val(invoice, "vendor_nif", "tax_identifier", "tax_id", "vat_number", default="") or ""
    ).strip()
    currency = str(_get_val(invoice, "currency", default="") or "").strip()
    subtotal = _safe_float(_get_val(invoice, "subtotal_amount", default=None))
    grand_total = _safe_float(_get_val(invoice, "grand_total_amount", default=None))

    if inv_number and inv_number.lower() not in {"n/a", "none", "null", "unknown", "-"}:
        score += 12.0
    else:
        missing_fields.append("رقم الفاتورة (invoice_number)")

    if raw_date is not None and str(raw_date).strip():
        score += 12.0
    else:
        missing_fields.append("تاريخ الإصدار (issue_date)")

    if vendor_name and vendor_name.lower() not in {"n/a", "none", "null", "unknown", "-"}:
        score += 12.0
    else:
        missing_fields.append("اسم المورّد (vendor_name)")

    if vendor_nif and vendor_nif.lower() not in {"n/a", "none", "null", "unknown", "-"}:
        score += 12.0
    else:
        missing_fields.append("الرقم الضريبي للمورّد (vendor_nif)")

    if grand_total is not None and grand_total > 0.0:
        score += 12.0
    else:
        missing_fields.append("المبلغ الإجمالي (grand_total_amount)")

    if _is_valid_date_str(raw_date):
        score += 7.0
    elif raw_date is not None and str(raw_date).strip():
        suspect_fields.append(f"صيغة تاريخ الإصدار غير قياسية ('{raw_date}')")

    if vendor_nif:
        cleaned_nif = re.sub(r"\s+", "", vendor_nif)
        if re.fullmatch(r"[A-Za-z0-9]{10,20}", cleaned_nif):
            score += 7.0
        else:
            suspect_fields.append(f"صيغة الرقم الضريبي مشكوك فيها ('{vendor_nif}')")

    if re.fullmatch(r"[A-Za-z]{3}", currency) and grand_total is not None and grand_total > 0:
        score += 6.0

    if lines:
        computed_lines_sum = 0.0
        computed_qp_sum = 0.0
        for line in lines:
            q = _safe_float(_get_val(line, "quantity", "qty", default=0.0)) or 0.0
            p = _safe_float(_get_val(line, "unit_price", "price", default=0.0)) or 0.0
            qp = round(q * p, 2)
            l_tot = _safe_float(_get_val(line, "line_total", "net_amount", "amount", "total", default=None))
            if l_tot is None or (l_tot == 0.0 and qp > 0.0):
                l_tot = qp
            computed_lines_sum += l_tot
            computed_qp_sum += qp

        if subtotal is not None and subtotal > 0:
            diff_sub = abs(round(computed_lines_sum - subtotal, 2))
            diff_qp = abs(round(computed_qp_sum - subtotal, 2))
            diff_gt = abs(round(computed_lines_sum - grand_total, 2)) if (grand_total and grand_total > 0) else diff_sub
            tol = max(0.05, subtotal * 0.005)
            if diff_sub <= tol or diff_qp <= tol or (diff_qp <= tol and diff_gt <= tol):
                score += 20.0
            else:
                suspect_fields.append(
                    f"مجموع البنود ({computed_qp_sum:,.2f}) لا يطابق الإجمالي قبل الضريبة ({subtotal:,.2f})"
                )
        elif grand_total is not None and grand_total > 0:
            score += 14.0
    elif subtotal is not None and subtotal > 0:
        score += 10.0

    final_score = round(min(100.0, max(0.0, score)), 1)
    needs_review = final_score < float(confidence_threshold)
    review_tag = "NEEDS_HUMAN_REVIEW" if needs_review else "VERIFIED_EXTRACTION"
    details_txt = " | ".join(
        ([f"حقول ناقصة: {'، '.join(missing_fields)}"] if missing_fields else [])
        + ([f"حقول مشكوك فيها: {'، '.join(suspect_fields)}"] if suspect_fields else [])
    )
    arabic_summary = (
        f"[NEEDS_HUMAN_REVIEW] درجة ثقة الاستخراج {final_score:.1f}% (أقل من الحد المعتمد {confidence_threshold:g}%) — {details_txt}."
        if needs_review
        else f"درجة ثقة الاستخراج {final_score:.1f}% — البيانات المستخرجة مكتملة ومتطابقة."
    )
    return ExtractionConfidenceReport(
        confidence_score=final_score,
        threshold_pct=float(confidence_threshold),
        needs_human_review=needs_review,
        review_tag=review_tag,
        missing_fields=missing_fields,
        suspect_fields=suspect_fields,
        checks_breakdown=breakdown,
        arabic_summary=arabic_summary,
    )
