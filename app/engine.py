"""Zij Retail calculation engine.

All business logic lives here, independent from the web layer, so it can be
tested and replaced without touching the UI. Amounts are in Rial.
"""

from __future__ import annotations

import hashlib
import math
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from . import store
from .jalali import format_datetime_label, format_jalali, format_percent, format_rial, month_label, to_persian_digits

STATUS_LABELS = {
    "GREEN": "سودآور",
    "YELLOW": "اثر کم / ریسک جانشینی",
    "RED": "هدررفت حاشیه سود",
}
QUALITY_LABELS = {
    "Actual": "واقعی",
    "Estimated": "برآوردی",
    "Insufficient Data": "داده ناکافی",
}
BASIS_LABELS = {"nominal": "اسمی", "real": "تعدیل‌شده با تورم"}

CATEGORY_EMOJI = {
    "لبنیات": "🥛",
    "مواد غذایی": "🍚",
    "شوینده": "🧴",
    "بهداشتی": "🧼",
    "نوشیدنی": "🥤",
    "تنقلات": "🍿",
    "هدایا و آرایشی": "🎁",
    "لوازم خانگی و دیجیتال": "🔌",
}
DEFAULT_EMOJI = "🛒"

EVENT_TYPE_LABELS = {
    "discount": "تخفیف نقدی",
    "installment": "فروش قسطی",
}
INSTALLMENT_METHOD_LABELS = {
    "reducing": "متناقص بانکی (PMT)",
    "flat": "ساده بازاری (روی اصل بدهی)",
}

GREEN_CANN_MAX = 0.35
RED_CANN_MIN = 0.50
DEFAULT_FINANCING_RATE = 38.0


def sku_emoji(value, category=None) -> str:
    """Return the SKU emoji, falling back to a category icon."""
    text = "" if value is None else str(value).strip()
    if text and text.lower() not in {"nan", "none", "<na>"}:
        return text
    return CATEGORY_EMOJI.get(str(category), DEFAULT_EMOJI)

_CACHE: dict[str, Any] = {"version": None, "datasets": {}, "events": {}, "elasticity": {}}


def _reset_cache_if_needed() -> None:
    version = store.data_version()
    if _CACHE["version"] != version:
        _CACHE.update({"version": version, "datasets": {}, "events": {}, "elasticity": {}})


def _r(value: float, digits: int = 0) -> float:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return 0.0
    rounded = round(float(value), digits)
    return int(rounded) if digits == 0 else rounded


def _pct(value: float | None, digits: int = 1) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "—"
    return to_persian_digits(f"{value:.{digits}f}") + "٪"


def _annuity_pv_factor(monthly_rate: float, months: int) -> float:
    if months <= 0:
        return 0.0
    if monthly_rate <= 1e-9:
        return float(months)
    return (1.0 - (1.0 + monthly_rate) ** (-months)) / monthly_rate


def _monthly_installment_payment(principal: float, monthly_rate: float, months: int, calc_method: str = "reducing") -> float:
    if months <= 0 or principal <= 0:
        return 0.0
    if monthly_rate <= 1e-9:
        return principal / months
    if calc_method == "flat":
        return principal * (1.0 + monthly_rate * months) / months
    factor = (1.0 + monthly_rate) ** months
    return principal * (monthly_rate * factor) / (factor - 1.0)


def compute_installment_unit_economics(
    list_price: float,
    unit_cost: float,
    discount_pct: float = 0.0,
    months: int = 0,
    down_payment_pct: float = 0.0,
    monthly_rate_pct: float = 0.0,
    platform_fee_pct: float = 0.0,
    default_rate_pct: float = 0.0,
    annual_financing_rate_pct: float = DEFAULT_FINANCING_RATE,
    annual_inflation_pct: float = 35.0,
    calc_method: str = "reducing",
) -> dict[str, float]:
    """Compute cash and Iranian-market installment unit economics with time-value discounting."""
    price = max(0.0, float(list_price))
    cost = max(0.0, float(unit_cost))
    eff_price = price * (1.0 - max(0.0, min(99.9, float(discount_pct))) / 100.0)
    n = max(0, int(months))
    if n <= 0:
        return {
            "effective_price": eff_price,
            "down_payment": eff_price,
            "financed_principal": 0.0,
            "monthly_installment": 0.0,
            "customer_total_paid": eff_price,
            "customer_interest_paid": 0.0,
            "platform_fee": 0.0,
            "default_loss": 0.0,
            "financing_cost": 0.0,
            "total_installment_cost": 0.0,
            "nominal_collected_net": eff_price,
            "pv_inflow": eff_price,
            "pv_customer_cost": eff_price,
            "effective_customer_price_change": (eff_price / price - 1.0) if price > 0 else 0.0,
            "unit_gp_nominal": eff_price - cost,
            "unit_gp_pv": eff_price - cost,
            "breakeven_monthly_rate_pct": 0.0,
        }

    down_share = max(0.0, min(100.0, float(down_payment_pct))) / 100.0
    down_payment = eff_price * down_share
    principal = max(0.0, eff_price - down_payment)
    i_m = max(0.0, float(monthly_rate_pct)) / 100.0
    method = "flat" if str(calc_method).lower() == "flat" else "reducing"
    monthly_pmt = _monthly_installment_payment(principal, i_m, n, method)
    total_installments = monthly_pmt * n
    customer_total_paid = down_payment + total_installments
    customer_interest_paid = max(0.0, total_installments - principal)

    plat_fee = eff_price * max(0.0, float(platform_fee_pct)) / 100.0
    def_share = max(0.0, min(100.0, float(default_rate_pct))) / 100.0
    collect_ratio = 1.0 - def_share
    default_loss = total_installments * def_share
    nominal_collected_net = down_payment + total_installments * collect_ratio - plat_fee

    r_m = (1.0 + max(0.0, float(annual_financing_rate_pct)) / 100.0) ** (1.0 / 12.0) - 1.0
    pi_m = (1.0 + max(0.0, float(annual_inflation_pct)) / 100.0) ** (1.0 / 12.0) - 1.0

    pv_installments = monthly_pmt * collect_ratio * _annuity_pv_factor(r_m, n)
    pv_inflow = down_payment + pv_installments - plat_fee
    financing_cost = max(0.0, total_installments * collect_ratio - pv_installments)
    total_installment_cost = plat_fee + default_loss + financing_cost

    pv_customer_cost = down_payment + monthly_pmt * _annuity_pv_factor(pi_m, n)
    eff_cust_price_change = (pv_customer_cost / price - 1.0) if price > 0 else 0.0

    # Breakeven customer monthly rate where PV inflow equals effective cash price.
    breakeven_rate = 0.0
    if principal > 0 and collect_ratio > 0:
        pv_at_zero = down_payment + (principal / n) * collect_ratio * _annuity_pv_factor(r_m, n) - plat_fee
        if pv_at_zero < eff_price:
            lo, hi = 0.0, 0.25
            for _ in range(36):
                mid = (lo + hi) / 2.0
                pmt_mid = _monthly_installment_payment(principal, mid, n, method)
                pv_mid = down_payment + pmt_mid * collect_ratio * _annuity_pv_factor(r_m, n) - plat_fee
                if pv_mid < eff_price:
                    lo = mid
                else:
                    hi = mid
            breakeven_rate = ((lo + hi) / 2.0) * 100.0

    return {
        "effective_price": eff_price,
        "down_payment": down_payment,
        "financed_principal": principal,
        "monthly_installment": monthly_pmt,
        "customer_total_paid": customer_total_paid,
        "customer_interest_paid": customer_interest_paid,
        "platform_fee": plat_fee,
        "default_loss": default_loss,
        "financing_cost": financing_cost,
        "total_installment_cost": total_installment_cost,
        "nominal_collected_net": nominal_collected_net,
        "pv_inflow": pv_inflow,
        "pv_customer_cost": pv_customer_cost,
        "effective_customer_price_change": eff_cust_price_change,
        "unit_gp_nominal": nominal_collected_net - cost,
        "unit_gp_pv": pv_inflow - cost,
        "breakeven_monthly_rate_pct": breakeven_rate,
    }


def get_dataset(price_basis: str = "nominal", base_month: str | None = None) -> dict:
    """Load sales, attach list prices and inflation-adjusted amount columns."""
    _reset_cache_if_needed()
    basis = "real" if price_basis == "real" else "nominal"
    sales = store.read_sales()
    inflation, inflation_source = store.load_inflation(sales)
    rates, index, latest_index_month = store.resolve_index(inflation)

    data_months = sorted(sales["Month"].unique().tolist()) if "Month" in sales.columns else []
    if not data_months:
        sales["Month"] = sales["Date"].dt.strftime("%Y-%m")
        data_months = sorted(sales["Month"].unique().tolist())

    chosen_base = base_month if base_month in index else None
    if chosen_base is None:
        candidates = [m for m in data_months if m in index]
        chosen_base = candidates[-1] if candidates else (max(index) if index else data_months[-1])

    key = (basis, chosen_base if basis == "real" else "nominal")
    cached = _CACHE["datasets"].get(key)
    if cached is not None:
        return cached

    warnings: list[str] = []
    if not index:
        warnings.append("شاخص تورم در دسترس نیست؛ همه مبالغ به صورت اسمی نمایش داده می‌شوند.")
    base_index_value = index.get(chosen_base) if index else None

    def deflator_for(month: str) -> float:
        if basis != "real" or not index or not base_index_value:
            return 1.0
        eligible = [k for k in index if k <= month]
        month_index = index[eligible[-1]] if eligible else index[min(index)]
        return float(base_index_value) / float(month_index)

    df = sales.copy()
    df["Deflator"] = df["Month"].map(deflator_for).astype(float)
    annual_infl = store.annual_rate(index, max(index)) if index else None
    annual_infl_val = float(annual_infl) if annual_infl is not None else 35.0
    annual_fin_val = max(annual_infl_val, DEFAULT_FINANCING_RATE)

    if "Payment_Type" not in df.columns:
        df["Payment_Type"] = "cash"
    if "Installment_Months" not in df.columns:
        df["Installment_Months"] = 0
    for col in ("Down_Payment_Pct", "Installment_Rate_Pct", "Platform_Fee_Pct", "Default_Rate_Pct"):
        if col not in df.columns:
            df[col] = 0.0
    if "Installment_Method" not in df.columns:
        df["Installment_Method"] = "reducing"

    df["IsDiscountPromo"] = (df["Discount"].fillna(0) > 0) & (df["Discount"].fillna(0) < 100)
    df["IsInstallment"] = (df["Payment_Type"] == "installment") & (df["Installment_Months"].fillna(0) > 0)
    df["IsPromo"] = df["IsDiscountPromo"] | df["IsInstallment"]
    safe_discount = (1 - df["Discount"].fillna(0).clip(upper=99.9) / 100.0)
    df["ListPrice"] = np.where(df["IsDiscountPromo"], df["Selling_Price"] / safe_discount, df["Selling_Price"])
    df["ListPrice"] = df["ListPrice"].fillna(df["Selling_Price"])
    df["SellingPriceAdj"] = df["Selling_Price"] * df["Deflator"]
    df["ListPriceAdj"] = df["ListPrice"] * df["Deflator"]
    df["UnitCostAdj"] = df["Unit_Cost"] * df["Deflator"]
    df["RevenueAdj"] = df["Quantity"] * df["SellingPriceAdj"]
    df["CogsAdj"] = df["Quantity"] * df["UnitCostAdj"]
    df["DiscCostAdj"] = (df["Quantity"] * (df["ListPriceAdj"] - df["SellingPriceAdj"])).clip(lower=0)

    # Default (cash) values: PV revenue equals sticker revenue and installment costs are zero.
    df["PVRevenueAdj"] = df["RevenueAdj"]
    df["NominalCollectedAdj"] = df["RevenueAdj"]
    df["FinancingCostAdj"] = 0.0
    df["PlatformFeeAdj"] = 0.0
    df["DefaultLossAdj"] = 0.0
    df["InstallmentCostAdj"] = 0.0

    inst_mask = df["IsInstallment"]
    if inst_mask.any():
        plan_cols = [
            "Discount", "Installment_Months", "Down_Payment_Pct",
            "Installment_Rate_Pct", "Platform_Fee_Pct", "Default_Rate_Pct", "Installment_Method",
        ]
        inst_plans = df.loc[inst_mask, plan_cols].drop_duplicates()
        pv_ratio = pd.Series(1.0, index=df.index, dtype=float)
        nom_ratio = pd.Series(1.0, index=df.index, dtype=float)
        fin_ratio = pd.Series(0.0, index=df.index, dtype=float)
        fee_ratio = pd.Series(0.0, index=df.index, dtype=float)
        def_ratio = pd.Series(0.0, index=df.index, dtype=float)
        for _, prow in inst_plans.iterrows():
            econ = compute_installment_unit_economics(
                list_price=1.0,
                unit_cost=0.0,
                discount_pct=float(prow["Discount"] or 0.0),
                months=int(prow["Installment_Months"] or 0),
                down_payment_pct=float(prow["Down_Payment_Pct"] or 0.0),
                monthly_rate_pct=float(prow["Installment_Rate_Pct"] or 0.0),
                platform_fee_pct=float(prow["Platform_Fee_Pct"] or 0.0),
                default_rate_pct=float(prow["Default_Rate_Pct"] or 0.0),
                annual_financing_rate_pct=annual_fin_val,
                annual_inflation_pct=annual_infl_val,
                calc_method=str(prow["Installment_Method"] or "reducing"),
            )
            match = inst_mask
            for c in plan_cols:
                match = match & (df[c] == prow[c])
            pv_ratio.loc[match] = econ["pv_inflow"]
            nom_ratio.loc[match] = econ["nominal_collected_net"]
            fin_ratio.loc[match] = econ["financing_cost"]
            fee_ratio.loc[match] = econ["platform_fee"]
            def_ratio.loc[match] = econ["default_loss"]

        base_list_rev = df.loc[inst_mask, "Quantity"] * df.loc[inst_mask, "ListPriceAdj"]
        df.loc[inst_mask, "PVRevenueAdj"] = base_list_rev * pv_ratio.loc[inst_mask]
        df.loc[inst_mask, "NominalCollectedAdj"] = base_list_rev * nom_ratio.loc[inst_mask]
        df.loc[inst_mask, "FinancingCostAdj"] = base_list_rev * fin_ratio.loc[inst_mask]
        df.loc[inst_mask, "PlatformFeeAdj"] = base_list_rev * fee_ratio.loc[inst_mask]
        df.loc[inst_mask, "DefaultLossAdj"] = base_list_rev * def_ratio.loc[inst_mask]
        df.loc[inst_mask, "InstallmentCostAdj"] = (
            df.loc[inst_mask, "FinancingCostAdj"]
            + df.loc[inst_mask, "PlatformFeeAdj"]
            + df.loc[inst_mask, "DefaultLossAdj"]
        )

    df["GPAdj"] = df["PVRevenueAdj"] - df["CogsAdj"]
    df["NominalGPAdj"] = df["NominalCollectedAdj"] - df["CogsAdj"]

    dataset = {
        "sales": df,
        "inflation": inflation,
        "inflation_source": inflation_source,
        "rates": rates,
        "index": index,
        "base_month": chosen_base,
        "base_index": base_index_value,
        "latest_index_month": latest_index_month,
        "basis": basis,
        "warnings": warnings,
        "min_date": df["Date"].min().date(),
        "max_date": df["Date"].max().date(),
        "months": data_months,
    }
    _CACHE["datasets"][key] = dataset
    return dataset


