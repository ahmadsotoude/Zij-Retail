"""Persistence, upload validation and inflation-index handling for Zij Retail."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from .jalali import format_datetime_label, format_jalali, month_label, to_english_digits

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("REASON_DATA_DIR", BASE_DIR / "data"))
SALES_FILE = DATA_DIR / "sales.csv"
INFLATION_FILE = DATA_DIR / "inflation.csv"
SCENARIOS_FILE = DATA_DIR / "scenarios.json"
UPLOAD_DIR = DATA_DIR / "uploads"
BACKUP_DIR = DATA_DIR / "backups"

MIN_RECOMMENDED_DAYS = 180

REQUIRED_COLUMNS = [
    "Date", "Branch_ID", "SKU", "Category", "Quantity", "Selling_Price",
    "Unit_Cost", "Discount", "Inventory", "Inflation_Index",
]
OPTIONAL_COLUMNS = [
    "Product_Name", "Emoji", "Branch_Name", "Branch_Cluster", "Region", "Store_Area",
    "Customer_Count", "Competitor_Price", "Stockout_Flag", "Transaction_ID",
    "Payment_Type", "Installment_Months", "Down_Payment_Pct", "Installment_Rate_Pct",
    "Platform_Fee_Pct", "Default_Rate_Pct", "Installment_Method",
]
NUMERIC_COLUMNS = [
    "Quantity", "Selling_Price", "Unit_Cost", "Discount", "Inventory",
    "Inflation_Index", "Store_Area", "Customer_Count", "Competitor_Price", "Stockout_Flag",
    "Installment_Months", "Down_Payment_Pct", "Installment_Rate_Pct",
    "Platform_Fee_Pct", "Default_Rate_Pct",
]

COLUMN_ALIASES = {
    "date": "Date", "تاریخ": "Date", "تاریخ فروش": "Date", "روز": "Date",
    "branch_id": "Branch_ID", "branch": "Branch_ID", "شعبه": "Branch_ID", "شناسه شعبه": "Branch_ID", "کد شعبه": "Branch_ID",
    "sku": "SKU", "s.k.u": "SKU", "کالا": "SKU", "شناسه کالا": "SKU", "کد کالا": "SKU",
    "category": "Category", "دسته": "Category", "دسته کالایی": "Category", "گروه کالایی": "Category",
    "quantity": "Quantity", "qty": "Quantity", "تعداد": "Quantity", "تعداد فروش": "Quantity", "مقدار": "Quantity",
    "selling_price": "Selling_Price", "price": "Selling_Price", "قیمت": "Selling_Price", "قیمت فروش": "Selling_Price",
    "unit_cost": "Unit_Cost", "cost": "Unit_Cost", "بهای تمام شده": "Unit_Cost", "بهای تمام‌شده": "Unit_Cost",
    "بهای تمام شده واحد": "Unit_Cost", "هزینه واحد": "Unit_Cost",
    "discount": "Discount", "تخفیف": "Discount", "میزان تخفیف": "Discount", "درصد تخفیف": "Discount",
    "inventory": "Inventory", "موجودی": "Inventory", "موجودی کالا": "Inventory", "موجودی انبار": "Inventory",
    "inflation_index": "Inflation_Index", "inflation": "Inflation_Index", "شاخص تورم": "Inflation_Index", "نرخ تورم": "Inflation_Index",
    "product_name": "Product_Name", "product": "Product_Name", "نام کالا": "Product_Name", "نام محصول": "Product_Name",
    "emoji": "Emoji", "icon": "Emoji", "ایموجی": "Emoji", "نماد": "Emoji",
    "branch_name": "Branch_Name", "نام شعبه": "Branch_Name",
    "branch_cluster": "Branch_Cluster", "cluster": "Branch_Cluster", "خوشه شعبه": "Branch_Cluster", "خوشه شعب": "Branch_Cluster", "منطقه": "Region",
    "region": "Region", "استان": "Region",
    "store_area": "Store_Area", "مساحت": "Store_Area", "مساحت شعبه": "Store_Area",
    "customer_count": "Customer_Count", "تعداد مشتری": "Customer_Count",
    "competitor_price": "Competitor_Price", "قیمت رقیب": "Competitor_Price",
    "stockout_flag": "Stockout_Flag", "flag": "Stockout_Flag", "کمبود موجودی": "Stockout_Flag",
    "transaction_id": "Transaction_ID", "شناسه تراکنش": "Transaction_ID",
    "payment_type": "Payment_Type", "sale_type": "Payment_Type", "payment_mode": "Payment_Type",
    "نوع پرداخت": "Payment_Type", "روش پرداخت": "Payment_Type", "نوع فروش": "Payment_Type",
    "installment_months": "Installment_Months", "months": "Installment_Months", "tenor": "Installment_Months",
    "تعداد اقساط": "Installment_Months", "تعداد قسط": "Installment_Months", "مدت اقساط": "Installment_Months",
    "down_payment_pct": "Down_Payment_Pct", "down_payment": "Down_Payment_Pct",
    "درصد پیش پرداخت": "Down_Payment_Pct", "پیش پرداخت": "Down_Payment_Pct", "درصد پیش‌پرداخت": "Down_Payment_Pct", "پیش‌پرداخت": "Down_Payment_Pct",
    "installment_rate_pct": "Installment_Rate_Pct", "installment_rate": "Installment_Rate_Pct", "monthly_rate": "Installment_Rate_Pct",
    "نرخ سود اقساط": "Installment_Rate_Pct", "سود اقساط": "Installment_Rate_Pct", "کارمزد ماهانه": "Installment_Rate_Pct",
    "platform_fee_pct": "Platform_Fee_Pct", "platform_fee": "Platform_Fee_Pct", "bnpl_fee": "Platform_Fee_Pct",
    "کارمزد پلتفرم": "Platform_Fee_Pct", "کارمزد درگاه": "Platform_Fee_Pct", "کارمزد پذیرنده": "Platform_Fee_Pct",
    "default_rate_pct": "Default_Rate_Pct", "default_rate": "Default_Rate_Pct",
    "ریسک نکول": "Default_Rate_Pct", "نرخ نکول": "Default_Rate_Pct",
    "installment_method": "Installment_Method", "روش محاسبه قسط": "Installment_Method", "روش قسط": "Installment_Method",
}

FAILURE_FIELDS = ("Date", "Quantity", "Selling_Price", "Unit_Cost", "Discount", "Inventory")


def ensure_dirs() -> None:
    for directory in (DATA_DIR, UPLOAD_DIR, BACKUP_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def ensure_data() -> None:
    """Create the demo dataset when the app starts with an empty data folder."""
    ensure_dirs()
    if not SALES_FILE.exists():
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from generate_mock_data import generate

        generate(DATA_DIR)


def data_version() -> tuple:
    def stamp(path: Path) -> int:
        try:
            stat = path.stat()
            return (stat.st_mtime_ns, stat.st_size)  # type: ignore[return-value]
        except OSError:
            return 0

    return (stamp(SALES_FILE), stamp(INFLATION_FILE))


def _to_number(value) -> float | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = to_english_digits(str(value)).strip()
    if not text or text.lower() in {"nan", "none", "null", "-"}:
        return None
    text = text.replace(",", "").replace("٬", "").replace("،", "")
    text = re.sub(r"(ریال|تومان|درصد|%|٪)", "", text).strip()
    try:
        return float(text)
    except ValueError:
        return None


def normalize_columns(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str], list[str]]:
    df = df.copy()
    original = [str(c).replace("\ufeff", "").strip() for c in df.columns]
    df.columns = original
    canonical_columns: list[str] = []
    extra_columns: list[str] = []
    seen: dict[str, int] = {}
    for col in original:
        key = col.strip().lower()
        mapped = COLUMN_ALIASES.get(key, COLUMN_ALIASES.get(col, col))
        if mapped in seen:
            seen[mapped] += 1
            mapped = f"{mapped}_{seen[mapped]}"
        else:
            seen[mapped] = 1
        canonical_columns.append(mapped)
        if mapped not in REQUIRED_COLUMNS and mapped not in OPTIONAL_COLUMNS:
            extra_columns.append(col)
    df.columns = canonical_columns
    return df, extra_columns, original


def _parse_dates(series: pd.Series) -> tuple[pd.Series, int]:
    from .jalali import parse_date

    parsed = pd.to_datetime(series, errors="coerce")
    invalid = parsed.isna()
    if invalid.any():
        for idx in series.index[invalid]:
            try:
                parsed.loc[idx] = pd.Timestamp(parse_date(series.loc[idx]))
            except Exception:
                continue
    return parsed, int(parsed.isna().sum())


def _normalize_payment_type(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip().lower()
    if text in {"installment", "installments", "bnpl", "credit", "قسطی", "اقساط", "اقساطی", "اعتباری", "چکی"}:
        return "installment"
    if text in {"cash", "نقد", "نقدی", ""}:
        return "cash" if text else ""
    return "cash"


def _normalize_installment_method(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "reducing"
    text = str(value).strip().lower()
    if text in {"flat", "simple", "ساده", "بازاری", "فلت"}:
        return "flat"
    return "reducing"


def coerce_dataframe(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Normalise column names, types and add defaults. Returns df and issues."""
    df, extras, original_columns = normalize_columns(raw)
    for column in REQUIRED_COLUMNS + OPTIONAL_COLUMNS:
        if column not in df.columns:
            df[column] = pd.NA

    dates, invalid_dates = _parse_dates(df["Date"])
    df["Date"] = dates

    for column in NUMERIC_COLUMNS:
        df[column] = df[column].map(_to_number)

    warnings: list[str] = []
    nonzero = df.loc[df["Discount"].notna() & (df["Discount"] > 0), "Discount"]
    if len(nonzero) and float(nonzero.max()) <= 1.0:
        df.loc[df["Discount"].notna(), "Discount"] = df.loc[df["Discount"].notna(), "Discount"] * 100
        warnings.append("ستون تخفیف به‌صورت نسبت (۰ تا ۱) تشخیص داده شد و به درصد تبدیل شد.")

    df["SKU"] = df["SKU"].astype("string").str.strip()
    df["Branch_ID"] = df["Branch_ID"].astype("string").str.strip()
    df["Category"] = df["Category"].astype("string").str.strip()
    df["Product_Name"] = df["Product_Name"].astype("string").str.strip()
    df["Product_Name"] = df["Product_Name"].fillna(df["SKU"]).replace("", pd.NA).fillna(df["SKU"])
    df["Emoji"] = df["Emoji"].astype("string").str.strip().replace("", pd.NA)
    df["Branch_Cluster"] = df["Branch_Cluster"].astype("string").str.strip()
    df["Branch_Cluster"] = df["Branch_Cluster"].fillna(df["Branch_ID"]).replace("", pd.NA).fillna(df["Branch_ID"])
    df["Branch_Name"] = df["Branch_Name"].astype("string").str.strip().fillna(df["Branch_ID"])
    df["Region"] = df["Region"].astype("string").str.strip().fillna("")
    df["Inflation_Index"] = df["Inflation_Index"].fillna(0.0)
    for column in ("Store_Area", "Customer_Count", "Competitor_Price", "Stockout_Flag"):
        df[column] = df[column].fillna(0)
    for column in ("Installment_Months", "Down_Payment_Pct", "Installment_Rate_Pct", "Platform_Fee_Pct", "Default_Rate_Pct"):
        df[column] = df[column].fillna(0.0)
    df["Installment_Months"] = df["Installment_Months"].round().astype(int)
    df["Payment_Type"] = df["Payment_Type"].map(_normalize_payment_type)
    inferred_installment = (df["Payment_Type"] == "") & (df["Installment_Months"] > 0)
    df.loc[inferred_installment, "Payment_Type"] = "installment"
    df["Payment_Type"] = df["Payment_Type"].replace("", "cash")
    df["Installment_Method"] = df["Installment_Method"].map(_normalize_installment_method)

    df = df[df["Date"].notna()].copy()
    return df, {
        "invalid_dates": invalid_dates,
        "extra_columns": extras,
        "original_columns": original_columns,
        "warnings": warnings,
    }


