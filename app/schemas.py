from __future__ import annotations
import re
from datetime import date, datetime
from typing import Any, Optional
from pydantic import BaseModel, Field, field_validator, model_validator

def _parse_or_heal_date(value: Any) -> Optional[date]:
    if value is None or isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    part = text.split()[0]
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

class ExtractedLineItem(BaseModel):
    line_number: int = Field(default=1)
    description: str = Field(default="")
    quantity: float = Field(default=0.0)
    unit_price: float = Field(default=0.0)
    line_total: float = Field(default=0.0)

class ExtractedInvoice(BaseModel):
    vendor_name: str = Field(default="Unknown Vendor")
    tax_identifier: Optional[str] = Field(default=None)
    commercial_register: Optional[str] = Field(default=None)
    bank_account: Optional[str] = Field(default=None)
    invoice_number: str = Field(default="N/A")
    issue_date: Optional[date] = Field(default=None)
    due_date: Optional[date] = Field(default=None)
    raw_invalid_issue_date: Optional[str] = Field(default=None)
    currency: str = Field(default="SAR")
    subtotal_amount: float = Field(default=0.0)
    tax_amount: float = Field(default=0.0)
    discount_amount: float = Field(default=0.0)
    grand_total_amount: float = Field(default=0.0)
    notes: Optional[str] = Field(default=None)
    payment_terms: Optional[str] = Field(default=None)

    @model_validator(mode="before")
    @classmethod
    def _capture_raw_invalid_dates(cls, data: Any) -> Any:
        if isinstance(data, dict):
            raw_dt = data.get("issue_date") or data.get("invoice_date")
            if raw_dt is not None and not isinstance(raw_dt, date):
                text = str(raw_dt).strip()
                if text and _parse_or_heal_date(text) is None:
                    data = dict(data)
                    data["raw_invalid_issue_date"] = text
        return data

    @field_validator("issue_date", "due_date", mode="before")
    @classmethod
    def _parse_lenient_date(cls, value: Any) -> Optional[date]:
        return _parse_or_heal_date(value)