def _weighted(series_weighted: pd.Series, weights: pd.Series, fallback: pd.Series) -> pd.Series:
    valid = weights > 0
    result = fallback.copy()
    result.loc[valid] = series_weighted.loc[valid] / weights.loc[valid]
    return result


def _weekday_baselines(days: pd.DataFrame) -> tuple[dict[int, float], float, int]:
    if days.empty:
        return {}, 0.0, 0
    qty = days["qty"]
    overall = float(np.median(qty)) if len(qty) else 0.0
    weekdays = qty.groupby(days.index.weekday).median().to_dict()
    return {int(k): float(v) for k, v in weekdays.items()}, overall, int(len(days))


def _event_status(
    net_profit_impact: float,
    incremental_units: float,
    cannibalization_rate: float | None,
    data_quality: str,
) -> tuple[str, str]:
    if data_quality == "Insufficient Data":
        return "YELLOW", "داده کافی برای نتیجه‌گیری قابل اتکا وجود ندارد."
    cann = cannibalization_rate if cannibalization_rate is not None else 0.0
    if incremental_units > 0 and net_profit_impact > 0 and cann < GREEN_CANN_MAX:
        return "GREEN", "فروش افزایشی و سود خالص افزایشی مثبت با ریسک جانشینی پایین."
    if cann >= RED_CANN_MIN:
        return "YELLOW", "افزایش فروش دوره تخفیف عمدتاً با جلو افتادن خرید دوره بعد همراه است."
    if net_profit_impact < 0:
        return "RED", "کاهش سود خالص بدون شواهد کافی از فروش افزایشی پایدار."
    return "YELLOW", "اثر مالی محدود یا شواهد ناکافی برای دسته‌بندی قطعی."


def _explanation(event: dict) -> str:
    status = event["status"]
    lift = event.get("incremental_units", 0) / max(event.get("expected_units", 0), 1) * 100
    net = format_rial(event.get("net_profit_impact", 0), compact=True)
    cann = event.get("cannibalization_rate")
    is_inst = event.get("event_type") == "installment"
    if is_inst:
        months = to_persian_digits(int(event.get("installment_months") or 0))
        inst_cost = format_rial(event.get("installment_cost", 0), compact=True)
        nom_gp = format_rial(event.get("nominal_gross_profit", 0), compact=True)
        pv_gp = format_rial(event.get("promo_gross_profit", 0), compact=True)
        if status == "GREEN":
            return (
                f"طرح قسطی {months} ماهه فروش دوره را حدود {_pct(lift)} نسبت به مبنا افزایش داد. "
                f"با وجود هزینه زمانی و کارمزد اقساط ({inst_cost})، ارزش حال سود خالص افزایشی {net} برآورد می‌شود و طرح سودآور است."
            )
        if status == "RED":
            return (
                f"سود ناخالص اسمی روی کاغذ {nom_gp} بوده، اما پس از کسر هزینه تأمین مالی، کارمزد پلتفرم و ریسک نکول ({inst_cost})، "
                f"سود واقعی ارزش‌حال‌شده به {pv_gp} افت کرده و اثر خالص بر سود {net} است (نشت حاشیه سود پنهان در فروش قسطی)."
            )
        if event.get("data_quality") == "Insufficient Data":
            return (
                "در بازه قبل یا بعد از این کمپین قسطی، داده کافی برای برآورد فروش مبنا و افت پس از دوره وجود ندارد. "
                "نتیجه با برچسب «داده ناکافی» نمایش داده می‌شود."
            )
        if cann is not None and cann >= GREEN_CANN_MAX:
            return (
                f"فروش در طرح قسطی {months} ماهه رشد داشت، اما بخش قابل توجهی از آن جلو افتادن خریدهای دوره بعد است "
                f"(نرخ جانشینی {_pct(cann * 100)}). اثر خالص پس از هزینه اقساط ({inst_cost}) برابر {net} است."
            )
        return (
            f"طرح قسطی {months} ماهه پس از کسر هزینه تأمین مالی و کارمزد ({inst_cost}) اثر خالص {net} ایجاد کرده است؛ "
            "برای بهبود حاشیه سود واقعی، افزایش پیش‌پرداخت یا تعدیل نرخ اقساط بررسی شود."
        )

    if status == "GREEN":
        return (
            f"حجم فروش دوره تخفیف حدود {_pct(lift)} نسبت به برآورد مبنا افزایش یافت و پس از کسر "
            f"اثر جانشینی، سود خالص افزایشی {net} ایجاد شد. این تخفیف با داده فعلی سودآور ارزیابی می‌شود."
        )
    if status == "RED":
        return (
            f"افزایش فروش قابل اتکایی مشاهده نشد و هزینه تخفیف، سود ناخالص را جبران نکرد. "
            f"اثر خالص این تخفیف {net} بر سود است؛ شواهد معتبری از فروش افزایشی پایدار وجود ندارد."
        )
    if event.get("data_quality") == "Insufficient Data":
        return (
            "در بازه قبل یا بعد از این تخفیف، داده کافی برای برآورد فروش مبنا و افت پس از دوره وجود ندارد. "
            "نتیجه با برچسب «داده ناکافی» نمایش داده می‌شود و نباید مبنای تصمیم قطعی باشد."
        )
    if cann is not None and cann >= GREEN_CANN_MAX:
        return (
            f"فروش دوره تخفیف افزایش یافت، اما افت فروش پس از دوره نشان می‌دهد بخشی از تقاضا جلو افتاده است "
            f"(نرخ جانشینی برآوردی {_pct(cann * 100)}). سود خالص افزایشی {net} است؛ برای اثبات اثر پایدار، "
            "دوره کوتاه‌تر یا درصد پایین‌تر پیشنهاد می‌شود."
        )
    return (
        f"اثر خالص این تخفیف {net} برآورد می‌شود و شواهد برای قرار گرفتن آن در دسته کاملاً سودآور کافی نیست. "
        "پیشنهاد می‌شود با درصد تخفیف کمتر و دوره محدودتر آزمون شود."
    )


def _recommendation(event: dict) -> str:
    status = event["status"]
    if event.get("event_type") == "installment":
        if status == "GREEN":
            return "تداوم طرح قسطی با ساختار فعلی پیش‌پرداخت و پایش سهم مهاجرت خریداران نقدی."
        if status == "RED":
            return "کاهش تعداد اقساط، افزایش پیش‌پرداخت (حداقل ۲۵ تا ۳۰٪) یا انتقال کارمزد به نرخ سود ماهانه مشتری."
        if event.get("data_quality") == "Insufficient Data":
            return "تکمیل داده قبل و بعد از کمپین قسطی و اجرای پایلوت کنترل‌شده."
        return "تنظیم مجدد مدت اقساط و کارمزد پلتفرم در شبیه‌ساز قسطی پیش از تمدید طرح."

    if status == "GREEN":
        return "تکرار سناریوی فعلی با پایش نرخ جانشینی و موجودی."
    if status == "RED":
        return "حذف تخفیف یا کاهش شدید درصد تخفیف و بازبینی قیمت پایه."
    if event.get("data_quality") == "Insufficient Data":
        return "تکمیل داده قبل و بعد از دوره و اجرای آزمون کنترل‌شده."
    return "کوتاه‌کردن دوره، کاهش درصد تخفیف و سنجش فروش پس از پروموشن."