def _invalid_mask(df: pd.DataFrame) -> dict[str, pd.Series]:
    return {
        "تاریخ نامعتبر": df["Date"].isna(),
        "تعداد منفی": df["Quantity"].fillna(0) < 0,
        "قیمت فروش نامعتبر": df["Selling_Price"].fillna(0) <= 0,
        "بهای تمام‌شده منفی": df["Unit_Cost"].fillna(0) < 0,
        "تخفیف خارج از بازه ۰ تا ۱۰۰": (df["Discount"].fillna(0) < 0) | (df["Discount"].fillna(0) > 100),
        "موجودی منفی": df["Inventory"].fillna(0) < 0,
        "تعداد اقساط نامعتبر": (df["Installment_Months"].fillna(0) < 0) | (df["Installment_Months"].fillna(0) > 60) | ((df["Payment_Type"] == "installment") & (df["Installment_Months"].fillna(0) <= 0)),
        "پیش‌پرداخت خارج از بازه ۰ تا ۱۰۰": (df["Down_Payment_Pct"].fillna(0) < 0) | (df["Down_Payment_Pct"].fillna(0) > 100),
        "کارمزد پلتفرم یا ریسک نکول نامعتبر": (df["Platform_Fee_Pct"].fillna(0) < 0) | (df["Platform_Fee_Pct"].fillna(0) > 50) | (df["Default_Rate_Pct"].fillna(0) < 0) | (df["Default_Rate_Pct"].fillna(0) > 50),
    }


