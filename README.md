# مدقّق الفواتير الذكي v.01 BETA | Invoice Spend & Anomaly Intelligence Hub

[![Streamlit Live App](https://img.shields.io/badge/Streamlit-Live%20Demo%20(v.01%20BETA)-FF4B4B?logo=streamlit&logoColor=white)](https://invoice-anomaly-app-c99gv24hve7tmgauozbapp3.streamlit.app/)
[![Python 3.14](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-Star%20Schema-D71F00)](https://www.sqlalchemy.org/)
[![Gemini File API](https://img.shields.io/badge/Google%20Gemini-File%20API-4285F4?logo=googlegemini&logoColor=white)](https://ai.google.dev/)
[![Security](https://img.shields.io/badge/Security-Fernet%20AES%2BHMAC-10B981)](https://cryptography.io/)
[![Pytest](https://img.shields.io/badge/Tests-Pytest-0A9EDC?logo=pytest&logoColor=white)](https://docs.pytest.org/)

> **🔗 رابط التجربة الحية على Streamlit Cloud:**  
> # **[https://invoice-anomaly-app-c99gv24hve7tmgauozbapp3.streamlit.app/](https://invoice-anomaly-app-c99gv24hve7tmgauozbapp3.streamlit.app/)**

منظومة تحليل وتدقيق فواتير ومصروفات مبنية على **Python 3.14** و **Streamlit** و **SQLAlchemy / SQLite** و **Google Gemini File API**، تجمع بين الاستخراج المباشر للمستندات متعددة اللغات (`PDF`، `CSV`، `XLSX` بالعربية والفرنسية والإنجليزية)، والتدقيق الحسابي الحتمي، والمطابقة الثنائية مع أوامر الشراء (`2-Way PO Matching`)، وتحليل السلوك التاريخي للمورّدين (`Vendor Behavioral Profiling`)، وتخزين البيانات في مستودع تحليلي معزول ومشفّر بمخطط نجمة (`Star Schema`) جاهز للتصدير والربط ضمن **BABI.AI**.

---

## نظرة عامة على المعمارية

ينقسم المشروع إلى خمس طبقات معيارية واضحة لتسهيل الصيانة والاختبار والتوسع:

| الطبقة | المسار | الدور الوظيفي |
| :--- | :--- | :--- |
| **الاستخراج (`Extraction`)** | `app/extraction/` | قراءة الفواتير بصيغة `PDF` مباشرة عبر `Gemini File API` (`ai_parser.py`)، واستيراد ملفات `CSV` و `XLSX` وتجميع البنود (`tabular_importer.py`)، وحساب `SHA-256` لمنع التكرار الحرفي (`pdf_reader.py`)، وتقييم درجة ثقة الاستخراج (`confidence_scorer.py`). |
| **الذكاء والتدقيق (`Intelligence`)** | `app/intelligence/` | محرك تدقيق حسابي حتمي وتقييم للمخاطر (`0–100`) وتصنيفها (`LOW` / `MEDIUM` / `HIGH`) وفق أوزان قابلة للتخصيص (`audit_engine.py`)، بالإضافة إلى محرك المطابقة الثنائية مع أوامر الشراء وعروض الأسعار (`po_matcher.py`). |
| **المستودع (`Warehouse`)** | `app/warehouse/` | نماذج `SQLAlchemy` ومستودع البيانات بمخطط نجمة (`dim_vendors`، `dim_dates`، `fact_invoices`، `fact_invoice_lines`) مع تحليل السلوك التاريخي للمورّدين (`vendor_profiler.py`) وتحصين وضع `SQLite WAL` (`db_hardening.py`). |
| **الأمان والباقات (`Security`)** | `app/security/` | تشفير المستندات والملاحظات الحساسة أثناء السكون (`Fernet AES-128-CBC + HMAC-SHA256`) عبر `crypto_vault.py`، ونظام إدارة الباقات والصلاحيات (`starter` / `pro` / `enterprise`) عبر `plan_entitlements.py`. |
| **التقارير والواجهة (`Reporting & UI`)** | `app/reporting/` & `app/ui/` | لوحة تحكم تفاعلية متعددة اللغات (`AR` مع دعم RTL، `EN`، `FR`) لإدارة الجلسات المعزولة، وقرار المراجعة المحاسبية، وتصدير التقارير التنفيذية (`Excel .xlsx`، `CSV`، `JSON`). |

---

## قواعد التدقيق ومؤشرات المخاطر

يطبّق المحرك فحصاً حسابياً صارماً (`quantity * unit_price = line_total` ومطابقة `Subtotal` والضرائب والخصومات مع `Grand Total`) إلى جانب قواعد كشف الشذوذ والمخاطر:

- **`ARITHMETIC_MISMATCH`:** رصد أي فرق حسابي في بنود الفاتورة أو الإجماليات.
- **`PRICE_SPIKE`:** اكتشاف ارتفاع سعر الوحدة عن المتوسط التاريخي لنفس المورّد بنسبة تتجاوز العتبة المحددة (`Price Spike Threshold %`).
- **`NEAR_DUPLICATE_INVOICE`:** رصد فواتير متقاربة في المبلغ والتاريخ لنفس المورّد ضمن النافذة الزمنية المحددة.
- **`SPLIT_INVOICE_PATTERN`:** رصد احتمالية تجزئة الفواتير للبقاء تحت سقف الاعتماد المالي المباشر (`Procurement Threshold`) خلال النافذة الزمنية.
- **`PO_PRICE_MISMATCH` / `PO_QTY_EXCEEDED` / `UNAPPROVED_ITEM`:** المطابقة الثنائية مع أمر الشراء أو عرض السعر المعتمد لكشف تجاوز الأسعار أو الكميات أو إدراج بنود غير معتمدة.
- **`VENDOR_VOLUME_SPIKE`:** كشف تضاعف قيمة الفاتورة الحالية مقارنة بالمتوسط التاريخي لفواتير المورّد في مخطط النجمة.
- **`LOW_EXTRACTION_CONFIDENCE`:** حساب درجة ثقة الاستخراج (`0%–100%`) ووسم الفواتير غير المكتملة أو المشكوك في قراءتها بـ `NEEDS_HUMAN_REVIEW`.
- **`FUTURE_ISSUE_DATE` / `NON_POSITIVE_GRAND_TOTAL`:** التحقق من واقعية تاريخ الإصدار ومنع الفواتير ذات الإجمالي الصفري أو السالب.
- **`HIGH_RISK_RED_FLAGS` / `THIRD_PARTY_OR_OFFSHORE_PAYEE`:** رصد المؤشرات النصية عالية الخطورة (مثل غياب أمر الشراء، الاستعجال غير المبرر، أو الدفع لطرف ثالث/حساب خارجي).
- **`ROUND_HIGH_VALUE_TOTAL` / `NIF_MISMATCH` / `INVALID_NIF_FORMAT` / `BANK_ACCOUNT_CHANGED`:** تدقيق المبالغ المستديرة الكبيرة وصحة وثبات الرقم الضريبي (`NIF`) والحساب البنكي للمورّد.

---

## هيكل المستودع

```text
invoice-anomaly-hub/
├── app/
│   ├── config.py
│   ├── schemas.py
│   ├── extraction/
│   │   ├── ai_parser.py
│   │   ├── confidence_scorer.py
│   │   ├── pdf_reader.py
│   │   └── tabular_importer.py
│   ├── intelligence/
│   │   ├── audit_engine.py
│   │   └── po_matcher.py
│   ├── reporting/
│   │   └── excel_exporter.py
│   ├── security/
│   │   ├── crypto_vault.py
│   │   └── plan_entitlements.py
│   ├── ui/
│   │   ├── i18n.py
│   │   └── streamlit_app.py
│   └── warehouse/
│       ├── db_hardening.py
│       ├── models.py
│       ├── repository.py
│       └── vendor_profiler.py
├── docs/
│   └── SESSIONS_AND_DEPLOYMENT_GUIDE.md
├── tests/
│   └── test_engine.py
├── .env.example
├── .gitignore
├── README.md
└── requirements.txt
```

---

## الإعداد والتشغيل

### 1. إعداد متغيرات البيئة
انسخ ملف `.env.example` إلى `.env` وحدّث القيم حسب بيئتك:

```powershell
Set-Location -Path "C:\projects\invoice-anomaly-hub"
Copy-Item .env.example .env
```

المتغيرات المعتمدة في `.env.example`:
- `GEMINI_API_KEY`: مفتاح واجهة `Google Gemini API` لمعالجة ملفات `PDF` (يُقرأ من الخادم فقط).
- `GEMINI_MODEL`: نموذج `Gemini` المعتمد للاستخراج (الافتراضي: `gemini-2.5-flash`).
- `WORKSPACE_MASTER_KEY`: المفتاح الرئيسي لاشتقاق مفاتيح تشفير `Fernet` لكل مساحة عمل معزولة.
- `DATABASE_URL`: مسار قاعدة بيانات `SQLite` (الافتراضي: `sqlite:///./data/anomaly_hub.db`).
- `PRICE_SPIKE_THRESHOLD_PCT`: النسبة المئوية الافتراضية لقفزات الأسعار (الافتراضي: `25.0`).
- `NEAR_DUPLICATE_DAYS`: النافذة الزمنية بالأيام للفواتير شبه المكررة وتجزئة الفواتير (الافتراضي: `7`).
- `PROCUREMENT_THRESHOLD`: سقف الاعتماد المرجعي (الافتراضي: `3500000.0`).

### 2. تشغيل اختبارات الوحدة (`Pytest`)

```powershell
Set-Location -Path "C:\projects\invoice-anomaly-hub"
$env:PYTHONPATH = "C:\projects\invoice-anomaly-hub"
& "C:\Python314\python.exe" -m pytest -v
```

### 3. تشغيل لوحة التحكم (`Streamlit`)

```powershell
Set-Location -Path "C:\projects\invoice-anomaly-hub"
$env:PYTHONPATH = "C:\projects\invoice-anomaly-hub"
& "C:\Python314\python.exe" -m streamlit run app\ui\streamlit_app.py
```

---

## التكامل مع BABI.AI

يُعد هذا المشروع أحد مشاريع **BABI.AI** في مجال هندسة البيانات وتحليل المخاطر المالية، ويمكن الوصول إليه وتجربته مباشرة عبر الروابط التالية:
- **التطبيق الحي (Streamlit Cloud):** `https://invoice-anomaly-app-c99gv24hve7tmgauozbapp3.streamlit.app/`
- **المستودع البرمجي (GitHub):** `https://github.com/babiabdealmomin-automation/invoice-anomaly-hub`
