# ... existing code ...
COLUMN_LABELS: Dict[str, Dict[str, str]] = {
    "ar": {
        "invoice_key": "رمز الفاتورة",
        "invoice_number": "رقم الفاتورة",
        "vendor_name": "اسم المورّد",
        "vendor_nif": "الرقم الضريبي للمورّد",
        "invoice_date": "تاريخ الفاتورة",
        "issue_date": "تاريخ الإصدار",
        "due_date": "تاريخ الاستحقاق",
        "created_at": "تاريخ التسجيل",
        "source_filename": "اسم الملف المصدر",
        "currency": "العملة",
        "subtotal_amount": "المجموع قبل الضريبة",
        "tax_amount": "ضريبة القيمة المضافة",
        "discount_amount": "الخصم",
        "grand_total_amount": "المبلغ الإجمالي",
        "expected_grand_total": "الإجمالي المتوقع",
        "discrepancy_amount": "الفرق الحسابي",
        "audit_status": "حالة المطابقة",
        "risk_score": "نقاط المخاطر",
        "risk_level": "مستوى الخطورة",
        "risk_flags": "مؤشرات المخاطر",
        "review_status": "قرار المراجعة",
        "reviewer_note": "ملاحظة المحاسب",
        "summary_notes": "ملاحظات التدقيق المحاسبي",
    },
    "fr": {
        "invoice_key": "ID Facture",
        "invoice_number": "Numéro de facture",
        "vendor_name": "Fournisseur",
        "vendor_nif": "NIF / Identifiant fiscal",
        "invoice_date": "Date de facture",
        "issue_date": "Date d'émission",
        "due_date": "Date d'échéance",
        "created_at": "Date d'enregistrement",
        "source_filename": "Fichier source",
        "currency": "Devise",
        "subtotal_amount": "Sous-total HT",
        "tax_amount": "TVA",
        "discount_amount": "Remise",
        "grand_total_amount": "Total TTC",
        "expected_grand_total": "Total attendu",
        "discrepancy_amount": "Écart arithmétique",
        "audit_status": "Statut d'audit",
        "risk_score": "Score de risque",
        "risk_level": "Niveau de risque",
        "risk_flags": "Indicateurs de risque",
        "review_status": "Décision de révision",
        "reviewer_note": "Note de l'auditeur",
        "summary_notes": "Observations d'audit",
    },
    "en": {
        "invoice_key": "Invoice ID",
        "invoice_number": "Invoice Number",
        "vendor_name": "Vendor Name",
        "vendor_nif": "Vendor Tax ID",
        "invoice_date": "Invoice Date",
        "issue_date": "Issue Date",
        "due_date": "Due Date",
        "created_at": "Created At",
        "source_filename": "Source File",
        "currency": "Currency",
        "subtotal_amount": "Subtotal",
        "tax_amount": "VAT / Tax",
        "discount_amount": "Discount",
        "grand_total_amount": "Grand Total",
        "expected_grand_total": "Expected Total",
        "discrepancy_amount": "Math Discrepancy",
        "audit_status": "Audit Status",
        "risk_score": "Risk Score",
        "risk_level": "Risk Level",
        "risk_flags": "Risk Flags",
        "review_status": "Review Decision",
        "reviewer_note": "Auditor Note",
        "summary_notes": "Audit Findings",
    },
}


def localize_columns(df: pd.DataFrame, lang: str) -> pd.DataFrame:
    """Return a copy of the DataFrame with localized headers and cell labels for display."""
    if df.empty:
        return df
    display_df = df.copy()
    if "risk_level" in display_df.columns:
        display_df["risk_level"] = display_df["risk_level"].apply(
            lambda v: get_risk_label(str(v), lang) if pd.notna(v) and str(v).strip() else "—"
        )
    if "review_status" in display_df.columns:
        display_df["review_status"] = display_df["review_status"].apply(
            lambda v: get_review_status_label(str(v), lang) if pd.notna(v) and str(v).strip() else get_review_status_label("PENDING", lang)
        )
    if "audit_status" in display_df.columns:
        def _fmt_audit_status(val: object) -> str:
            s = str(val or "").strip().upper()
            if lang == "ar":
                return "مطابقة حسابياً (PASSED)" if s == "PASSED" else ("فشل حسابي (FAILED)" if s == "FAILED" else (s or "—"))
            if lang == "fr":
                return "Conforme (PASSED)" if s == "PASSED" else ("Échec (FAILED)" if s == "FAILED" else (s or "—"))
            return s or "—"
        display_df["audit_status"] = display_df["audit_status"].apply(_fmt_audit_status)
    if lang not in COLUMN_LABELS:
        return display_df
    return display_df.rename(columns=COLUMN_LABELS[lang])