def _preview_emoji(value, category) -> str:
    from .engine import sku_emoji  # local import to avoid a circular import at module load

    return sku_emoji(value, category)


def validate_file(path: Path, original_name: str) -> dict:
    token = path.stem
    try:
        raw = read_tabular(path)
    except Exception as exc:
        return {
            "token": token,
            "filename": original_name,
            "can_import": False,
            "fatal_errors": [f"خواندن فایل ممکن نشد: {exc}"],
            "warnings": [],
            "rows": 0,
            "preview": [],
        }

    if raw.empty:
        return {"token": token, "filename": original_name, "can_import": False, "fatal_errors": ["فایل داده خالی است."], "warnings": [], "rows": 0, "preview": []}

    df, issues = coerce_dataframe(raw)
    _, extra_columns, original_columns = normalize_columns(raw)
    missing_columns = [c for c in REQUIRED_COLUMNS if c not in raw.columns and COLUMN_ALIASES.get(c.lower(), c) not in raw.columns]
    # Recompute from canonical names because aliases may have been applied.
    df_check, extras2, _ = normalize_columns(raw)
    missing_columns = [c for c in REQUIRED_COLUMNS if c not in df_check.columns]

    fatal_errors: list[str] = []
    if missing_columns:
        fatal_errors.append("ستون‌های الزامی موجود نیستند: " + "، ".join(missing_columns))

    invalid_counts: dict[str, int] = {}
    invalid_samples: list[dict] = []
    if issues.get("invalid_dates"):
        invalid_counts["تاریخ نامعتبر"] = int(issues["invalid_dates"])
    masks = _invalid_mask(df)
    for label, mask in masks.items():
        count = int(mask.sum())
        if count:
            invalid_counts[label] = count
            for idx in df.index[mask][:5]:
                if len(invalid_samples) < 20:
                    row = df.loc[idx]
                    invalid_samples.append({
                        "row": int(idx) + 2,
                        "issue": label,
                        "date": format_jalali(row["Date"]) if pd.notna(row["Date"]) else "—",
                        "sku": str(row.get("SKU") or ""),
                    })
    for label in (
        "تاریخ نامعتبر",
        "تعداد منفی",
        "قیمت فروش نامعتبر",
        "تخفیف خارج از بازه ۰ تا ۱۰۰",
        "موجودی منفی",
        "تعداد اقساط نامعتبر",
        "پیش‌پرداخت خارج از بازه ۰ تا ۱۰۰",
        "کارمزد پلتفرم یا ریسک نکول نامعتبر",
    ):
        if invalid_counts.get(label):
            fatal_errors.append(f"{invalid_counts[label]} ردیف دارای «{label}» است.")

    required_missing = {}
    for column in REQUIRED_COLUMNS:
        if column == "Inflation_Index":
            continue
        if column in df.columns:
            count = int(df[column].isna().sum()) + (int((df[column].astype("string").str.strip() == "").sum()) if df[column].dtype == "string" else 0)
            if count:
                required_missing[column] = count
    if required_missing:
        fatal_errors.append("مقادیر خالی در ستون‌های الزامی: " + "، ".join(f"{k} ({v})" for k, v in required_missing.items()))

    warnings: list[str] = list(issues.get("warnings", []))
    full_dupes = int(df.duplicated().sum()) if len(df) else 0
    key_cols = ["Date", "Branch_ID", "SKU"]
    if "Transaction_ID" in df.columns and df["Transaction_ID"].notna().any():
        key_cols = ["Transaction_ID"]
    key_dupes = int(df.duplicated(subset=[c for c in key_cols if c in df.columns]).sum()) if len(df) else 0
    if full_dupes:
        warnings.append(f"{full_dupes} ردیف تکراری کامل شناسایی شد؛ در زمان ورود حذف می‌شوند.")
    if key_dupes:
        warnings.append(f"{key_dupes} ردیف با کلید تاریخ/شعبه/کالا تکراری است؛ در صورت نبود شناسه تراکنش، ممکن است خطای ثبت باشد.")
    missing_inflation = int(df["Inflation_Index"].isna().sum() + (df["Inflation_Index"] == 0).sum())
    if missing_inflation:
        warnings.append(f"{missing_inflation} ردیف فاقد شاخص تورم معتبر است؛ از فایل شاخص تورم یا نتایج اسمی استفاده می‌شود.")
    if not (df["Unit_Cost"] <= df["Selling_Price"]).all():
        warnings.append("در برخی ردیف‌ها بهای تمام‌شده از قیمت فروش بیشتر است؛ حاشیه منفی به‌عنوان داده معتبر بررسی می‌شود.")
    if extra_columns:
        warnings.append("ستون‌های اضافی نادیده گرفته می‌شوند: " + "، ".join(extra_columns[:8]))

    date_range = {}
    if df["Date"].notna().any():
        first, last = df["Date"].min().date(), df["Date"].max().date()
        span = (last - first).days
        date_range = {"from": first.isoformat(), "to": last.isoformat(), "label": f"{format_jalali(first)} تا {format_jalali(last)}", "days": span}
        if span < MIN_RECOMMENDED_DAYS:
            warnings.append("بازه داده کمتر از ۶ ماه است؛ برای تحلیل قابل اتکا حداقل ۶ ماه داده توصیه می‌شود.")

    preview = []
    for _, row in df.head(10).iterrows():
        preview.append({
            "date": row["Date"].date().isoformat() if pd.notna(row["Date"]) else "—",
            "date_label": format_jalali(row["Date"]) if pd.notna(row["Date"]) else "—",
            "branch": str(row.get("Branch_ID") or ""),
            "sku": str(row.get("SKU") or ""),
            "product": str(row.get("Product_Name") or ""),
            "category": str(row.get("Category") or ""),
            "quantity": _safe_number(row.get("Quantity")),
            "selling_price": _safe_number(row.get("Selling_Price")),
            "unit_cost": _safe_number(row.get("Unit_Cost")),
            "discount": _safe_number(row.get("Discount")),
            "payment_type": str(row.get("Payment_Type") or "cash"),
            "installment_months": int(row.get("Installment_Months") or 0),
            "inventory": _safe_number(row.get("Inventory")),
            "emoji": _preview_emoji(row.get("Emoji"), row.get("Category")),
        })

    return {
        "token": token,
        "filename": original_name,
        "rows": int(len(raw)),
        "columns": [str(c) for c in original_columns],
        "extra_columns": extra_columns,
        "missing_columns": missing_columns,
        "missing_values": required_missing,
        "duplicates": full_dupes,
        "duplicate_keys": key_dupes,
        "invalid_counts": invalid_counts,
        "invalid_rows": invalid_samples,
        "warnings": warnings,
        "fatal_errors": fatal_errors,
        "can_import": not fatal_errors,
        "date_range": date_range,
        "preview": preview,
        "detected_encoding": "UTF-8 / Excel",
    }


