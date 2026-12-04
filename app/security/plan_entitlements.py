"""
Centralized Subscription Plan & Feature Entitlements Engine (starter, pro, enterprise).
Binds each isolated session or named workspace to a subscription tier and enforces
limits and feature gates across both the Streamlit UI and backend layers without
altering session isolation or WORKSPACE_MASTER_KEY encryption settings.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Sequence

from pydantic import BaseModel, Field

VALID_PLANS = ("starter", "pro", "enterprise")
DEFAULT_PLAN = "enterprise"


class PlanEntitlementError(PermissionError):
    """Raised when an operation exceeds the workspace's active subscription plan."""

    def __init__(
        self,
        feature_code: str,
        current_plan: str,
        required_plan: str,
        message_ar: str,
        message_en: str = "",
        message_fr: str = "",
    ) -> None:
        self.feature_code = feature_code
        self.current_plan = current_plan
        self.required_plan = required_plan
        self.message_ar = message_ar
        self.message_en = message_en or message_ar
        self.message_fr = message_fr or message_ar
        super().__init__(message_ar)

    def get_localized_message(self, lang: str = "ar") -> str:
        if lang == "en":
            return self.message_en
        if lang == "fr":
            return self.message_fr
        return self.message_ar


class PlanPolicy(BaseModel):
    """Immutable capability & quota definition for a subscription tier."""

    tier: str
    display_name_ar: str
    display_name_en: str
    display_name_fr: str
    max_files_per_batch: int = Field(..., description="Max files allowed in a single upload batch")
    max_total_invoices: Optional[int] = Field(
        default=None, description="Max cumulative invoices stored in workspace (None = unlimited)"
    )
    allowed_import_extensions: FrozenSet[str]
    allowed_export_formats: FrozenSet[str]
    allow_po_matching: bool = False
    allow_vendor_profiling: bool = False
    allow_named_workspaces: bool = False
    allow_custom_rule_weights: bool = False


PLAN_POLICIES: Dict[str, PlanPolicy] = {
    "starter": PlanPolicy(
        tier="starter",
        display_name_ar="الباقة الأساسية (Starter)",
        display_name_en="Starter Plan",
        display_name_fr="Forfait Starter",
        max_files_per_batch=3,
        max_total_invoices=15,
        allowed_import_extensions=frozenset({".csv", ".xlsx"}),
        allowed_export_formats=frozenset({"csv"}),
        allow_po_matching=False,
        allow_vendor_profiling=False,
        allow_named_workspaces=False,
        allow_custom_rule_weights=False,
    ),
    "pro": PlanPolicy(
        tier="pro",
        display_name_ar="الباقة الاحترافية (Pro)",
        display_name_en="Pro Plan",
        display_name_fr="Forfait Pro",
        max_files_per_batch=20,
        max_total_invoices=250,
        allowed_import_extensions=frozenset({".pdf", ".csv", ".xlsx"}),
        allowed_export_formats=frozenset({"csv", "xlsx", "json"}),
        allow_po_matching=True,
        allow_vendor_profiling=True,
        allow_named_workspaces=True,
        allow_custom_rule_weights=True,
    ),
    "enterprise": PlanPolicy(
        tier="enterprise",
        display_name_ar="باقة المؤسسات (Enterprise)",
        display_name_en="Enterprise Plan",
        display_name_fr="Forfait Enterprise",
        max_files_per_batch=100,
        max_total_invoices=None,
        allowed_import_extensions=frozenset({".pdf", ".csv", ".xlsx"}),
        allowed_export_formats=frozenset({"csv", "xlsx", "json"}),
        allow_po_matching=True,
        allow_vendor_profiling=True,
        allow_named_workspaces=True,
        allow_custom_rule_weights=True,
    ),
}


def normalize_plan_tier(raw_plan: Optional[str]) -> str:
    cleaned = str(raw_plan or "").strip().lower()
    return cleaned if cleaned in PLAN_POLICIES else DEFAULT_PLAN