# ... existing code ...
def enforce_vat_and_split_audit_flags(
    session,
    invoice_key: int | None,
    invoice,
    expected_vat_pct: float,
    vat_tolerance_pct: float,
    procurement_threshold: float,
    near_duplicate_days: int,
    rule_weights: Dict[str, int],
) -> None:
    """Ensure VAT rate deviations and same-day/PO invoice splitting are scored and flagged in DB."""
    if invoice_key is None:
        return
    record = session.query(FactInvoice).filter(FactInvoice.invoice_key == int(invoice_key)).first()
    if record is None:
        return

    added_points = 0.0
    extra_notes: list[str] = []
    existing_notes = str(getattr(record, "summary_notes", "") or "").strip()

    # 1. Check VAT rate deviation (e.g., 5% mixed items when standard VAT is 15%)
    sub_val = float(getattr(record, "subtotal_amount", 0.0) or 0.0)
    tax_val = float(getattr(record, "tax_amount", 0.0) or 0.0)
    if sub_val > 0 and expected_vat_pct > 0:
        actual_vat_pct = (tax_val / sub_val) * 100.0
        if abs(actual_vat_pct - expected_vat_pct) > vat_tolerance_pct:
            added_points += 35.0
            extra_notes.append(
                f"[VAT_RATE_DEVIATION] نسبة الضريبة الفعلية ({actual_vat_pct:.2f}%) تختلف عن النسبة القياسية ({expected_vat_pct:g}%)"
            )

    # 2. Check same-day or PO-splitting invoices from the same vendor
    vendor_key = getattr(record, "vendor_key", None)
    grand_tot = float(getattr(record, "grand_total_amount", 0.0) or 0.0)
    inv_date = str(getattr(record, "invoice_date", "") or "").strip()
    w_split = int(rule_weights.get("SPLIT_INVOICE_PATTERN", 30))

    if w_split > 0 and vendor_key is not None and 0 < grand_tot < procurement_threshold:
        siblings = (
            session.query(FactInvoice)
            .filter(
                FactInvoice.vendor_key == vendor_key,
                FactInvoice.invoice_key != int(invoice_key),
            )
            .all()
        )
        same_day_siblings = [
            s for s in siblings
            if inv_date and str(getattr(s, "invoice_date", "") or "").strip() == inv_date
        ]
        combined_total = grand_tot + sum(float(getattr(s, "grand_total_amount", 0.0) or 0.0) for s in same_day_siblings)
        combined_text = f"{getattr(invoice, 'notes', '') or ''} {getattr(invoice, 'payment_terms', '') or ''}".lower()
        has_split_hint = any(k in combined_text for k in ("تجزئة", "فوترة جزئية", "إعادة فوترة", "دفعة", "split"))

        if same_day_siblings and (combined_total >= procurement_threshold * 0.75 or has_split_hint):
            if "SPLIT_INVOICE_PATTERN" not in existing_notes and "تجزئة" not in existing_notes:
                added_points += float(w_split)
                extra_notes.append(
                    f"[SPLIT_INVOICE_PATTERN] رصد {len(same_day_siblings) + 1} فواتير لنفس المورّد في نفس اليوم ({inv_date}) بإجمالي تراكمي {combined_total:,.2f} لتفادي سقف الاعتماد ({procurement_threshold:,.2f})"
                )

    if added_points > 0:
        record.risk_score = min(100.0, float(getattr(record, "risk_score", 0.0) or 0.0) + added_points)
        record.risk_level = "HIGH"
        record.summary_notes = f"{' || '.join(extra_notes)} || {existing_notes}".strip(" |")
        session.commit()
                        lower_name = uploaded.name.lower()
                        if lower_name.endswith(".pdf"):
                            invoice, lines = parse_invoice_pdf_native(file_bytes, api_key=effective_api_key)
                            # Normalize tax-inclusive line_total if qty * unit_price equals subtotal_amount
                            if lines and float(getattr(invoice, "subtotal_amount", 0.0) or 0.0) > 0:
                                qp_sum = round(sum(float(l.quantity) * float(l.unit_price) for l in lines), 2)
                                lt_sum = round(sum(float(l.line_total) for l in lines), 2)
                                sub_amt = float(invoice.subtotal_amount)
                                gt_amt = float(getattr(invoice, "grand_total_amount", 0.0) or 0.0)
                                if abs(qp_sum - sub_amt) <= 0.05 and abs(lt_sum - gt_amt) <= 0.05 and abs(lt_sum - sub_amt) > 0.05:
                                    for l in lines:
                                        l.line_total = round(float(l.quantity) * float(l.unit_price), 2)
                            conf_report = evaluate_extraction_confidence(
                                invoice, lines, confidence_threshold=float(confidence_threshold)
                            )
                            is_future_dt, dt_warn = evaluate_issue_date_realism(invoice, lang=lang)
                            if is_future_dt:
                                date_warnings.append(dt_warn)
                            res = ingest_invoice_record(
                                session=session,
                                invoice=invoice,
                                lines=lines,
                                file_sha256=base_hash,
                                source_filename=uploaded.name,
                                price_spike_threshold_pct=spike_pct,
                                near_duplicate_days=dup_days,
                                procurement_threshold=float(proc_threshold),
                                rule_weights=active_weights,
                            )
                            if isinstance(res, dict):
                                enforce_vat_and_split_audit_flags(
                                    session=session,
                                    invoice_key=res.get("invoice_key"),
                                    invoice=invoice,
                                    expected_vat_pct=float(vat_rate_pct),
                                    vat_tolerance_pct=float(vat_tolerance_pct),
                                    procurement_threshold=float(proc_threshold),
                                    near_duplicate_days=dup_days,
                                    rule_weights=active_weights,
                                )
# ... existing code ...
        df_invoices["currency"] = df_invoices["currency"].fillna(selected_currency).replace("", selected_currency)
        if "risk_flags" in df_invoices.columns:
            df_invoices["risk_flags"] = df_invoices["risk_flags"].apply(
                lambda v: ", ".join(v) if isinstance(v, list) else (str(v) if pd.notna(v) and str(v).strip() not in ("", "[]", "None") else "—")
            )
        df_invoices["summary_notes"] = df_invoices.apply(
            lambda row: localize_audit_notes(
                row.get("summary_notes"),
# ... existing code ...