def build_events(price_basis: str = "nominal", base_month: str | None = None) -> list[dict]:
    _reset_cache_if_needed()
    ds = get_dataset(price_basis, base_month)
    key = (ds["basis"], ds["base_month"] if ds["basis"] == "real" else "nominal")
    if key in _CACHE["events"]:
        return _CACHE["events"][key]

    sales = ds["sales"]
    index = ds["index"]
    global_dates = pd.date_range(ds["min_date"], ds["max_date"], freq="D")
    events: list[dict] = []

    group_cols = ["SKU", "Branch_Cluster"]
    for (sku, cluster), g in sales.groupby(group_cols, sort=False):
        g = g.copy()
        g["_list_w"] = g["Quantity"] * g["ListPriceAdj"]
        g["_cost_w"] = g["Quantity"] * g["UnitCostAdj"]
        g["_sell_w"] = g["Quantity"] * g["SellingPriceAdj"]
        g["_inst_months_w"] = g["Quantity"] * g["Installment_Months"]
        g["_down_w"] = g["Quantity"] * g["Down_Payment_Pct"]
        g["_rate_w"] = g["Quantity"] * g["Installment_Rate_Pct"]
        g["_fee_w"] = g["Quantity"] * g["Platform_Fee_Pct"]
        g["_def_w"] = g["Quantity"] * g["Default_Rate_Pct"]
        daily = g.groupby("Date").agg(
            qty=("Quantity", "sum"),
            revenue=("RevenueAdj", "sum"),
            pv_revenue=("PVRevenueAdj", "sum"),
            cogs=("CogsAdj", "sum"),
            gp=("GPAdj", "sum"),
            nominal_gp=("NominalGPAdj", "sum"),
            disc_cost=("DiscCostAdj", "sum"),
            inst_cost=("InstallmentCostAdj", "sum"),
            financing_cost=("FinancingCostAdj", "sum"),
            plat_fee=("PlatformFeeAdj", "sum"),
            def_loss=("DefaultLossAdj", "sum"),
            promo=("IsPromo", "max"),
            is_installment=("IsInstallment", "max"),
            discount=("Discount", "max"),
            inst_months_w=("_inst_months_w", "sum"),
            inst_months_max=("Installment_Months", "max"),
            down_w=("_down_w", "sum"),
            rate_w=("_rate_w", "sum"),
            fee_w=("_fee_w", "sum"),
            def_w=("_def_w", "sum"),
            list_w=("_list_w", "sum"),
            cost_w=("_cost_w", "sum"),
            sell_w=("_sell_w", "sum"),
            list_mean=("ListPriceAdj", "mean"),
            cost_mean=("UnitCostAdj", "mean"),
            sell_mean=("SellingPriceAdj", "mean"),
            row_count=("Quantity", "size"),
        )
        daily = daily.reindex(global_dates)
        daily.index.name = "Date"
        for column in (
            "qty", "revenue", "pv_revenue", "cogs", "gp", "nominal_gp", "disc_cost",
            "inst_cost", "financing_cost", "plat_fee", "def_loss",
            "inst_months_w", "inst_months_max", "down_w", "rate_w", "fee_w", "def_w",
            "list_w", "cost_w", "sell_w", "row_count",
        ):
            daily[column] = daily[column].fillna(0.0)
        daily["promo"] = daily["promo"].fillna(False).astype(bool)
        daily["is_installment"] = daily["is_installment"].fillna(False).astype(bool)
        daily["discount"] = daily["discount"].fillna(0.0)
        for column in ("list_mean", "cost_mean", "sell_mean"):
            daily[column] = daily[column].ffill().bfill().fillna(0.0)
        daily["list_price"] = _weighted(daily["list_w"], daily["qty"], daily["list_mean"])
        daily["cost_price"] = _weighted(daily["cost_w"], daily["qty"], daily["cost_mean"])
        daily["sell_price"] = _weighted(daily["sell_w"], daily["qty"], daily["sell_mean"])

        promo_dates = list(daily.index[daily["promo"]])
        if not promo_dates:
            continue
        runs: list[tuple[pd.Timestamp, pd.Timestamp]] = []
        run_start = prev = promo_dates[0]
        prev_inst = bool(daily.loc[prev, "is_installment"])
        for current in promo_dates[1:]:
            curr_inst = bool(daily.loc[current, "is_installment"])
            if (current - prev).days <= 1 and curr_inst == prev_inst:
                prev = current
            else:
                runs.append((run_start, prev))
                run_start = prev = current
                prev_inst = curr_inst
        runs.append((run_start, prev))

        emoji_values = g["Emoji"].dropna().astype(str) if "Emoji" in g.columns else []
        meta = {
            "sku": str(sku),
            "cluster": str(cluster),
            "product_name": str(g["Product_Name"].iloc[0]),
            "category": str(g["Category"].iloc[0]),
            "emoji": sku_emoji(emoji_values.iloc[0] if len(emoji_values) else None, g["Category"].iloc[0]),
            "branches": sorted(g["Branch_ID"].astype(str).unique().tolist()),
            "branch_names": sorted(g["Branch_Name"].astype(str).unique().tolist()),
        }

        for run_start_ts, run_end_ts in runs:
            if (run_end_ts - run_start_ts).days + 1 < 3:
                continue
            promo_slice = daily.loc[run_start_ts:run_end_ts]
            if promo_slice["promo"].sum() == 0:
                continue
            event_days = len(promo_slice)
            units = float(promo_slice["qty"].sum())
            revenue = float(promo_slice["revenue"].sum())
            pv_revenue = float(promo_slice["pv_revenue"].sum())
            gp = float(promo_slice["gp"].sum())
            nominal_gp = float(promo_slice["nominal_gp"].sum())
            disc_cost = float(promo_slice["disc_cost"].sum())
            inst_cost = float(promo_slice["inst_cost"].sum())
            financing_cost = float(promo_slice["financing_cost"].sum())
            platform_fee_cost = float(promo_slice["plat_fee"].sum())
            default_loss_cost = float(promo_slice["def_loss"].sum())
            is_installment_event = bool(promo_slice["is_installment"].any())
            event_type = "installment" if is_installment_event else "discount"

            list_price = float(promo_slice["list_w"].sum() / units) if units > 0 else float(promo_slice["list_mean"].mean())
            cost_price = float(promo_slice["cost_w"].sum() / units) if units > 0 else float(promo_slice["cost_mean"].mean())
            selling_price = revenue / units if units > 0 else float(promo_slice["sell_mean"].mean())
            discount_pct = float((promo_slice["discount"] * promo_slice["qty"]).sum() / units) if units > 0 else float(promo_slice.loc[promo_slice["promo"], "discount"].mean())
            if not discount_pct and not is_installment_event:
                discount_pct = float(promo_slice.loc[promo_slice["promo"], "discount"].median())

            if is_installment_event:
                if units > 0:
                    inst_months = int(round(float(promo_slice["inst_months_w"].sum() / units)))
                    down_pct = float(promo_slice["down_w"].sum() / units)
                    inst_rate_pct = float(promo_slice["rate_w"].sum() / units)
                    plat_fee_pct = float(promo_slice["fee_w"].sum() / units)
                    def_rate_pct = float(promo_slice["def_w"].sum() / units)
                else:
                    inst_months = int(promo_slice["inst_months_max"].max())
                    down_pct = inst_rate_pct = plat_fee_pct = def_rate_pct = 0.0
                raw_slice = g[(g["Date"] >= run_start_ts) & (g["Date"] <= run_end_ts) & (g["IsInstallment"])]
                inst_method = str(raw_slice["Installment_Method"].mode().iloc[0]) if not raw_slice.empty else "reducing"
            else:
                inst_months = 0
                down_pct = inst_rate_pct = plat_fee_pct = def_rate_pct = 0.0
                inst_method = "reducing"

            pre_start = run_start_ts - pd.Timedelta(days=28)
            pre_end = run_start_ts - pd.Timedelta(days=1)
            post_baseline_start = run_end_ts + pd.Timedelta(days=15)
            post_baseline_end = run_end_ts + pd.Timedelta(days=42)
            baseline_days_df = daily.loc[pre_start:pre_end]
            baseline_days_df = baseline_days_df[~baseline_days_df["promo"]]
            if post_baseline_start <= daily.index.max():
                post_baseline = daily.loc[post_baseline_start:post_baseline_end]
                post_baseline = post_baseline[~post_baseline["promo"]]
                baseline_days_df = pd.concat([baseline_days_df, post_baseline])
            baseline_days = len(baseline_days_df)
            weekday_baseline, overall_baseline, _ = _weekday_baselines(baseline_days_df)
            if not weekday_baseline:
                fallback = daily[~daily["promo"]]
                weekday_baseline, overall_baseline, _ = _weekday_baselines(fallback)
            if overall_baseline <= 0:
                overall_baseline = float(daily["qty"].median())

            expected_units = sum(weekday_baseline.get(ts.weekday(), overall_baseline) for ts in promo_slice.index)
            baseline_daily = expected_units / max(event_days, 1)

            post_end = min(run_end_ts + pd.Timedelta(days=14), daily.index.max())
            post_days = 0
            post_shortfall = 0.0
            if post_end > run_end_ts:
                post_dates = pd.date_range(run_end_ts + pd.Timedelta(days=1), post_end, freq="D")
                post_days = len(post_dates)
                post_expected = sum(weekday_baseline.get(ts.weekday(), overall_baseline) for ts in post_dates)
                post_actual = float(daily.loc[post_dates, "qty"].sum())
                post_shortfall = max(0.0, post_expected - post_actual)

            incremental_units = units - expected_units
            cannibalized_units = min(max(incremental_units, 0.0), post_shortfall)
            cann_rate = (cannibalized_units / incremental_units) if incremental_units > 0 else None
            unit_margin = max(0.0, list_price - cost_price)
            baseline_gp = expected_units * unit_margin
            incremental_gp = gp - baseline_gp
            cannibalization_impact = cannibalized_units * unit_margin
            net_profit_impact = incremental_gp - cannibalization_impact

            if baseline_days >= 21 and post_days >= 10:
                data_quality = "Actual"
            elif baseline_days >= 7 and post_days >= 5:
                data_quality = "Estimated"
            else:
                data_quality = "Insufficient Data"

            status, status_reason = _event_status(net_profit_impact, incremental_units, cann_rate, data_quality)

            start_date = run_start_ts.date()
            end_date = run_end_ts.date()
            event = {
                "id": hashlib.sha1(f"{sku}|{cluster}|{start_date.isoformat()}".encode("utf-8")).hexdigest()[:12],
                **meta,
                "event_type": event_type,
                "event_type_label": EVENT_TYPE_LABELS[event_type],
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "start_label": format_jalali(start_date),
                "end_label": format_jalali(end_date),
                "duration_days": int(event_days),
                "discount_pct": _r(discount_pct, 1),
                "installment_months": int(inst_months),
                "down_payment_pct": _r(down_pct, 1),
                "installment_rate_pct": _r(inst_rate_pct, 2),
                "platform_fee_pct": _r(plat_fee_pct, 2),
                "default_rate_pct": _r(def_rate_pct, 2),
                "installment_method": inst_method,
                "installment_method_label": INSTALLMENT_METHOD_LABELS.get(inst_method, inst_method),
                "promo_units": _r(units),
                "promo_revenue": _r(revenue),
                "pv_revenue": _r(pv_revenue),
                "promo_gross_profit": _r(gp),
                "nominal_gross_profit": _r(nominal_gp),
                "nominal_vs_pv_gap": _r(nominal_gp - gp),
                "discount_cost": _r(disc_cost),
                "installment_cost": _r(inst_cost),
                "financing_cost": _r(financing_cost),
                "platform_fee_cost": _r(platform_fee_cost),
                "default_loss_cost": _r(default_loss_cost),
                "expected_units": _r(expected_units),
                "baseline_daily_units": _r(baseline_daily, 2),
                "incremental_units": _r(incremental_units),
                "incremental_sales_value": _r(incremental_units * list_price),
                "cannibalized_units": _r(cannibalized_units),
                "cannibalization_rate": _r(cann_rate, 4) if cann_rate is not None else None,
                "cannibalization_impact": _r(cannibalization_impact),
                "gross_margin_pct": _r((gp / pv_revenue * 100) if pv_revenue > 0 else 0.0, 1),
                "incremental_gross_profit": _r(incremental_gp),
                "net_profit_impact": _r(net_profit_impact),
                "status": status,
                "status_label": STATUS_LABELS[status],
                "status_reason": status_reason,
                "data_quality": data_quality,
                "data_quality_label": QUALITY_LABELS[data_quality],
                "list_price": _r(list_price),
                "selling_price": _r(selling_price),
                "unit_cost": _r(cost_price),
                "baseline_days": int(baseline_days),
                "post_days": int(post_days),
                "post_shortfall_units": _r(post_shortfall),
                "explanation": "",
                "recommendation": "",
                "price_basis": ds["basis"],
                "base_month": ds["base_month"] if ds["basis"] == "real" else None,
                "currency": "ریال",
                "trace": {
                    "baseline_method": "میانه فروش همان روز هفته در ۲۸ روز قبل و روزهای ۱۵ تا ۴۲ بعد (بدون روزهای تخفیف)",
                    "baseline_days": int(baseline_days),
                    "post_days": int(post_days),
                    "source_rows": int(promo_slice["row_count"].sum()),
                    "index_base_month": ds["base_month"] if ds["basis"] == "real" else None,
                    "price_basis": ds["basis"],
                },
            }
            event["explanation"] = _explanation(event)
            event["recommendation"] = _recommendation(event)

            # Price elasticity observation: quantity vs *real* price change.
            start_month = start_date.strftime("%Y-%m")
            end_month = end_date.strftime("%Y-%m")
            start_index = _nearest_index(index, start_month)
            end_index = _nearest_index(index, end_month)
            inflation_during = (end_index / start_index - 1) if start_index and end_index else 0.0
            if is_installment_event:
                real_price_change = 0.0
                qty_change = incremental_units / expected_units if expected_units > 0 else None
                elasticity_obs = None
                event["installment_lift_pct"] = _r((qty_change or 0) * 100, 1)
            else:
                # Real value of the temporary price cut: the same inflation applies to
                # the no-promotion counterfactual, so relative real change is -d/(1+i).
                real_price_change = -(event["discount_pct"] / 100) / (1 + inflation_during)
                qty_change = incremental_units / expected_units if expected_units > 0 else None
                elasticity_obs = (qty_change / real_price_change) if real_price_change < -0.01 and qty_change is not None else None
                event["installment_lift_pct"] = None
            event["real_price_change_pct"] = _r(real_price_change * 100, 2)
            event["qty_change_pct"] = _r((qty_change or 0) * 100, 2)
            event["elasticity_observation"] = _r(min(-0.2, max(-8.0, elasticity_obs)), 2) if elasticity_obs is not None else None

            series = _event_series(daily, run_start_ts, run_end_ts, weekday_baseline, overall_baseline)
            event["series"] = series
            events.append(event)

    events = _attach_elasticity(events)
    events.sort(key=lambda item: (item["start_date"], item["sku"]), reverse=True)
    _CACHE["events"][key] = events
    return events