def get_plan_policy(plan_tier: Optional[str]) -> PlanPolicy:
    return PLAN_POLICIES[normalize_plan_tier(plan_tier)]


def get_plan_display_name(plan_tier: Optional[str], lang: str = "ar") -> str:
    policy = get_plan_policy(plan_tier)
    if lang == "en":
        return policy.display_name_en
    if lang == "fr":
        return policy.display_name_fr
    return policy.display_name_ar


# ---------------------------------------------------------------------------
# Workspace / Session Plan Persistence & Lookup
# ---------------------------------------------------------------------------
def _plan_registry_path(root_dir: Optional[Path] = None) -> Path:
    base = root_dir or Path(__file__).resolve().parents[2]
    ws_dir = base / "data" / "workspaces"
    ws_dir.mkdir(parents=True, exist_ok=True)
    return ws_dir / ".workspace_plans.json"


def _load_plan_registry(root_dir: Optional[Path] = None) -> Dict[str, str]:
    path = _plan_registry_path(root_dir)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_plan_registry(registry: Dict[str, str], root_dir: Optional[Path] = None) -> None:
    path = _plan_registry_path(root_dir)
    path.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")


def _get_configured_default_plan(workspace_slug: str) -> str:
    """Resolve server-configured plan mapping from st.secrets or environment variables."""
    try:
        import streamlit as st

        if "WORKSPACE_PLANS" in st.secrets:
            ws_map = st.secrets["WORKSPACE_PLANS"]
            if workspace_slug in ws_map:
                return normalize_plan_tier(str(ws_map[workspace_slug]))
        if "DEFAULT_SUBSCRIPTION_PLAN" in st.secrets:
            return normalize_plan_tier(str(st.secrets["DEFAULT_SUBSCRIPTION_PLAN"]))
    except Exception:
        pass

    env_default = os.getenv("DEFAULT_SUBSCRIPTION_PLAN", "").strip()
    if env_default:
        return normalize_plan_tier(env_default)

    return DEFAULT_PLAN


def get_workspace_plan(workspace_slug: str, root_dir: Optional[Path] = None) -> str:
    """Return the active subscription tier (`starter`, `pro`, `enterprise`) for a workspace."""
    slug = (workspace_slug or "default").strip().lower()
    registry = _load_plan_registry(root_dir)
    if slug in registry:
        return normalize_plan_tier(registry[slug])
    return _get_configured_default_plan(slug)


def set_workspace_plan(workspace_slug: str, plan_tier: str, root_dir: Optional[Path] = None) -> str:
    """Bind a subscription tier to a workspace/session slug and persist it."""
    slug = (workspace_slug or "default").strip().lower()
    normalized = normalize_plan_tier(plan_tier)
    registry = _load_plan_registry(root_dir)
    registry[slug] = normalized
    _save_plan_registry(registry, root_dir)
    return normalized