def _safe_number(value):
    try:
        if value is None or pd.isna(value):
            return None
        number = float(value)
        return int(number) if number.is_integer() else round(number, 2)
    except Exception:
        return None


def read_tabular(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm", ".xltx"}:
        return pd.read_excel(path, engine="openpyxl")
    if suffix == ".xls":
        raise ValueError("فرمت قدیمی xls پشتیبانی نمی‌شود؛ فایل را با فرمت xlsx یا CSV ذخیره کنید.")
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp1256"):
        try:
            return pd.read_csv(path, encoding=encoding, sep=None, engine="python")
        except Exception as exc:  # try the next encoding
            last_error = exc
    raise ValueError(f"فایل CSV قابل خواندن نیست: {last_error}")


_SALES_CACHE = {"version": None, "frame": None}


def read_sales() -> pd.DataFrame:
    ensure_data()
    version = data_version()
    if _SALES_CACHE["frame"] is not None and _SALES_CACHE["version"] == version:
        return _SALES_CACHE["frame"]
    raw = pd.read_csv(SALES_FILE, encoding="utf-8-sig")
    df, _ = coerce_dataframe(raw)
    df = df.dropna(subset=["Date"]).sort_values(["Date", "Branch_ID", "SKU"]).reset_index(drop=True)
    _SALES_CACHE.update({"version": version, "frame": df})
    return df


def backup_sales() -> None:
    if SALES_FILE.exists():
        ensure_dirs()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(SALES_FILE, BACKUP_DIR / f"sales_backup_{stamp}.csv")
        backups = sorted(BACKUP_DIR.glob("sales_backup_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in backups[5:]:
            old.unlink(missing_ok=True)


def import_uploaded(token: str, derive_inflation: bool = True) -> dict:
    candidates = list(UPLOAD_DIR.glob(f"{token}.*"))
    if not candidates:
        raise ValueError("فایل موقت بارگذاری پیدا نشد؛ لطفاً دوباره بارگذاری کنید.")
    path = candidates[0]
    report = validate_file(path, path.name)
    if not report["can_import"]:
        raise ValueError("داده معتبر نیست: " + " | ".join(report.get("fatal_errors") or report.get("warnings") or ["خطای نامشخص"]))

    raw = read_tabular(path)
    df, _ = coerce_dataframe(raw)
    df = df.drop_duplicates().sort_values(["Date", "Branch_ID", "SKU"]).reset_index(drop=True)
    backup_sales()
    df.to_csv(SALES_FILE, index=False, encoding="utf-8-sig")
    path.unlink(missing_ok=True)

    inflation_note = ""
    if derive_inflation and df["Inflation_Index"].notna().any():
        monthly = df.groupby(df["Date"].dt.strftime("%Y-%m"))["Inflation_Index"].median()
        rates = [{"Month": month, "Monthly_Inflation_Rate": float(rate)} for month, rate in monthly.items()]
        if rates:
            save_inflation(rates)
            inflation_note = "شاخص تورم ماهانه از ستون Inflation_Index داده استخراج و ذخیره شد."

    return {
        "imported_rows": int(len(df)),
        "dropped_duplicates": int(report.get("duplicates", 0)),
        "date_range": report.get("date_range", {}),
        "note": inflation_note,
    }


def load_inflation(sales: pd.DataFrame | None = None) -> tuple[pd.DataFrame, str]:
    """Return monthly inflation rates and a 100-based index."""
    source = ""
    frame = pd.DataFrame()
    if INFLATION_FILE.exists():
        try:
            raw = pd.read_csv(INFLATION_FILE, encoding="utf-8-sig")
            frame, _, _ = normalize_columns(raw)
            if "Month" not in frame.columns or "Monthly_Inflation_Rate" not in frame.columns:
                raise ValueError("ستون‌های Month و Monthly_Inflation_Rate یافت نشد.")
            frame["Monthly_Inflation_Rate"] = frame["Monthly_Inflation_Rate"].map(_to_number)
            frame = frame.dropna(subset=["Month", "Monthly_Inflation_Rate"]).copy()
            frame["Month"] = frame["Month"].astype(str).str.strip().str[:7]
            source = "فایل شاخص تورم"
        except Exception:
            frame = pd.DataFrame()

    if frame.empty and sales is not None and "Inflation_Index" in sales.columns and sales["Inflation_Index"].notna().any():
        monthly = sales.assign(Month=sales["Date"].dt.strftime("%Y-%m")).groupby("Month")["Inflation_Index"].median()
        frame = pd.DataFrame({"Month": monthly.index, "Monthly_Inflation_Rate": monthly.values})
        source = "استخراج‌شده از داده فروش"

    if frame.empty:
        return pd.DataFrame(columns=["Month", "Monthly_Inflation_Rate", "Index", "Month_Label"]), "بدون شاخص تورم"

    frame = frame.sort_values("Month").drop_duplicates("Month").reset_index(drop=True)
    rates = frame["Monthly_Inflation_Rate"].astype(float)
    if float(rates.abs().median()) > 20:
        # The column is likely an index level, not a periodic rate.
        index_values = rates.clip(lower=0.01)
        derived = [float(index_values.iloc[0])]
        for i in range(1, len(index_values)):
            derived.append(max(0.0, (index_values.iloc[i] / index_values.iloc[i - 1] - 1) * 100))
        frame["Monthly_Inflation_Rate"] = derived
        source += " (ستون ورودی به‌عنوان شاخص سطح قیمت تفسیر شد)"

    index = 100.0
    values = []
    for rate in frame["Monthly_Inflation_Rate"]:
        values.append(round(index, 4))
        index *= 1 + float(rate) / 100.0
    frame["Index"] = values
    frame["Month_Label"] = frame["Month"].map(month_label)
    return frame.reset_index(drop=True), source


def save_inflation(rows: list[dict]) -> pd.DataFrame:
    normalized = []
    for item in rows:
        month = _month_key(item.get("month") or item.get("Month") or "")
        rate = _to_number(item.get("rate") if item.get("rate") is not None else item.get("Monthly_Inflation_Rate"))
        if not month or rate is None:
            continue
        normalized.append({"Month": month, "Monthly_Inflation_Rate": rate})
    if not normalized:
        raise ValueError("هیچ ردیف معتبری برای شاخص تورم ارسال نشده است.")
    frame = pd.DataFrame(normalized).sort_values("Month").drop_duplicates("Month")
    if INFLATION_FILE.exists():
        shutil.copy2(INFLATION_FILE, BACKUP_DIR / f"inflation_backup_{datetime.now():%Y%m%d_%H%M%S}.csv")
    frame.to_csv(INFLATION_FILE, index=False, encoding="utf-8-sig")
    result, _ = load_inflation(None)
    return result


def _month_key(value) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = to_english_digits(str(value)).strip()
    match = re.match(r"^(\d{4})[-/.](\d{1,2})", text)
    if not match:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    if not 1 <= month <= 12:
        return None
    if 1200 <= year <= 1600:
        from .jalali import j2g

        gy, gm, _ = j2g(year, month, 1)
        return f"{gy:04d}-{gm:02d}"
    return f"{year:04d}-{month:02d}"


def import_inflation_file(path: Path) -> dict:
    raw = read_tabular(path)
    df, _, _ = normalize_columns(raw)
    if "Month" not in df.columns:
        raise ValueError("ستون Month (ماه) در فایل شاخص تورم یافت نشد.")
    rate_column = "Monthly_Inflation_Rate" if "Monthly_Inflation_Rate" in df.columns else ("Index" if "Index" in df.columns else None)
    if rate_column is None:
        raise ValueError("ستون Monthly_Inflation_Rate یا Index در فایل یافت نشد.")
    rows = []
    for _, row in df.iterrows():
        month = _month_key(row.get("Month"))
        value = _to_number(row.get(rate_column))
        if not month or value is None:
            continue
        rows.append({"month": month, "rate": value, "source_column": rate_column})
    if not rows:
        raise ValueError("ردیف معتبری در فایل شاخص تورم پیدا نشد.")
    if rate_column == "Index":
        levels = sorted(rows, key=lambda r: r["month"])
        derived = []
        for i, item in enumerate(levels):
            if i == 0:
                continue
            previous = levels[i - 1]["rate"]
            rate = ((item["rate"] / previous) - 1) * 100 if previous > 0 else 0.0
            derived.append({"month": item["month"], "rate": max(-50.0, min(300.0, rate))})
        rows = derived
    result = save_inflation(rows)
    return {
        "rows": len(rows),
        "source_column": rate_column,
        "first_month": rows[0]["month"] if rows else None,
        "last_month": rows[-1]["month"] if rows else None,
        "inflation": [
            {"month": str(r["Month"]), "label": str(r["Month_Label"]), "rate": float(r["Monthly_Inflation_Rate"]), "index": float(r["Index"])}
            for _, r in result.iterrows()
        ],
    }


def resolve_index(inflation: pd.DataFrame) -> tuple[dict[str, float], dict[str, float], str | None]:
    """Return month->rate and month->index maps plus the base month."""
    if inflation.empty:
        return {}, {}, None
    rates = {str(row["Month"]): float(row["Monthly_Inflation_Rate"]) for _, row in inflation.iterrows()}
    index = {str(row["Month"]): float(row["Index"]) for _, row in inflation.iterrows()}
    return rates, index, max(index)


def annual_rate(index: dict[str, float], end_month: str) -> float | None:
    months = sorted(k for k in index if k <= end_month)
    if len(months) < 2:
        return None
    latest = months[-1]
    target_idx = max(0, len(months) - 13)
    target = months[target_idx]
    periods = len(months) - 1 - target_idx
    if target == latest or periods <= 0:
        return None
    ratio = index[latest] / index[target]
    return (ratio ** (12 / periods) - 1) * 100


def data_summary() -> dict:
    ensure_data()
    df = read_sales()
    inflation, source = load_inflation(df)
    stat = SALES_FILE.stat()
    last_update = datetime.fromtimestamp(stat.st_mtime)
    first, last = df["Date"].min().date(), df["Date"].max().date()
    monthly = df.assign(Month=df["Date"].dt.strftime("%Y-%m")).groupby("Month").agg(
        revenue=("Quantity", "sum"),
        rows=("Quantity", "size"),
    )
    months = [{"value": m, "label": month_label(m)} for m in sorted(monthly.index)]
    return {
        "rows": int(len(df)),
        "branches": int(df["Branch_ID"].nunique()),
        "skus": int(df["SKU"].nunique()),
        "categories": int(df["Category"].nunique()),
        "date_range": {"from": first.isoformat(), "to": last.isoformat(), "label": f"{format_jalali(first)} تا {format_jalali(last)}", "days": (last - first).days},
        "months": months,
        "last_update": {"iso": last_update.isoformat(timespec="seconds"), "label": format_datetime_label(last_update)},
        "inflation": {
            "source": source,
            "months": len(inflation),
            "latest_month": inflation["Month"].iloc[-1] if not inflation.empty else None,
            "latest_label": inflation["Month_Label"].iloc[-1] if not inflation.empty else None,
            "annual_rate": annual_rate({str(r["Month"]): float(r["Index"]) for _, r in inflation.iterrows()}, max(inflation["Month"])) if not inflation.empty else None,
        },
        "promo_rows": int(((df["Discount"] > 0) | (df["Payment_Type"] == "installment")).sum()),
        "installment_rows": int((df["Payment_Type"] == "installment").sum()),
        "file_mb": round(stat.st_size / (1024 * 1024), 2),
    }


def list_scenarios() -> list[dict]:
    if not SCENARIOS_FILE.exists():
        return []
    try:
        return json.loads(SCENARIOS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_scenario(payload: dict) -> dict:
    scenarios = list_scenarios()
    scenario = {
        "id": uuid.uuid4().hex[:12],
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "created_at_label": format_datetime_label(datetime.now()),
        **payload,
    }
    scenarios.insert(0, scenario)
    SCENARIOS_FILE.write_text(json.dumps(scenarios[:100], ensure_ascii=False, indent=2), encoding="utf-8")
    return scenario


def delete_scenario(scenario_id: str) -> bool:
    scenarios = list_scenarios()
    remaining = [s for s in scenarios if s.get("id") != scenario_id]
    if len(remaining) == len(scenarios):
        return False
    SCENARIOS_FILE.write_text(json.dumps(remaining, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


def reset_demo_data(seed: int = 42) -> dict:
    ensure_dirs()
    backup_sales()
    if str(BASE_DIR) not in sys.path:
        sys.path.insert(0, str(BASE_DIR))
    from generate_mock_data import generate

    result = generate(DATA_DIR, seed=seed)
    return result


def save_upload(content: bytes, filename: str) -> Path:
    ensure_dirs()
    suffix = Path(filename).suffix.lower() or ".csv"
    if suffix not in {".csv", ".xlsx", ".xlsm", ".xls", ".txt"}:
        raise ValueError("فرمت فایل پشتیبانی نمی‌شود. CSV یا Excel (xlsx) بارگذاری کنید.")
    if len(content) > 60 * 1024 * 1024:
        raise ValueError("حجم فایل بیش از ۶۰ مگابایت است.")
    token = uuid.uuid4().hex[:12]
    path = UPLOAD_DIR / f"{token}{suffix}"
    path.write_bytes(content)
    return path
