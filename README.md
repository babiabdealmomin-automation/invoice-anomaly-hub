مدقّق الفواتير الذكي v.01 BETA | Invoice Spend & Anomaly Intelligence Hub
​<p align="center">
<a href="https://invoice-anomaly-app-c99gv24hve7tmgauozbapp3.streamlit.app/"><strong>🚀 Live Application / الرابط الحي للتطبيق</strong></a> •
<a href="#-النسخة-العربية"><strong>🇩🇿 النسخة العربية</strong></a> •
<a href="#-english-version"><strong>🇬🇧 English Version</strong></a>
</p>
​<a id="-النسخة-العربية"></a>
​🇩🇿 النسخة العربية — مدقّق الفواتير الذكي v.01 BETA
​🔗 رابط التجربة الحية على Streamlit Cloud:
https://invoice-anomaly-app-c99gv24hve7tmgauozbapp3.streamlit.app/
​منظومة متكاملة لتحليل وتدقيق الفواتير وكشف الشذوذ المالي والاحتيال، مبنية على Python 3.14 و Streamlit و SQLAlchemy / SQLite (Star Schema) و Google Gemini File API. تجمع المنصة بين الاستخراج الذكي للمستندات متعددة اللغات (PDF، CSV، XLSX باللغات العربية والفرنسية والإنجليزية)، والتدقيق الحسابي الحتمي (Zero-Trust Deterministic Audit)، والمطابقة الثنائية مع أوامر الشراء (2-Way PO Matching)، وتحليل السلوك التاريخي للمورّدين (Vendor Behavioral Profiling)، مع عزل وتشفير كامل لبيانات كل مستخدم أو مساحة عمل.
​أبرز المزايا والقدرات المعمارية
​🤖 استخراج ذكي مع تقييم الثقة (Extraction & Confidence Scorer):
​قراءة مباشرة لملفات PDF (بما فيها المستندات الممسوحة ضوئياً باللغة العربية والفرنسية والإنجليزية) عبر Google Gemini File API وفق مخططات صارمة (Pydantic).
​استيراد دفعي لملفات CSV و XLSX وتجميع البنود تلقائياً حسب الفاتورة والمورّد.
​حساب درجة ثقة الاستخراج (0%–100%) ووسم الفواتير منخفضة الثقة بـ NEEDS_HUMAN_REVIEW.
​منع التكرار الحرفي عبر بصمة SHA-256 لحماية المستودع وتوفير استهلاك API.
​⚖️ محرك التدقيق الحتمي وكشف المخاطر (Deterministic Audit & Fraud Engine):
​تدقيق حسابي صارم لكل بند (Quantity × Unit Price = Line Total) ومطابقة المجموع الفرعي والضرائب (VAT) والخصومات مع الإجمالي النهائي.
​17 قاعدة رقابية قابلة للتخصيص والوزن (0–60):
​ARITHMETIC_MISMATCH (عدم التطابق الحسابي)
​PRICE_SPIKE (قفزة سعر الوحدة مقارنة بمتوسط المورّد التاريخي)
​NEAR_DUPLICATE_INVOICE (الفواتير شبه المكررة ضمن نافذة زمنية)
​SPLIT_INVOICE_PATTERN (تجزئة المشتريات للبقاء تحت سقف الاعتماد المالي المباشر)
​PO_PRICE_MISMATCH / PO_QTY_EXCEEDED / UNAPPROVED_ITEM (المطابقة الثنائية مع أمر الشراء أو عرض السعر 2-Way PO Matching)
​VENDOR_VOLUME_SPIKE (تضاعف قيمة الفاتورة عن المتوسط التاريخي للمورّد عبر مخطط النجمة)
​NIF_MISMATCH / INVALID_NIF_FORMAT / BANK_ACCOUNT_CHANGED (تدقيق المعرّف الجبائي والحساب البنكي)
​FUTURE_ISSUE_DATE / NON_POSITIVE_GRAND_TOTAL / ROUND_HIGH_VALUE_TOTAL / THIRD_PARTY_OR_OFFSHORE_PAYEE / HIGH_RISK_RED_FLAGS / LOW_EXTRACTION_CONFIDENCE.
​🔐 عزل الجلسات والتشفير (Zero-Trust Isolation & Encryption at Rest):
​عزل الجلسات ومساحات العمل: قاعدة بيانات مستقلة لكل جلسة زائر (Isolated Session) أو مساحة عمل محمية بكلمة مرور (Named Workspace).
​تشفير البيانات والمرفقات: تشفير المستندات الأصلية المرفقة (PDF/CSV/XLSX) وملاحظات المحاسب باستخدام Fernet (AES-128-CBC + HMAC-SHA256) بمفتاح مشتق لكل مساحة عمل (PBKDF2-HMAC-SHA256) اعتماداً على WORKSPACE_MASTER_KEY.
​💳 نظام إدارة الباقات والصلاحيات (Starter / Pro / Enterprise):
​تحكم مركزي في حدود الرفع، صيغ الاستيراد والتصدير، مطابقة أوامر الشراء، وتحليل سلوك المورّدين على مستوى الواجهة والطبقات الخلفية معاً.
​📊 مستودع تحليلي وتقارير تنفيذية (Star Schema & Executive Exports):
​تخزين منظم وفق مخطط النجمة (dim_vendors, dim_dates, fact_invoices, fact_invoice_lines) مع تفعيل وضع SQLite WAL لمنع تعارض الكتابة.
​تصدير تقارير نظيفة بصيغ Excel (.xlsx) المنسّق تلقائياً (Summary + Invoices)، و CSV، و JSON، مع إمكانية تسجيل قرار المراجعة المحاسبية (APPROVED, FLAGGED, DISMISSED, PENDING).
​<a id="-english-version"></a>
​🇬🇧 English Version — Invoice Spend & Anomaly Intelligence Hub v.01 BETA
​🔗 Live Streamlit Cloud Deployment:
https://invoice-anomaly-app-c99gv24hve7tmgauozbapp3.streamlit.app/
​An end-to-end multilingual invoice auditing, spend analytics, and fraud detection platform built with Python 3.14, Streamlit, SQLAlchemy / SQLite (Star Schema), and Google Gemini File API. The system combines native multi-format document extraction (PDF, CSV, XLSX across Arabic, French, and English), deterministic arithmetic verification, 2-Way Purchase Order (PO) matching, longitudinal vendor behavioral profiling, and isolated workspace encryption.
​System Architecture