# ---------------------------------------------------------------------------
# Backend & UI Enforcement Guards
# ---------------------------------------------------------------------------
def enforce_upload_entitlements(
    plan_tier: Optional[str],
    filenames: Sequence[str],
    existing_invoice_count: int = 0,
) -> PlanPolicy:
    """
    Validate batch file count, file extensions (.pdf/.csv/.xlsx), and workspace
    cumulative invoice quota against the active subscription plan.
    """
    policy = get_plan_policy(plan_tier)
    files_list = list(filenames)

    if len(files_list) > policy.max_files_per_batch:
        raise PlanEntitlementError(
            feature_code="BATCH_UPLOAD_LIMIT",
            current_plan=policy.tier,
            required_plan="pro" if policy.tier == "starter" else "enterprise",
            message_ar=(
                f"تجاوز حد الرفع للدفعة الواحدة في {policy.display_name_ar}: "
                f"الحد الأقصى المسموح هو {policy.max_files_per_batch} ملف/ملفات (تم تحديد {len(files_list)}). "
                f"يرجى الترقية إلى باقة أعلى لرفع دفعات أكبر."
            ),
            message_en=(
                f"Batch upload limit exceeded on {policy.display_name_en}: "
                f"maximum {policy.max_files_per_batch} file(s) per batch ({len(files_list)} selected). "
                f"Upgrade your plan to upload larger batches."
            ),
            message_fr=(
                f"Limite d'import par lot dépassée sur {policy.display_name_fr} : "
                f"maximum {policy.max_files_per_batch} fichier(s) par lot ({len(files_list)} sélectionnés). "
                f"Passez à un forfait supérieur pour importer davantage de fichiers."
            ),
        )

    for fname in files_list:
        ext = Path(fname).suffix.lower()
        if ext not in policy.allowed_import_extensions:
            allowed_str = ", ".join(sorted(e.upper().lstrip(".") for e in policy.allowed_import_extensions))
            raise PlanEntitlementError(
                feature_code="IMPORT_FORMAT_NOT_ALLOWED",
                current_plan=policy.tier,
                required_plan="pro",
                message_ar=(
                    f"صيغة الملف '{fname}' ({ext.upper()}) غير متاحة في {policy.display_name_ar}. "
                    f"الصيغ المدعومة في باقتك الحالية: ({allowed_str}). "
                    f"قم بالترقية إلى الباقة الاحترافية (Pro) لتفعيل استخراج PDF الذكي."
                ),
                message_en=(
                    f"File format '{fname}' ({ext.upper()}) is not included in {policy.display_name_en}. "
                    f"Allowed formats in your tier: ({allowed_str}). "
                    f"Upgrade to Pro to unlock native AI PDF extraction."
                ),
                message_fr=(
                    f"Le format du fichier « {fname} » ({ext.upper()}) n'est pas inclus dans {policy.display_name_fr}. "
                    f"Formats autorisés : ({allowed_str}). Passez au forfait Pro pour l'extraction PDF IA."
                ),
            )

    if policy.max_total_invoices is not None and existing_invoice_count >= policy.max_total_invoices:
        raise PlanEntitlementError(
            feature_code="WORKSPACE_INVOICE_QUOTA",
            current_plan=policy.tier,
            required_plan="pro" if policy.tier == "starter" else "enterprise",
            message_ar=(
                f"تم بلوغ الحد الأقصى للفواتير المخزّنة ({policy.max_total_invoices} فاتورة) في {policy.display_name_ar}. "
                f"يرجى الترقية إلى باقة أعلى أو إعادة تهيئة المستودع."
            ),
            message_en=(
                f"Workspace storage quota reached ({policy.max_total_invoices} invoices) on {policy.display_name_en}. "
                f"Please upgrade your plan or reset the workspace."
            ),
            message_fr=(
                f"Quota de factures atteint ({policy.max_total_invoices} factures) sur {policy.display_name_fr}. "
                f"Veuillez passer à un forfait supérieur ou réinitialiser l'entrepôt."
            ),
        )

    return policy


def enforce_po_matching_entitlement(plan_tier: Optional[str]) -> PlanPolicy:
    """Verify that 2-Way Purchase Order (PO) matching is enabled for the active tier."""
    policy = get_plan_policy(plan_tier)
    if not policy.allow_po_matching:
        raise PlanEntitlementError(
            feature_code="PO_MATCHING",
            current_plan=policy.tier,
            required_plan="pro",
            message_ar=(
                f"ميزة المطابقة الثنائية مع أوامر الشراء وعروض الأسعار (2-Way PO Matching) "
                f"غير متاحة في {policy.display_name_ar}. قم بالترقية إلى الباقة الاحترافية (Pro) أو Enterprise لتفعيلها."
            ),
            message_en=(
                f"2-Way Purchase Order (PO) & Quotation Matching is not available on {policy.display_name_en}. "
                f"Upgrade to Pro or Enterprise to unlock automated PO verification."
            ),
            message_fr=(
                f"Le rapprochement avec les bons de commande (PO) n'est pas disponible sur {policy.display_name_fr}. "
                f"Passez au forfait Pro ou Enterprise pour l'activer."
            ),
        )
    return policy