def _nearest_index(index: dict[str, float], month: str) -> float | None:
    if not index:
        return None
    eligible = [k for k in index if k <= month]
    if eligible:
        return index[eligible[-1]]
    return index[min(index)]


def _event_series(daily: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, weekday_baseline: dict[int, float], fallback: float) -> list[dict]:
    from_date = max(daily.index.min(), start - pd.Timedelta(days=21))
    to_date = min(daily.index.max(), end + pd.Timedelta(days=21))
    dates = pd.date_range(from_date, to_date, freq="D")
    series = []
    for ts in dates:
        row = daily.loc[ts]
        if ts < start:
            phase = "before"
        elif ts > end:
            phase = "after"
        else:
            phase = "promo"
        series.append({
            "date": ts.date().isoformat(),
            "date_label": format_jalali(ts),
            "units": _r(row["qty"]),
            "gross_profit": _r(row["gp"]),
            "discount_pct": _r(row["discount"], 1),
            "expected_units": _r(weekday_baseline.get(ts.weekday(), fallback), 2),
            "phase": phase,
        })
    return series


def _attach_elasticity(events: list[dict]) -> list[dict]:
    by_sku: dict[str, list[float]] = {}
    by_category: dict[str, list[float]] = {}
    for event in events:
        obs = event.get("elasticity_observation")
        if obs is None:
            continue
        by_sku.setdefault(event["sku"], []).append(float(obs))
        by_category.setdefault(event["category"], []).append(float(obs))

    category_median = {cat: float(np.median(vals)) for cat, vals in by_category.items() if vals}
    _CACHE["elasticity"] = {}

    for event in events:
        values = by_sku.get(event["sku"], [])
        if len(values) >= 2:
            value = float(np.median(values))
            source = "تخمین از تاریخچه"
        elif event["category"] in category_median:
            value = category_median[event["category"]]
            source = "میانه دسته کالایی"
        else:
            value = -2.2
            source = "پیش‌فرض"
        value = float(min(-0.2, max(-8.0, value)))
        event["elasticity"] = _r(value, 2)
        event["elasticity_source"] = source
        _CACHE["elasticity"][event["sku"]] = {"elasticity": _r(value, 2), "source": source, "observations": len(values)}
    return events


def _month_bounds(month: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    start = pd.Timestamp(f"{month}-01")
    end = start + pd.offsets.MonthEnd(1)
    return start, end


def available_months(price_basis: str = "nominal", base_month: str | None = None) -> list[dict]:
    ds = get_dataset(price_basis, base_month)
    return [{"value": m, "label": month_label(m)} for m in ds["months"]]


def resolve_period(date_from: str | None, date_to: str | None, months: list[dict]) -> tuple[str | None, str | None]:
    if not months:
        return None, None
    values = [m["value"] for m in months]
    to_value = date_to if date_to in values else values[-1]
    if date_from in values:
        from_value = date_from
    else:
        index = values.index(to_value)
        from_value = values[max(0, index - 5)]
    if from_value > to_value:
        from_value, to_value = to_value, from_value
    return from_value, to_value


def filter_events(
    events: list[dict],
    date_from: str | None = None,
    date_to: str | None = None,
    category: str | None = None,
    sku: str | None = None,
    cluster: str | None = None,
    discount_min: float | None = None,
    discount_max: float | None = None,
    status: str | None = None,
    search: str | None = None,
    event_type: str | None = None,
) -> list[dict]:
    result = []
    for event in events:
        month = event["start_date"][:7]
        if date_from and month < date_from:
            continue
        if date_to and month > date_to:
            continue
        if category and event["category"] != category:
            continue
        if sku and event["sku"] != sku:
            continue
        if cluster and event["cluster"] != cluster:
            continue
        if event_type and event.get("event_type", "discount") != event_type:
            continue
        if discount_min is not None and event["discount_pct"] < discount_min:
            continue
        if discount_max is not None and event["discount_pct"] > discount_max:
            continue
        if status and event["status"] != status:
            continue
        if search:
            haystack = f"{event['sku']} {event['product_name']} {event['cluster']} {event['category']}".lower()
            if search.lower() not in haystack:
                continue
        result.append(event)
    return result


def compute_kpis(events: list[dict]) -> dict:
    total_discount = sum(e["discount_cost"] for e in events)
    total_installment_cost = sum(e.get("installment_cost", 0.0) for e in events)
    total_promo_cost = total_discount + total_installment_cost
    leakage = sum(max(0.0, -e["net_profit_impact"]) for e in events if e["status"] == "RED")
    incremental_units = sum(max(0.0, e["incremental_units"]) for e in events)
    cann_units = sum(e["cannibalized_units"] for e in events)
    cann_rate = (cann_units / incremental_units) if incremental_units > 0 else None
    recovery = sum(max(0.0, -e["net_profit_impact"]) for e in events if e["status"] == "RED")
    recovery += sum(e["cannibalization_impact"] for e in events if e["status"] == "YELLOW")
    counts = {status: sum(1 for e in events if e["status"] == status) for status in ("GREEN", "YELLOW", "RED")}
    installment_events = sum(1 for e in events if e.get("event_type") == "installment")
    total_events = len(events)
    return {
        "total_discount": _r(total_discount),
        "total_installment_cost": _r(total_installment_cost),
        "total_promo_cost": _r(total_promo_cost),
        "margin_leakage": _r(leakage),
        "cannibalization_rate": _r(cann_rate, 4) if cann_rate is not None else None,
        "potential_recovery": _r(recovery),
        "total_events": total_events,
        "installment_events": installment_events,
        "discount_events": total_events - installment_events,
        "green_count": counts["GREEN"],
        "yellow_count": counts["YELLOW"],
        "red_count": counts["RED"],
        "green_share": _r(counts["GREEN"] / total_events * 100, 1) if total_events else 0.0,
        "red_share": _r(counts["RED"] / total_events * 100, 1) if total_events else 0.0,
        "yellow_share": _r(counts["YELLOW"] / total_events * 100, 1) if total_events else 0.0,
        "net_profit_impact_total": _r(sum(e["net_profit_impact"] for e in events)),
        "incremental_sales_units": _r(incremental_units),
    }


METHODOLOGY = {
    "revenue": "درآمد = تعداد فروش × قیمت فروش",
    "gross_profit": "سود ناخالص = درآمد (یا ارزش حال دریافتی در فروش قسطی) − بهای تمام‌شده کالای فروش‌رفته",
    "discount_cost": "هزینه تخفیف = تعداد فروش × (قیمت فهرست − قیمت فروش)",
    "installment_pmt": "محاسبه قسط بازار ایران: در روش متناقص بانکی (PMT) روی مانده پس از پیش‌پرداخت محاسبه می‌شود؛ در روش ساده بازاری کل بدهی با سود ماهانه ضربدر تعداد اقساط تقسیم بر N می‌گردد.",
    "installment_pv": "ارزش حال فروش قسطی = پیش‌پرداخت − کارمزد پلتفرم/درگاه + مجموع اقساط آینده با کسر ریسک نکول و تنزیل‌شده با نرخ هزینه سرمایه ماهانه فروشگاه.",
    "installment_cannibalization": "مهاجرت نقدی به قسطی: درصدی از مشتریان پایه که در حالت عادی نقدی می‌خریدند، در صورت ارائه طرح قسطی به پرداخت قسطی مهاجرت کرده و هزینه تأمین مالی و کارمزد به فروشگاه تحمیل می‌کنند.",
    "baseline": "فروش مبنا = میانه فروش همان روز هفته در ۲۸ روز قبل و روزهای ۱۵ تا ۴۲ پس از پروموشن، بدون روزهای پروموشن. فروش افزایشی = فروش دوره طرح − فروش مبنا.",
    "cannibalization": "جانشینی زمانی = کاهش فروش ۱۴ روز پس از دوره طرح نسبت به فروش مبنا، محدود به مقدار فروش افزایشی دوره.",
    "net_profit_impact": "اثر سود خالص = (سود ناخالص اقتصادی دوره − سود ناخالص مبنا) − (واحدهای جانشین‌شده × حاشیه سود واحد)",
    "inflation": "ارزش واقعی = ارزش اسمی × (شاخص دوره پایه ÷ شاخص دوره جاری). تغییر قیمت واقعی تخفیف = درصد تخفیف اسمی ÷ (۱ + تورم دوره)؛ تورم، ارزش واقعی تخفیف را کاهش می‌دهد.",
    "elasticity": "کشش قیمتی = درصد تغییر تعداد ÷ درصد تغییر قیمت واقعی. مقدار از تاریخچه تخمین زده می‌شود و در شبیه‌ساز قابل ویرایش است.",
    "simulator": "شبیه‌ساز در دو حالت تخفیف نقدی و فروش قسطی (BNPL/اقساطی) نقطه بهینه سود افزایشی خالص ارزش‌حال‌شده را با محدودیت موجودی پیدا می‌کند.",
    "inflation_adjusted_profit": "سود تعدیل‌شده = سود اسمی ÷ (۱ + نرخ تورم دوره).",
    "status": "سبز: فروش افزایشی و سود خالص مثبت با جانشینی کمتر از ۳۵٪ | زرد: اثر محدود، جانشینی بالا یا شواهد ناکافی | قرمز: کاهش سود خالص بدون شواهد معتبر از فروش افزایشی پایدار.",
    "traceability": "در هر تحلیل، بازه داده، تعداد روزهای مبنا، شاخص تورم مبنا و روش محاسبه ثبت می‌شود.",
    "causality": "نتایج تحلیل گذشته، رابطه همبستگی را نشان می‌دهند و برای اثبات قطعی علیت باید آزمون گروه آزمایش و کنترل طراحی شود.",
    "currency": "تمام مبالغ به ریال ایران هستند.",
}


def leaks_payload(
    price_basis: str = "nominal",
    base_month: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    category: str | None = None,
    sku: str | None = None,
    cluster: str | None = None,
    discount_min: float | None = None,
    discount_max: float | None = None,
    status: str | None = None,
    search: str | None = None,
    event_type: str | None = None,
) -> dict:
    ds = get_dataset(price_basis, base_month)
    months = [{"value": m, "label": month_label(m)} for m in ds["months"]]
    date_from, date_to = resolve_period(date_from, date_to, months)
    events = build_events(price_basis, base_month)
    filtered = filter_events(events, date_from, date_to, category, sku, cluster, discount_min, discount_max, status, search, event_type)
    kpis = compute_kpis(filtered)
    rows = []
    for event in filtered:
        row = {
            key: event[key]
            for key in (
                "id", "sku", "product_name", "emoji", "category", "cluster", "event_type", "event_type_label",
                "start_date", "end_date", "start_label", "end_label", "duration_days", "discount_pct",
                "installment_months", "down_payment_pct", "installment_rate_pct", "platform_fee_pct",
                "default_rate_pct", "installment_method", "installment_method_label",
                "promo_units", "promo_revenue", "pv_revenue", "promo_gross_profit", "nominal_gross_profit",
                "nominal_vs_pv_gap", "gross_margin_pct", "discount_cost", "installment_cost",
                "financing_cost", "platform_fee_cost", "default_loss_cost",
                "expected_units", "incremental_units", "incremental_sales_value",
                "cannibalized_units", "cannibalization_rate", "net_profit_impact",
                "incremental_gross_profit", "status", "status_label", "data_quality",
                "data_quality_label", "explanation", "recommendation", "elasticity",
                "list_price", "selling_price", "unit_cost", "baseline_days", "post_days",
            )
        }
        rows.append(row)
    data_as_of = max((e["end_date"] for e in filtered), default=None)
    return {
        "kpis": kpis,
        "rows": rows,
        "count": len(rows),
        "price_basis": ds["basis"],
        "base_month": ds["base_month"] if ds["basis"] == "real" else None,
        "base_month_label": month_label(ds["base_month"]) if ds["base_month"] else None,
        "period": {
            "from": date_from,
            "to": date_to,
            "from_label": month_label(date_from) if date_from else "—",
            "to_label": month_label(date_to) if date_to else "—",
        },
        "data_as_of": data_as_of,
        "data_as_of_label": format_jalali(data_as_of) if data_as_of else "—",
        "warnings": ds["warnings"],
        "methodology": METHODOLOGY,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def get_event(event_id: str, price_basis: str = "nominal", base_month: str | None = None) -> dict | None:
    events = build_events(price_basis, base_month)
    for event in events:
        if event["id"] == event_id:
            return event
    return None


def overview_payload(
    price_basis: str = "nominal",
    base_month: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict:
    ds = get_dataset(price_basis, base_month)
    months = [{"value": m, "label": month_label(m)} for m in ds["months"]]
    date_from, date_to = resolve_period(date_from, date_to, months)
    sales = ds["sales"]
    mask = (sales["Month"] >= date_from) & (sales["Month"] <= date_to)
    scoped = sales[mask]
    monthly = scoped.groupby("Month").agg(
        revenue=("RevenueAdj", "sum"),
        gross_profit=("GPAdj", "sum"),
        discount_cost=("DiscCostAdj", "sum"),
        installment_cost=("InstallmentCostAdj", "sum"),
        units=("Quantity", "sum"),
    ).reset_index()
    monthly["label"] = monthly["Month"].map(month_label)
    events = filter_events(build_events(price_basis, base_month), date_from, date_to)
    kpis = compute_kpis(events)
    status_counts = {status: sum(1 for e in events if e["status"] == status) for status in ("GREEN", "YELLOW", "RED")}
    top_leaks = sorted(events, key=lambda e: e["net_profit_impact"])[:5]
    category_discounts = (
        scoped[scoped["IsPromo"]]
        .assign(PromoCostAdj=lambda frame: frame["DiscCostAdj"] + frame["InstallmentCostAdj"])
        .groupby("Category")["PromoCostAdj"]
        .sum()
        .sort_values(ascending=False)
        .head(6)
    )
    monthly_events = {}
    for event in events:
        month = event["start_date"][:7]
        monthly_events[month] = monthly_events.get(month, 0) + 1
    series = []
    for _, row in monthly.iterrows():
        series.append({
            "month": row["Month"],
            "label": row["label"],
            "revenue": _r(row["revenue"]),
            "gross_profit": _r(row["gross_profit"]),
            "discount_cost": _r(row["discount_cost"]),
            "installment_cost": _r(row["installment_cost"]),
            "promo_cost": _r(row["discount_cost"] + row["installment_cost"]),
            "units": _r(row["units"]),
            "events": monthly_events.get(row["Month"], 0),
        })
    total_revenue = float(scoped["RevenueAdj"].sum())
    total_gp = float(scoped["GPAdj"].sum())
    return {
        "period": {
            "from": date_from,
            "to": date_to,
            "from_label": month_label(date_from) if date_from else "—",
            "to_label": month_label(date_to) if date_to else "—",
        },
        "price_basis": ds["basis"],
        "base_month": ds["base_month"] if ds["basis"] == "real" else None,
        "base_month_label": month_label(ds["base_month"]) if ds["basis"] == "real" else None,
        "totals": {
            "revenue": _r(total_revenue),
            "gross_profit": _r(total_gp),
            "gross_margin_pct": _r(total_gp / total_revenue * 100, 1) if total_revenue else 0.0,
            "discount_cost": _r(float(scoped["DiscCostAdj"].sum())),
            "installment_cost": _r(float(scoped["InstallmentCostAdj"].sum())),
            "units": _r(float(scoped["Quantity"].sum())),
            "events": len(events),
        },
        "kpis": kpis,
        "status_counts": status_counts,
        "monthly": series,
        "categories": [
            {"category": str(cat), "discount_cost": _r(float(value))}
            for cat, value in category_discounts.items()
        ],
        "top_leaks": [
            {
                key: event[key]
                for key in (
                    "id", "sku", "product_name", "emoji", "category", "cluster", "event_type",
                    "event_type_label", "installment_months", "start_label", "discount_pct",
                    "net_profit_impact", "status", "status_label", "data_quality_label",
                )
            }
            for event in top_leaks
        ],
        "data_as_of": max((e["end_date"] for e in events), default=None),
        "warnings": ds["warnings"],
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def meta_payload(price_basis: str = "nominal", base_month: str | None = None) -> dict:
    ds = get_dataset(price_basis, base_month)
    summary = store.data_summary()
    sales = ds["sales"]
    sku_frame = (
        sales.groupby(["SKU", "Product_Name", "Category"], as_index=False)["Date"].max()
    )
    emoji_map: dict[str, str] = {}
    if "Emoji" in sales.columns:
        emoji_map = (
            sales.dropna(subset=["Emoji"]).drop_duplicates("SKU").set_index("SKU")["Emoji"].astype(str).to_dict()
        )
    skus = [
        {
            "value": str(row["SKU"]),
            "label": f"{row['Product_Name']} ({row['SKU']})",
            "name": str(row["Product_Name"]),
            "category": str(row["Category"]),
            "emoji": sku_emoji(emoji_map.get(str(row["SKU"])), row["Category"]),
        }
        for _, row in sku_frame.sort_values(["Category", "Product_Name"]).iterrows()
    ]
    branches = [
        {"value": str(row["Branch_ID"]), "label": f"{row['Branch_Name']} ({row['Branch_ID']})", "cluster": str(row["Branch_Cluster"])}
        for _, row in sales[["Branch_ID", "Branch_Name", "Branch_Cluster"]].drop_duplicates().sort_values("Branch_ID").iterrows()
    ]
    clusters = sorted(sales["Branch_Cluster"].dropna().astype(str).unique().tolist())
    categories = sorted(sales["Category"].dropna().astype(str).unique().tolist())
    inflation_rows = []
    if not ds["inflation"].empty:
        for _, row in ds["inflation"].iterrows():
            inflation_rows.append({
                "month": str(row["Month"]),
                "label": str(row["Month_Label"]),
                "rate": float(row["Monthly_Inflation_Rate"]),
                "index": float(row["Index"]),
            })
    index_values = ds["index"]
    annual = store.annual_rate(index_values, max(index_values)) if index_values else None
    return {
        "summary": summary,
        "months": [{"value": m, "label": month_label(m)} for m in ds["months"]],
        "categories": categories,
        "skus": skus,
        "clusters": clusters,
        "branches": branches,
        "inflation": {
            "source": ds["inflation_source"],
            "rows": inflation_rows,
            "base_month": ds["base_month"],
            "base_month_label": month_label(ds["base_month"]) if ds["base_month"] else None,
            "annual_rate": _r(annual, 1) if annual is not None else None,
            "has_index": bool(index_values),
        },
        "thresholds": {"green_cannibalization_max": GREEN_CANN_MAX * 100, "red_cannibalization_min": RED_CANN_MIN * 100},
        "labels": {"status": STATUS_LABELS, "quality": QUALITY_LABELS, "basis": BASIS_LABELS},
        "methodology": METHODOLOGY,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def estimate_elasticity_for_sku(sku: str) -> dict:
    events = build_events("nominal")
    if sku in _CACHE.get("elasticity", {}):
        return _CACHE["elasticity"][sku]
    values = [e["elasticity_observation"] for e in events if e["sku"] == sku and e.get("elasticity_observation") is not None]
    if values:
        value = float(np.median(values))
        return {"elasticity": _r(min(-0.2, max(-8.0, value)), 2), "source": "تخمین از تاریخچه", "observations": len(values)}
    return {"elasticity": -2.2, "source": "پیش‌فرض", "observations": 0}


def simulator_defaults(sku: str, cluster: str | None = None) -> dict:
    ds = get_dataset("nominal")
    sales = ds["sales"]
    scope = sales[sales["SKU"] == sku]
    if scope.empty:
        raise ValueError("کالای انتخاب‌شده در داده فروش یافت نشد.")
    if cluster:
        scoped_cluster = scope[scope["Branch_Cluster"] == cluster]
        if not scoped_cluster.empty:
            scope = scoped_cluster
        cluster = str(scope["Branch_Cluster"].iloc[-1])
    else:
        cluster = str(scope["Branch_Cluster"].mode().iloc[0])
    # Price, inventory and baseline describe the resolved cluster; otherwise the
    # same SKU returns different plans depending on whether a cluster is passed.
    scoped_cluster = scope[scope["Branch_Cluster"] == cluster]
    if not scoped_cluster.empty:
        scope = scoped_cluster

    latest_date = scope["Date"].max()
    last30 = scope[scope["Date"] > latest_date - pd.Timedelta(days=30)]
    last90 = scope[scope["Date"] > latest_date - pd.Timedelta(days=90)]
    recent_regular = last30[(last30["Discount"] == 0) & (~last30["IsInstallment"]) & (last30["Quantity"] > 0)]
    price_source = recent_regular if not recent_regular.empty else last30
    price = float(np.median(price_source["Selling_Price"])) if not price_source.empty else 0.0
    cost = float(np.median(price_source["Unit_Cost"])) if not price_source.empty else 0.0

    latest_rows = scope[scope["Date"] == latest_date]
    inventory = float(latest_rows["Inventory"].sum()) if not latest_rows.empty else 0.0
    if inventory <= 0:
        inventory = float(scope.tail(30)["Inventory"].median() or 0.0)

    baseline_source = last90
    if cluster:
        baseline_source = last90[last90["Branch_Cluster"] == cluster]
    if baseline_source.empty:
        baseline_source = last90
    non_promo = baseline_source[(baseline_source["Discount"] == 0) & (~baseline_source["IsInstallment"])]
    daily_units = non_promo.groupby("Date")["Quantity"].sum() if not non_promo.empty else baseline_source.groupby("Date")["Quantity"].sum()
    baseline_daily = float(np.median(daily_units)) if len(daily_units) else 0.0
    if baseline_daily <= 0:
        baseline_daily = float(non_promo["Quantity"].mean() or 0.0)

    events = build_events("nominal")
    sku_events = [e for e in events if e["sku"] == sku and e["data_quality"] != "Insufficient Data"]
    discount_values = [e["discount_pct"] for e in sku_events if e.get("event_type") != "installment"]
    inst_events = [e for e in sku_events if e.get("event_type") == "installment"]
    green_cann = [e["cannibalization_rate"] for e in sku_events if e["status"] == "GREEN" and e.get("cannibalization_rate") is not None]
    all_cann = [e["cannibalization_rate"] for e in sku_events if e.get("cannibalization_rate") is not None]
    traditional = float(np.median(discount_values)) if discount_values else 15.0
    if green_cann:
        cann_rate = float(np.median(green_cann) * 100)
    elif all_cann:
        cann_rate = float(np.median(all_cann) * 100)
    else:
        cann_rate = 20.0
    # Planning assumes normal execution; pull-forward extremes flagged by the
    # leak radar (above the GREEN threshold) must not set the default scenario.
    cann_rate = min(GREEN_CANN_MAX * 100, max(0.0, cann_rate))
    elasticity = estimate_elasticity_for_sku(sku)
    index_values = ds["index"]
    annual = store.annual_rate(index_values, max(index_values)) if index_values else None
    if annual is None:
        annual = 35.0
    financing_rate = max(float(annual), DEFAULT_FINANCING_RATE)

    green_inst = [e for e in inst_events if e["status"] == "GREEN"]
    inst_ref = green_inst[0] if green_inst else (inst_events[0] if inst_events else None)
    default_months = int(inst_ref["installment_months"]) if inst_ref else 6
    default_down = float(inst_ref["down_payment_pct"]) if inst_ref else 25.0
    default_rate = float(inst_ref["installment_rate_pct"]) if inst_ref else 2.0
    default_fee = float(inst_ref["platform_fee_pct"]) if inst_ref else 0.0
    default_def = float(inst_ref["default_rate_pct"]) if inst_ref else 1.0
    default_method = str(inst_ref.get("installment_method") or "reducing") if inst_ref else "reducing"
    default_lift = float(inst_ref.get("installment_lift_pct") or 22.0) if inst_ref else (24.0 if price >= 5_000_000 else 16.0)
    default_lift = min(60.0, max(8.0, default_lift))

    category = str(scope["Category"].iloc[-1])
    emoji_values = scope["Emoji"].dropna().astype(str) if "Emoji" in scope.columns else []
    emoji = sku_emoji(emoji_values.iloc[-1] if len(emoji_values) else None, category)

    return {
        "sku": sku,
        "cluster": cluster,
        "category": category,
        "emoji": emoji,
        "product_name": str(scope["Product_Name"].iloc[-1]),
        "price": _r(price),
        "unit_cost": _r(cost),
        "inventory": _r(inventory),
        "baseline_daily_units": _r(baseline_daily, 2),
        "elasticity": elasticity["elasticity"],
        "elasticity_source": elasticity["source"],
        "elasticity_observations": elasticity["observations"],
        "traditional_discount": _r(traditional, 1),
        "cannibalization_rate": _r(cann_rate, 1),
        "inflation_rate": _r(annual, 1),
        "financing_rate": _r(financing_rate, 1),
        "installment_months": default_months,
        "down_payment_pct": _r(default_down, 1),
        "installment_rate_pct": _r(default_rate, 2),
        "platform_fee_pct": _r(default_fee, 2),
        "default_rate_pct": _r(default_def, 2),
        "installment_method": default_method,
        "installment_lift_pct": _r(default_lift, 1),
        "cash_cannibalization_rate": 35.0,
        "duration_days": 14,
        "baseline_sample_days": int(len(daily_units)),
        "has_installment_history": bool(inst_events),
        "data_as_of": latest_date.date().isoformat(),
        "data_as_of_label": format_jalali(latest_date),
        "currency": "ریال",
    }


def _scenario(params: dict, discount_pct: float) -> dict:
    price = float(params["price"])
    cost = float(params["unit_cost"])
    inventory = max(0.0, float(params["inventory"]))
    duration = int(params["duration_days"])
    elasticity = float(params["elasticity"])
    annual_inflation = float(params["inflation_rate"])
    cann_rate = float(params["cannibalization_rate"]) / 100.0
    baseline_daily = max(0.0, float(params["baseline_daily_units"]))

    nominal_change = -discount_pct / 100.0
    inflation_period = (1 + annual_inflation / 100.0) ** (duration / 365.0) - 1
    # Inflation applies to the no-promotion counterfactual as well; the real
    # price cut relative to that counterfactual is the discounted nominal cut.
    real_change = nominal_change / (1 + inflation_period)
    multiplier = max(0.08, 1 + elasticity * real_change)
    baseline_units = baseline_daily * duration
    predicted_volume = baseline_units * multiplier
    sold = min(predicted_volume, inventory) if inventory > 0 else 0.0
    selling_price = price * (1 - discount_pct / 100.0)
    revenue = sold * selling_price
    cogs = sold * cost
    gross_profit = revenue - cogs
    discount_cost = sold * (price - selling_price)
    incremental_units = max(0.0, sold - baseline_units)
    cannibalized_units = incremental_units * cann_rate
    unit_margin = max(0.0, price - cost)
    cannibalization_impact = cannibalized_units * unit_margin
    baseline_sold = min(baseline_units, inventory) if inventory > 0 else 0.0
    baseline_profit = baseline_sold * unit_margin
    net_incremental_profit = (gross_profit - baseline_profit) - cannibalization_impact
    real_net_incremental = net_incremental_profit / (1 + inflation_period)
    real_gross_profit = gross_profit / (1 + inflation_period)
    fulfillment = (sold / predicted_volume * 100) if predicted_volume > 0 else 100.0
    if inventory <= 0:
        stock_level = "red"
    elif predicted_volume > inventory:
        stock_level = "red"
    elif predicted_volume > inventory / 1.25:
        stock_level = "yellow"
    else:
        stock_level = "green"
    return {
        "discount_pct": _r(discount_pct, 1),
        "predicted_volume": _r(predicted_volume),
        "sold_volume": _r(sold),
        "revenue": _r(revenue),
        "cogs": _r(cogs),
        "gross_profit": _r(gross_profit),
        "gross_margin_pct": _r(gross_profit / revenue * 100, 1) if revenue > 0 else 0.0,
        "discount_cost": _r(discount_cost),
        "incremental_units": _r(incremental_units),
        "cannibalized_units": _r(cannibalized_units),
        "cannibalization_impact": _r(cannibalization_impact),
        "net_incremental_profit": _r(net_incremental_profit),
        "real_net_incremental_profit": _r(real_net_incremental),
        "real_gross_profit": _r(real_gross_profit),
        "net_profit": _r(gross_profit - cannibalization_impact),
        "demand_multiplier": _r(multiplier, 3),
        "real_price_change_pct": _r(real_change * 100, 2),
        "fulfillment_pct": _r(min(100.0, fulfillment), 1),
        "stock_level": stock_level,
        "stockout": bool(predicted_volume > inventory and inventory >= 0),
    }


def _stock_level(predicted_volume: float, inventory: float) -> str:
    if inventory <= 0 or predicted_volume > inventory:
        return "red"
    if predicted_volume > inventory / 1.25:
        return "yellow"
    return "green"


def _installment_scenario(
    params: dict,
    months: int,
    down_payment_pct: float,
    monthly_rate_pct: float,
    platform_fee_pct: float,
    default_rate_pct: float,
    calc_method: str,
    inst_discount_pct: float = 0.0,
    ref_months: int | None = None,
    ref_down_pct: float | None = None,
) -> dict:
    if months <= 0:
        cash = _scenario(params, inst_discount_pct)
        cash.update({
            "installment_months": 0,
            "down_payment_pct": 100.0,
            "installment_rate_pct": 0.0,
            "platform_fee_pct": 0.0,
            "default_rate_pct": 0.0,
            "installment_method": calc_method,
            "installment_units": 0,
            "cash_units": cash["sold_volume"],
            "installment_share_pct": 0.0,
            "pv_revenue": cash["revenue"],
            "nominal_gross_profit": cash["gross_profit"],
            "nominal_net_incremental_profit": cash["net_incremental_profit"],
            "financing_cost": 0,
            "platform_fee_cost": 0,
            "default_loss_cost": 0,
            "installment_cost": 0,
            "unit_economics": compute_installment_unit_economics(
                params["price"], params["unit_cost"], discount_pct=inst_discount_pct, months=0
            ),
        })
        return cash

    price = float(params["price"])
    cost = float(params["unit_cost"])
    inventory = max(0.0, float(params["inventory"]))
    duration = int(params["duration_days"])
    elasticity = float(params["elasticity"])
    annual_inflation = float(params["inflation_rate"])
    annual_financing = float(params["financing_rate"])
    cann_rate = float(params["cannibalization_rate"]) / 100.0
    cash_cann_rate = float(params["cash_cannibalization_rate"]) / 100.0
    baseline_daily = max(0.0, float(params["baseline_daily_units"]))
    base_lift = max(0.0, float(params["installment_lift_pct"])) / 100.0

    econ = compute_installment_unit_economics(
        list_price=price,
        unit_cost=cost,
        discount_pct=inst_discount_pct,
        months=months,
        down_payment_pct=down_payment_pct,
        monthly_rate_pct=monthly_rate_pct,
        platform_fee_pct=platform_fee_pct,
        default_rate_pct=default_rate_pct,
        annual_financing_rate_pct=annual_financing,
        annual_inflation_pct=annual_inflation,
        calc_method=calc_method,
    )

    inflation_period = (1 + annual_inflation / 100.0) ** (duration / 365.0) - 1
    real_change = econ["effective_customer_price_change"] / (1 + inflation_period)
    if real_change >= 0:
        price_factor = max(0.15, 1.0 + elasticity * real_change)
    else:
        # Dampened inflation-arbitrage bonus so we don't double-count the explicit installment lift.
        price_factor = max(0.15, 1.0 + 0.35 * elasticity * real_change)

    r_m = max(1, ref_months or months)
    r_d = down_payment_pct if ref_down_pct is None else ref_down_pct
    tenor_scale = min(1.35, max(0.55, math.sqrt(months / r_m)))
    down_scale = min(1.25, max(0.50, (1.0 - down_payment_pct / 100.0) / max(0.15, 1.0 - r_d / 100.0)))
    eff_lift = base_lift * tenor_scale * down_scale
    multiplier = max(0.08, price_factor * (1.0 + eff_lift))

    baseline_units = baseline_daily * duration
    predicted_volume = baseline_units * multiplier
    sold = min(predicted_volume, inventory) if inventory > 0 else 0.0

    incremental_units = max(0.0, sold - baseline_units)
    base_sold = min(sold, baseline_units)
    installment_units = incremental_units + base_sold * cash_cann_rate
    cash_units = max(0.0, sold - installment_units)

    eff_cash_price = econ["effective_price"]
    cash_rev = cash_units * eff_cash_price
    inst_nom_rev = installment_units * econ["nominal_collected_net"]
    inst_pv_rev = installment_units * econ["pv_inflow"]

    nominal_revenue = cash_rev + inst_nom_rev
    pv_revenue = cash_rev + inst_pv_rev
    cogs = sold * cost
    nominal_gp = nominal_revenue - cogs
    pv_gp = pv_revenue - cogs

    financing_cost = installment_units * econ["financing_cost"]
    platform_fee_cost = installment_units * econ["platform_fee"]
    default_loss_cost = installment_units * econ["default_loss"]
    installment_cost = financing_cost + platform_fee_cost + default_loss_cost
    discount_cost = sold * max(0.0, price - eff_cash_price)

    unit_margin = max(0.0, price - cost)
    cannibalized_units = incremental_units * cann_rate
    cannibalization_impact = cannibalized_units * unit_margin
    baseline_sold = min(baseline_units, inventory) if inventory > 0 else 0.0
    baseline_profit = baseline_sold * unit_margin

    net_incremental_profit = (pv_gp - baseline_profit) - cannibalization_impact
    nominal_net_incremental_profit = (nominal_gp - baseline_profit) - cannibalization_impact
    real_net_incremental = net_incremental_profit / (1 + inflation_period)
    real_gross_profit = pv_gp / (1 + inflation_period)
    fulfillment = (sold / predicted_volume * 100) if predicted_volume > 0 else 100.0
    stock_level = _stock_level(predicted_volume, inventory)

    return {
        "discount_pct": _r(inst_discount_pct, 1),
        "installment_months": int(months),
        "down_payment_pct": _r(down_payment_pct, 1),
        "installment_rate_pct": _r(monthly_rate_pct, 2),
        "platform_fee_pct": _r(platform_fee_pct, 2),
        "default_rate_pct": _r(default_rate_pct, 2),
        "installment_method": calc_method,
        "predicted_volume": _r(predicted_volume),
        "sold_volume": _r(sold),
        "installment_units": _r(installment_units),
        "cash_units": _r(cash_units),
        "installment_share_pct": _r((installment_units / sold * 100) if sold > 0 else 0.0, 1),
        "revenue": _r(nominal_revenue),
        "pv_revenue": _r(pv_revenue),
        "cogs": _r(cogs),
        "gross_profit": _r(pv_gp),
        "nominal_gross_profit": _r(nominal_gp),
        "gross_margin_pct": _r(pv_gp / pv_revenue * 100, 1) if pv_revenue > 0 else 0.0,
        "discount_cost": _r(discount_cost),
        "financing_cost": _r(financing_cost),
        "platform_fee_cost": _r(platform_fee_cost),
        "default_loss_cost": _r(default_loss_cost),
        "installment_cost": _r(installment_cost),
        "incremental_units": _r(incremental_units),
        "cannibalized_units": _r(cannibalized_units),
        "cannibalization_impact": _r(cannibalization_impact),
        "net_incremental_profit": _r(net_incremental_profit),
        "nominal_net_incremental_profit": _r(nominal_net_incremental_profit),
        "real_net_incremental_profit": _r(real_net_incremental),
        "real_gross_profit": _r(real_gross_profit),
        "net_profit": _r(pv_gp - cannibalization_impact),
        "demand_multiplier": _r(multiplier, 3),
        "real_price_change_pct": _r(real_change * 100, 2),
        "fulfillment_pct": _r(min(100.0, fulfillment), 1),
        "stock_level": stock_level,
        "stockout": bool(predicted_volume > inventory and inventory >= 0),
        "unit_economics": {k: _r(v, 2) if "pct" in k or "change" in k else _r(v) for k, v in econ.items()},
    }


def _run_installment_simulation(cleaned: dict) -> dict:
    ref_months = int(cleaned["installment_months"])
    ref_down = float(cleaned["down_payment_pct"])
    ref_rate = float(cleaned["installment_rate_pct"])
    ref_fee = float(cleaned["platform_fee_pct"])
    ref_def = float(cleaned["default_rate_pct"])
    calc_method = cleaned["installment_method"]
    inst_discount = float(cleaned["installment_discount_pct"])

    no_discount = _installment_scenario(cleaned, 0, 100.0, 0.0, 0.0, 0.0, calc_method, 0.0)
    traditional = _installment_scenario(cleaned, 0, 100.0, 0.0, 0.0, 0.0, calc_method, cleaned["discount_pct"])
    selected = _installment_scenario(
        cleaned, ref_months, ref_down, ref_rate, ref_fee, ref_def, calc_method, inst_discount,
        ref_months=ref_months, ref_down_pct=ref_down,
    )

    tenors = [0, 2, 3, 4, 6, 9, 12, 15, 18]
    if ref_months not in tenors:
        tenors = sorted(set(tenors + [ref_months]))
    curve = []
    for m in tenors:
        pt = _installment_scenario(
            cleaned, m, ref_down if m > 0 else 100.0, ref_rate if m > 0 else 0.0,
            ref_fee if m > 0 else 0.0, ref_def if m > 0 else 0.0, calc_method,
            inst_discount if m > 0 else 0.0, ref_months=ref_months, ref_down_pct=ref_down,
        )
        curve.append({
            "months": m,
            "label": "نقدی" if m == 0 else f"{to_persian_digits(m)} قسط",
            "net_incremental_profit": pt["net_incremental_profit"],
            "nominal_net_incremental_profit": pt["nominal_net_incremental_profit"],
            "real_net_incremental_profit": pt["real_net_incremental_profit"],
            "predicted_volume": pt["predicted_volume"],
            "installment_cost": pt["installment_cost"],
        })

    # Optimize Iranian installment structure: search practical tenors, down-payments & customer monthly rates.
    best_score = (no_discount["net_incremental_profit"], 0, 100.0, 0.0)
    best_scenario = no_discount
    best_cfg = {"months": 0, "down_payment_pct": 100.0, "installment_rate_pct": 0.0}
    rate_grid = sorted({0.0, 1.5, 2.0, 2.5, 3.0, round(ref_rate, 2)})
    down_grid = sorted({0.0, 15.0, 25.0, 30.0, 40.0, round(ref_down, 1)})
    month_grid = sorted({3, 4, 6, 9, 12, ref_months})
    for m in month_grid:
        for dp in down_grid:
            for rt in rate_grid:
                cand = _installment_scenario(
                    cleaned, m, dp, rt, ref_fee, ref_def, calc_method, inst_discount,
                    ref_months=ref_months, ref_down_pct=ref_down,
                )
                score = (cand["net_incremental_profit"], -m, dp, -rt)
                if score > best_score:
                    best_score = score
                    best_scenario = cand
                    best_cfg = {"months": m, "down_payment_pct": dp, "installment_rate_pct": rt}

    use_cash = best_cfg["months"] == 0
    if use_cash:
        rec_label = "فروش نقدی بدون قسط (۰ قسط)"
    else:
        dp_str = f"{best_cfg['down_payment_pct']:.0f}"
        rt_str = f"{best_cfg['installment_rate_pct']:.1f}"
        rec_label = (
            f"{to_persian_digits(best_cfg['months'])} قسط · "
            f"پیش‌پرداخت {to_persian_digits(dp_str)}٪ · "
            f"سود ماهانه {to_persian_digits(rt_str)}٪"
        )

    stock_copy = {
        "green": {"label": "موجودی کافی", "message": "موجودی انبار برای پوشش تقاضای طرح قسطی کافی است."},
        "yellow": {"label": "نزدیک به حد ریسک", "message": "موجودی انبار نزدیک به حد ریسک است؛ پیش از اجرای فروش قسطی، تأمین مجدد را بررسی کنید."},
        "red": {"label": "احتمال کمبود موجودی", "message": "تقاضای پیش‌بینی‌شده از موجودی قابل فروش بیشتر است و احتمال Stock-out وجود دارد."},
    }
    stock_info = stock_copy[best_scenario["stock_level"]]
    stock_alert = {
        "level": best_scenario["stock_level"],
        "label": stock_info["label"],
        "message": stock_info["message"],
        "predicted_volume": best_scenario["predicted_volume"],
        "inventory": _r(cleaned["inventory"]),
        "coverage_pct": _r((cleaned["inventory"] / best_scenario["predicted_volume"] * 100) if best_scenario["predicted_volume"] > 0 else 100.0, 1),
    }

    comparison = [
        {"label": "نقدی بدون طرح", "key": "no_discount", **no_discount},
        {"label": "تخفیف نقدی سنتی", "key": "traditional", **traditional},
        {"label": "طرح قسطی انتخابی", "key": "selected", **selected},
        {"label": "پیشنهاد بهینه زیج", "key": "recommended", **best_scenario},
    ]

    return {
        "sale_mode": "installment",
        "inputs": cleaned,
        "curve": curve,
        "recommended_discount": 0.0,
        "recommended_plan": {
            "months": best_cfg["months"],
            "down_payment_pct": best_cfg["down_payment_pct"],
            "installment_rate_pct": best_cfg["installment_rate_pct"],
            "platform_fee_pct": ref_fee,
            "default_rate_pct": ref_def,
            "installment_method": calc_method,
            "use_cash_instead": use_cash,
            "label": rec_label,
        },
        "recommended": best_scenario,
        "selected": selected,
        "traditional": traditional,
        "no_discount": no_discount,
        "comparison": comparison,
        "stock_alert": stock_alert,
        "inflation_period_pct": _r(((1 + cleaned["inflation_rate"] / 100) ** (cleaned["duration_days"] / 365) - 1) * 100, 2),
        "baseline": {
            "daily_units": _r(cleaned["baseline_daily_units"], 2),
            "units": _r(cleaned["baseline_daily_units"] * cleaned["duration_days"]),
            "profit": _r(no_discount["gross_profit"]),
            "unit_margin": _r(max(0, cleaned["price"] - cleaned["unit_cost"])),
        },
        "assumptions": [
            "ارزش حال جریان اقساط با نرخ هزینه سرمایه سالانه فروشگاه تنزیل شده و بهای تمام‌شده در زمان خرید لحاظ می‌شود.",
            "قسط ماهانه طبق الگوی انتخابی (متناقص بانکی PMT یا ساده بازاری) روی مانده پس از پیش‌پرداخت محاسبه می‌شود.",
            f"درصد مهاجرت خریداران نقدی پایه به قسطی ({_pct(cleaned['cash_cannibalization_rate'], 0)}) در هزینه تأمین مالی و کارمزد منظور شده است.",
            "تورم دوره از دید مشتری بر ارزش واقعی اقساط اثر می‌گذارد و نرخ سود بالا از طریق کشش قیمتی تقاضا را تعدیل می‌کند.",
            "فروش موثر به موجودی قابل فروش محدود می‌شود.",
        ],
        "methodology": METHODOLOGY,
        "currency": "ریال",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def run_simulation(params: dict) -> dict:
    sale_mode = str(params.get("sale_mode") or "discount").strip().lower()
    if sale_mode not in {"discount", "installment"}:
        sale_mode = "discount"

    cleaned = {
        "sale_mode": sale_mode,
        "price": float(params.get("price") or 0),
        "unit_cost": float(params.get("unit_cost") or 0),
        "inventory": float(params.get("inventory") or 0),
        "discount_pct": float(params.get("discount_pct") or 0),
        "elasticity": float(params.get("elasticity") if params.get("elasticity") is not None else -2.2),
        "inflation_rate": float(params.get("inflation_rate") or 0),
        "cannibalization_rate": float(params.get("cannibalization_rate") or 0),
        "duration_days": int(params.get("duration_days") or 14),
        "baseline_daily_units": float(params.get("baseline_daily_units") or 0),
        "installment_months": int(params.get("installment_months") or 6),
        "down_payment_pct": float(params.get("down_payment_pct") if params.get("down_payment_pct") is not None else 25.0),
        "installment_rate_pct": float(params.get("installment_rate_pct") if params.get("installment_rate_pct") is not None else 2.0),
        "platform_fee_pct": float(params.get("platform_fee_pct") if params.get("platform_fee_pct") is not None else 0.0),
        "default_rate_pct": float(params.get("default_rate_pct") if params.get("default_rate_pct") is not None else 1.0),
        "financing_rate": float(params.get("financing_rate") if params.get("financing_rate") is not None else DEFAULT_FINANCING_RATE),
        "installment_lift_pct": float(params.get("installment_lift_pct") if params.get("installment_lift_pct") is not None else 20.0),
        "cash_cannibalization_rate": float(params.get("cash_cannibalization_rate") if params.get("cash_cannibalization_rate") is not None else 35.0),
        "installment_discount_pct": float(params.get("installment_discount_pct") or 0.0),
        "installment_method": "flat" if str(params.get("installment_method") or "reducing").lower() == "flat" else "reducing",
    }
    if cleaned["price"] <= 0:
        raise ValueError("قیمت فروش باید بزرگ‌تر از صفر باشد.")
    if cleaned["unit_cost"] < 0:
        raise ValueError("بهای تمام‌شده نمی‌تواند منفی باشد.")
    if cleaned["inventory"] < 0:
        raise ValueError("موجودی نمی‌تواند منفی باشد.")
    if not -12 <= cleaned["elasticity"] <= -0.1:
        raise ValueError("کشش قیمتی باید بین ۰٫۱- و ۱۲- باشد.")
    if not 0 <= cleaned["inflation_rate"] <= 300:
        raise ValueError("نرخ تورم سالانه باید بین ۰ تا ۳۰۰ درصد باشد.")
    if not 0 <= cleaned["cannibalization_rate"] <= 100:
        raise ValueError("نرخ جانشینی باید بین ۰ تا ۱۰۰ درصد باشد.")
    if not 1 <= cleaned["duration_days"] <= 90:
        raise ValueError("مدت پروموشن باید بین ۱ تا ۹۰ روز باشد.")
    if cleaned["baseline_daily_units"] < 0:
        raise ValueError("تقاضای پایه روزانه نمی‌تواند منفی باشد.")
    cleaned["discount_pct"] = min(80.0, max(0.0, cleaned["discount_pct"]))
    cleaned["installment_discount_pct"] = min(80.0, max(0.0, cleaned["installment_discount_pct"]))

    if sale_mode == "installment":
        if not 1 <= cleaned["installment_months"] <= 36:
            raise ValueError("تعداد اقساط باید بین ۱ تا ۳۶ ماه باشد.")
        if not 0 <= cleaned["down_payment_pct"] <= 95:
            raise ValueError("درصد پیش‌پرداخت باید بین ۰ تا ۹۵ درصد باشد.")
        if not 0 <= cleaned["installment_rate_pct"] <= 20:
            raise ValueError("نرخ سود/کارمزد ماهانه اقساط باید بین ۰ تا ۲۰ درصد باشد.")
        if not 0 <= cleaned["platform_fee_pct"] <= 40:
            raise ValueError("کارمزد پلتفرم/درگاه باید بین ۰ تا ۴۰ درصد باشد.")
        if not 0 <= cleaned["default_rate_pct"] <= 40:
            raise ValueError("ریسک نکول باید بین ۰ تا ۴۰ درصد باشد.")
        if not 0 <= cleaned["financing_rate"] <= 300:
            raise ValueError("نرخ هزینه سرمایه سالانه باید بین ۰ تا ۳۰۰ درصد باشد.")
        if not 0 <= cleaned["installment_lift_pct"] <= 200:
            raise ValueError("رشد تقاضای تقسیط‌پذیری باید بین ۰ تا ۲۰۰ درصد باشد.")
        if not 0 <= cleaned["cash_cannibalization_rate"] <= 100:
            raise ValueError("سهم مهاجرت نقدی به قسطی باید بین ۰ تا ۱۰۰ درصد باشد.")
        return _run_installment_simulation(cleaned)

    grid = [round(x, 1) for x in np.arange(0, 60.5, 1.0)]
    curve = []
    scenarios = {}
    for discount in grid:
        scenario = _scenario(cleaned, discount)
        scenarios[discount] = scenario
        curve.append({
            "discount_pct": scenario["discount_pct"],
            "net_incremental_profit": scenario["net_incremental_profit"],
            "real_net_incremental_profit": scenario["real_net_incremental_profit"],
            "predicted_volume": scenario["predicted_volume"],
        })

    best_discount = max(grid, key=lambda x: (scenarios[x]["net_incremental_profit"], -x))
    recommended = scenarios[best_discount]
    traditional = _scenario(cleaned, cleaned["discount_pct"])
    no_discount = scenarios[0.0]

    stock_copy = {
        "green": {"label": "موجودی کافی", "message": "موجودی انبار برای پوشش تقاضای پیش‌بینی‌شده کافی است."},
        "yellow": {"label": "نزدیک به حد ریسک", "message": "موجودی انبار نزدیک به حد ریسک است؛ پیش از اجرا، تأمین مجدد را بررسی کنید."},
        "red": {"label": "احتمال کمبود موجودی", "message": "تقاضای پیش‌بینی‌شده از موجودی قابل فروش بیشتر است و احتمال Stock-out وجود دارد."},
    }
    stock_info = stock_copy[recommended["stock_level"]]
    stock_alert = {
        "level": recommended["stock_level"],
        "label": stock_info["label"],
        "message": stock_info["message"],
        "predicted_volume": recommended["predicted_volume"],
        "inventory": _r(cleaned["inventory"]),
        "coverage_pct": _r((cleaned["inventory"] / recommended["predicted_volume"] * 100) if recommended["predicted_volume"] > 0 else 100.0, 1),
    }

    comparison = [
        {"label": "بدون تخفیف", "key": "no_discount", **no_discount},
        {"label": "تخفیف سنتی", "key": "traditional", **traditional},
        {"label": "پیشنهاد زیج", "key": "recommended", **recommended},
    ]

    return {
        "sale_mode": "discount",
        "inputs": cleaned,
        "curve": curve,
        "recommended_discount": _r(best_discount, 1),
        "recommended": recommended,
        "traditional": traditional,
        "no_discount": no_discount,
        "comparison": comparison,
        "stock_alert": stock_alert,
        "inflation_period_pct": _r(((1 + cleaned["inflation_rate"] / 100) ** (cleaned["duration_days"] / 365) - 1) * 100, 2),
        "baseline": {
            "daily_units": _r(cleaned["baseline_daily_units"], 2),
            "units": _r(cleaned["baseline_daily_units"] * cleaned["duration_days"]),
            "profit": _r(no_discount["gross_profit"]),
            "unit_margin": _r(max(0, cleaned["price"] - cleaned["unit_cost"])),
        },
        "assumptions": [
            "تقاضای پایه از میانه فروش روزانه ۹۰ روز اخیر (بدون روزهای تخفیف) برآورد شده است.",
            "واکنش تقاضا بر پایه کشش قیمتی و تغییر قیمت واقعی (تعدیل‌شده با تورم) محاسبه می‌شود.",
            "اثر جانشینی به‌صورت کسر مشخصی از واحدهای فروش افزایشی در نظر گرفته می‌شود.",
            "فروش موثر به موجودی قابل فروش محدود می‌شود.",
            "سود تعدیل‌شده با تورم از تقسیم سود اسمی بر (۱ + تورم دوره) به دست می‌آید.",
        ],
        "methodology": METHODOLOGY,
        "currency": "ریال",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def report_payload(
    price_basis: str = "nominal",
    base_month: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict:
    ds = get_dataset(price_basis, base_month)
    months = [{"value": m, "label": month_label(m)} for m in ds["months"]]
    date_from, date_to = resolve_period(date_from, date_to, months)
    events = filter_events(build_events(price_basis, base_month), date_from, date_to)
    kpis = compute_kpis(events)

    sales = ds["sales"]
    mask = (sales["Month"] >= date_from) & (sales["Month"] <= date_to)
    scoped = sales[mask]
    scoped = scoped.assign(
        RevenueNominal=scoped["Quantity"] * scoped["Selling_Price"],
        GPNominal=scoped["Quantity"] * (scoped["Selling_Price"] - scoped["Unit_Cost"]),
    )
    monthly = scoped.groupby("Month").agg(
        gross_profit_nominal=("GPNominal", "sum"),
        revenue_nominal=("RevenueNominal", "sum"),
        discount_cost=("DiscCostAdj", "sum"),
        units=("Quantity", "sum"),
    ).reset_index()
    monthly["label"] = monthly["Month"].map(month_label)
    base_index = ds["index"].get(ds["base_month"]) if ds["index"] else None
    monthly_rows = []
    for _, row in monthly.iterrows():
        month = str(row["Month"])
        eligible = [k for k in ds["index"] if k <= month] if ds["index"] else []
        month_index = ds["index"][eligible[-1]] if eligible else None
        deflator = (base_index / month_index) if (base_index and month_index) else 1.0
        monthly_rows.append({
            "month": month,
            "label": row["label"],
            "gross_profit_nominal": _r(row["gross_profit_nominal"]),
            "gross_profit_real": _r(row["gross_profit_nominal"] * deflator),
            "revenue_nominal": _r(row["revenue_nominal"]),
            "revenue_real": _r(row["revenue_nominal"] * deflator),
        })

    nominal_gp = sum(row["gross_profit_nominal"] for row in monthly_rows)
    real_gp = sum(row["gross_profit_real"] for row in monthly_rows)
    status_counts = {status: sum(1 for e in events if e["status"] == status) for status in ("GREEN", "YELLOW", "RED")}

    annual = store.annual_rate(ds["index"], max(ds["index"])) if ds["index"] else None
    annual = annual if annual is not None else 35.0
    elasticity_map = {}
    for event in events:
        elasticity_map.setdefault(event["sku"], event)
    uplift = 0.0
    uplift_events = 0
    for event in events:
        if event["data_quality"] == "Insufficient Data":
            continue
        elasticity = event.get("elasticity") or -2.2
        cann = (event.get("cannibalization_rate") or 0) * 100
        params = {
            "sale_mode": "installment" if event.get("event_type") == "installment" else "discount",
            "price": event["list_price"],
            "unit_cost": event["unit_cost"],
            "inventory": max(1e9, event["promo_units"] * 1000),
            "elasticity": elasticity,
            "inflation_rate": annual,
            "financing_rate": max(annual, DEFAULT_FINANCING_RATE),
            "cannibalization_rate": cann,
            "duration_days": event["duration_days"],
            "baseline_daily_units": event["expected_units"] / max(1, event["duration_days"]),
            "discount_pct": event["discount_pct"] if event.get("event_type") != "installment" else 15.0,
            "installment_months": event.get("installment_months") or 6,
            "down_payment_pct": event.get("down_payment_pct") or 0.0,
            "installment_rate_pct": event.get("installment_rate_pct") or 0.0,
            "platform_fee_pct": event.get("platform_fee_pct") or 0.0,
            "default_rate_pct": event.get("default_rate_pct") or 0.0,
            "installment_method": event.get("installment_method") or "reducing",
            "installment_lift_pct": max(10.0, min(60.0, float(event.get("installment_lift_pct") or 20.0))),
        }
        try:
            simulation = run_simulation(params)
        except ValueError:
            continue
        baseline_cmp = simulation.get("selected") if params["sale_mode"] == "installment" else simulation["traditional"]
        delta = simulation["recommended"]["net_incremental_profit"] - baseline_cmp["net_incremental_profit"]
        if delta > 0:
            uplift += delta
            uplift_events += 1

    top_leak = min(events, key=lambda e: e["net_profit_impact"], default=None)
    recommendations = []
    if kpis["red_count"]:
        recommendations.append(
            f"{to_persian_digits(kpis['red_count'])} تخفیف در وضعیت هدررفت حاشیه سود قرار دارد؛ حذف یا کاهش شدید درصد تخفیف این موارد حدود "
            f"{format_rial(kpis['margin_leakage'], compact=True)} زیان قابل اجتناب ایجاد می‌کند."
        )
    if kpis["yellow_count"]:
        recommendations.append(
            f"{to_persian_digits(kpis['yellow_count'])} تخفیف اثر محدود یا ریسک جانشینی دارد؛ دوره را کوتاه‌تر کنید و اثر فروش پس از پروموشن را دوباره اندازه‌گیری کنید."
        )
    if top_leak is not None and top_leak["net_profit_impact"] < 0:
        recommendations.append(
            f"بازنگری سیاست تخفیف «{top_leak['product_name']}» در خوشه «{top_leak['cluster']}» با اثر خالص {format_rial(top_leak['net_profit_impact'], compact=True)} در اولویت است."
        )
    if kpis["green_count"]:
        recommendations.append(
            f"{to_persian_digits(kpis['green_count'])} تخفیف سودآور شناسایی شد؛ الگوی آن‌ها را به‌عنوان مبنای سیاست دوره بعد استفاده کنید."
        )
    recommendations.append("شاخص تورم و قیمت واقعی را ماهانه به‌روزرسانی کنید؛ مقایسه اسمی بدون تعدیل تورم می‌تواند نتایج را گمراه کند.")

    data_quality_counts = {
        quality: sum(1 for e in events if e["data_quality"] == quality)
        for quality in ("Actual", "Estimated", "Insufficient Data")
    }

    return {
        "title": "گزارش اثر مدیریتی زیج ریتیل",
        "subtitle": "خلاصه عملکرد تخفیف‌ها و فرصت‌های بهبود سود",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "generated_at_label": format_datetime_label(datetime.now()),
        "period": {
            "from": date_from,
            "to": date_to,
            "from_label": month_label(date_from) if date_from else "—",
            "to_label": month_label(date_to) if date_to else "—",
        },
        "price_basis": ds["basis"],
        "base_month": ds["base_month"] if ds["basis"] == "real" else None,
        "base_month_label": month_label(ds["base_month"]) if ds["basis"] == "real" else None,
        "real_base_month_label": month_label(ds["base_month"]) if ds["base_month"] else None,
        "kpis": kpis,
        "status_counts": status_counts,
        "data_quality_counts": data_quality_counts,
        "monthly": monthly_rows,
        "inflation": [
            {
                "month": str(row["Month"]),
                "label": str(row["Month_Label"]),
                "rate": _r(float(row["Monthly_Inflation_Rate"]), 2),
                "index": _r(float(row["Index"]), 2),
            }
            for _, row in ds["inflation"].iterrows()
        ],
        "nominal_gp": _r(nominal_gp),
        "real_gp": _r(real_gp),
        "reported_inflation": _r(annual, 1),
        "estimated_uplift_vs_traditional": _r(uplift),
        "estimated_uplift_events": uplift_events,
        "recommendations": recommendations,
        "events": [
            {
                key: event[key]
                for key in (
                    "id", "sku", "product_name", "emoji", "category", "cluster", "event_type", "event_type_label",
                    "installment_months", "down_payment_pct", "installment_rate_pct", "installment_cost",
                    "start_label", "end_label",
                    "discount_pct", "promo_units", "gross_margin_pct", "incremental_units",
                    "cannibalization_rate", "net_profit_impact", "status", "status_label",
                    "data_quality", "data_quality_label", "explanation", "recommendation",
                )
            }
            for event in sorted(events, key=lambda e: e["net_profit_impact"])
        ],
        "methodology": METHODOLOGY,
        "thresholds": {"green_cannibalization_max": GREEN_CANN_MAX * 100, "red_cannibalization_min": RED_CANN_MIN * 100},
        "warnings": ds["warnings"] + [
            "تحلیل تاریخی رابطه همبستگی را نشان می‌دهد؛ برای اثبات علیت، آزمون گروه آزمایش و کنترل لازم است.",
        ],
        "data_as_of": max((e["end_date"] for e in events), default=None),
        "data_as_of_label": format_jalali(max((e["end_date"] for e in events), default=None)) if events else "—",
    }


def report_export_rows(report: dict) -> list[dict]:
    rows = []
    for event in report.get("events", []):
        rows.append({
            "تاریخ شروع": event.get("start_label"),
            "تاریخ پایان": event.get("end_label"),
            "نوع طرح": event.get("event_type_label", "تخفیف نقدی"),
            "کالا": event.get("product_name"),
            "شناسه کالا": event.get("sku"),
            "دسته": event.get("category"),
            "خوشه شعبه": event.get("cluster"),
            "تخفیف (٪)": event.get("discount_pct"),
            "تعداد اقساط": event.get("installment_months", 0),
            "هزینه اقساط (ریال)": event.get("installment_cost", 0),
            "فروش دوره (واحد)": event.get("promo_units"),
            "حاشیه سود ناخالص (٪)": event.get("gross_margin_pct"),
            "فروش افزایشی (واحد)": event.get("incremental_units"),
            "جانشینی (٪)": None if event.get("cannibalization_rate") is None else round(event.get("cannibalization_rate") * 100, 1),
            "اثر سود خالص (ریال)": event.get("net_profit_impact"),
            "وضعیت": event.get("status_label"),
            "کیفیت داده": event.get("data_quality_label"),
        })
    return rows