def enforce_vendor_profiling_entitlement(plan_tier: Optional[str]) -> PlanPolicy:
    """Verify that longitudinal Vendor Behavioral Profiling is enabled for the active tier."""
    policy = get_plan_policy(plan_tier)
    if not policy.allow_vendor_profiling:
        raise PlanEntitlementError(
            feature_code="VENDOR_BEHAVIORAL_PROFILING",
            current_plan=policy.tier,
            required_plan="pro",
            message_ar=(
                f"تحليل السلوك التاريخي للمورّدين وكشف قفزات الحجم (Vendor Behavioral Profiling) "
                f"ميزة مخصصة لباقتي Pro و Enterprise وغير متاحة في {policy.display_name_ar}."
            ),
            message_en=(
                f"Vendor Behavioral Profiling & Volume Spike detection is available on Pro and Enterprise plans "
                f"(not included in {policy.display_name_en})."
            ),
            message_fr=(
                f"Le profilage comportemental des fournisseurs est réservé aux forfaits Pro et Enterprise "
                f"(non inclus dans {policy.display_name_fr})."
            ),
        )
    return policy


def enforce_export_entitlement(plan_tier: Optional[str], export_format: str) -> PlanPolicy:
    """Verify that the requested export format (csv, xlsx, json) is permitted by the plan."""
    policy = get_plan_policy(plan_tier)
    fmt = export_format.strip().lower().lstrip(".")
    if fmt not in policy.allowed_export_formats:
        allowed_str = ", ".join(sorted(f.upper() for f in policy.allowed_export_formats))
        raise PlanEntitlementError(
            feature_code="EXPORT_FORMAT_NOT_ALLOWED",
            current_plan=policy.tier,
            required_plan="pro",
            message_ar=(
                f"تصدير التقارير بصيغة ({fmt.upper()}) غير متاح في {policy.display_name_ar}. "
                f"الصيغ المتاحة في باقتك: ({allowed_str}). قم بالترقية إلى باقة Pro لتفعيل تصدير Excel و JSON."
            ),
            message_en=(
                f"Exporting reports in ({fmt.upper()}) format is not available on {policy.display_name_en}. "
                f"Available formats in your tier: ({allowed_str}). Upgrade to Pro for Excel & JSON exports."
            ),
            message_fr=(
                f"L'export au format ({fmt.upper()}) n'est pas disponible sur {policy.display_name_fr}. "
                f"Formats autorisés : ({allowed_str}). Passez au forfait Pro pour Excel et JSON."
            ),
        )
    return policy


def enforce_named_workspace_entitlement(plan_tier: Optional[str]) -> PlanPolicy:
    """Verify that persistent Named Workspaces are permitted by the active subscription tier."""
    policy = get_plan_policy(plan_tier)
    if not policy.allow_named_workspaces:
        raise PlanEntitlementError(
            feature_code="NAMED_WORKSPACES",
            current_plan=policy.tier,
            required_plan="pro",
            message_ar=(
                f"مساحات العمل المخصصة المحمية بكلمة مرور غير متاحة في {policy.display_name_ar}. "
                f"تعمل باقتك بوضع الجلسة المستقلة المؤقتة، ويمكن الترقية إلى Pro أو Enterprise لتفعيل مساحات العمل الدائمة."
            ),
            message_en=(
                f"Password-protected Named Workspaces are not available on {policy.display_name_en}. "
                f"Upgrade to Pro or Enterprise to create persistent team workspaces."
            ),
            message_fr=(
                f"Les espaces de travail nommés protégés par mot de passe ne sont pas disponibles sur {policy.display_name_fr}. "
                f"Passez au forfait Pro ou Enterprise pour les activer."
            ),
        )
    return policy