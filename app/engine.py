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
}
DEFAULT_EMOJI = "🛒"

GREEN_CANN_MAX = 0.35
RED_CANN_MIN = 0.50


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
    df["IsPromo"] = (df["Discount"].fillna(0) > 0) & (df["Discount"].fillna(0) < 100)
    safe_discount = (1 - df["Discount"].fillna(0).clip(upper=99.9) / 100.0)
    df["ListPrice"] = np.where(df["IsPromo"], df["Selling_Price"] / safe_discount, df["Selling_Price"])
    df["ListPrice"] = df["ListPrice"].fillna(df["Selling_Price"])
    df["SellingPriceAdj"] = df["Selling_Price"] * df["Deflator"]
    df["ListPriceAdj"] = df["ListPrice"] * df["Deflator"]
    df["UnitCostAdj"] = df["Unit_Cost"] * df["Deflator"]
    df["RevenueAdj"] = df["Quantity"] * df["SellingPriceAdj"]
    df["CogsAdj"] = df["Quantity"] * df["UnitCostAdj"]
    df["GPAdj"] = df["RevenueAdj"] - df["CogsAdj"]
    df["DiscCostAdj"] = (df["Quantity"] * (df["ListPriceAdj"] - df["SellingPriceAdj"])).clip(lower=0)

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
        daily = g.groupby("Date").agg(
            qty=("Quantity", "sum"),
            revenue=("RevenueAdj", "sum"),
            cogs=("CogsAdj", "sum"),
            gp=("GPAdj", "sum"),
            disc_cost=("DiscCostAdj", "sum"),
            promo=("IsPromo", "max"),
            discount=("Discount", "max"),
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
        for column in ("qty", "revenue", "cogs", "gp", "disc_cost", "list_w", "cost_w", "sell_w", "row_count"):
            daily[column] = daily[column].fillna(0.0)
        daily["promo"] = daily["promo"].fillna(False).astype(bool)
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
        for current in promo_dates[1:]:
            if (current - prev).days <= 1:
                prev = current
            else:
                runs.append((run_start, prev))
                run_start = prev = current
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
            gp = float(promo_slice["gp"].sum())
            disc_cost = float(promo_slice["disc_cost"].sum())
            weights = promo_slice["qty"]
            list_price = float(promo_slice["list_w"].sum() / units) if units > 0 else float(promo_slice["list_mean"].mean())
            cost_price = float(promo_slice["cost_w"].sum() / units) if units > 0 else float(promo_slice["cost_mean"].mean())
            selling_price = revenue / units if units > 0 else float(promo_slice["sell_mean"].mean())
            discount_pct = float((promo_slice["discount"] * promo_slice["qty"]).sum() / units) if units > 0 else float(promo_slice.loc[promo_slice["promo"], "discount"].mean())
            if not discount_pct:
                discount_pct = float(promo_slice.loc[promo_slice["promo"], "discount"].median())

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
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "start_label": format_jalali(start_date),
                "end_label": format_jalali(end_date),
                "duration_days": int(event_days),
                "discount_pct": _r(discount_pct, 1),
                "promo_units": _r(units),
                "promo_revenue": _r(revenue),
                "promo_gross_profit": _r(gp),
                "discount_cost": _r(disc_cost),
                "expected_units": _r(expected_units),
                "baseline_daily_units": _r(baseline_daily, 2),
                "incremental_units": _r(incremental_units),
                "incremental_sales_value": _r(incremental_units * list_price),
                "cannibalized_units": _r(cannibalized_units),
                "cannibalization_rate": _r(cann_rate, 4) if cann_rate is not None else None,
                "cannibalization_impact": _r(cannibalization_impact),
                "gross_margin_pct": _r((gp / revenue * 100) if revenue > 0 else 0.0, 1),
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
            # Real value of the temporary price cut: the same inflation applies to
            # the no-promotion counterfactual, so relative real change is -d/(1+i).
            real_price_change = -(event["discount_pct"] / 100) / (1 + inflation_during)
            qty_change = incremental_units / expected_units if expected_units > 0 else None
            elasticity_obs = (qty_change / real_price_change) if real_price_change < -0.01 and qty_change is not None else None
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
    leakage = sum(max(0.0, -e["net_profit_impact"]) for e in events if e["status"] == "RED")
    incremental_units = sum(max(0.0, e["incremental_units"]) for e in events)
    cann_units = sum(e["cannibalized_units"] for e in events)
    cann_rate = (cann_units / incremental_units) if incremental_units > 0 else None
    recovery = sum(max(0.0, -e["net_profit_impact"]) for e in events if e["status"] == "RED")
    recovery += sum(e["cannibalization_impact"] for e in events if e["status"] == "YELLOW")
    counts = {status: sum(1 for e in events if e["status"] == status) for status in ("GREEN", "YELLOW", "RED")}
    total_events = len(events)
    return {
        "total_discount": _r(total_discount),
        "margin_leakage": _r(leakage),
        "cannibalization_rate": _r(cann_rate, 4) if cann_rate is not None else None,
        "potential_recovery": _r(recovery),
        "total_events": total_events,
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
    "gross_profit": "سود ناخالص = درآمد − بهای تمام‌شده کالای فروش‌رفته",
    "discount_cost": "هزینه تخفیف = تعداد فروش × (قیمت فهرست − قیمت فروش)",
    "baseline": "فروش مبنا = میانه فروش همان روز هفته در ۲۸ روز قبل و روزهای ۱۵ تا ۴۲ پس از تخفیف، بدون روزهای تخفیف. فروش افزایشی = فروش دوره تخفیف − فروش مبنا.",
    "cannibalization": "جانشینی = کاهش فروش ۱۴ روز پس از تخفیف نسبت به فروش مبنا، محدود به مقدار فروش افزایشی دوره تخفیف.",
    "net_profit_impact": "اثر سود خالص = (سود ناخالص دوره تخفیف − سود ناخالص مبنا) − (واحدهای جانشین‌شده × حاشیه سود واحد)",
    "inflation": "ارزش واقعی = ارزش اسمی × (شاخص دوره پایه ÷ شاخص دوره جاری). تغییر قیمت واقعی تخفیف = درصد تخفیف اسمی ÷ (۱ + تورم دوره)؛ تورم، ارزش واقعی تخفیف را کاهش می‌دهد.",
    "elasticity": "کشش قیمتی = درصد تغییر تعداد ÷ درصد تغییر قیمت واقعی تخفیف. مقدار از تاریخچه تخمین زده می‌شود و در شبیه‌ساز قابل ویرایش است.",
    "simulator": "تعداد پیش‌بینی‌شده = تقاضای پایه روزانه × مدت × (۱ + کشش × درصد تغییر قیمت واقعی). سود افزایشی خالص = (سود ناخالص سناریو − سود ناخالص بدون تخفیف) − اثر جانشینی.",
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
) -> dict:
    ds = get_dataset(price_basis, base_month)
    months = [{"value": m, "label": month_label(m)} for m in ds["months"]]
    date_from, date_to = resolve_period(date_from, date_to, months)
    events = build_events(price_basis, base_month)
    filtered = filter_events(events, date_from, date_to, category, sku, cluster, discount_min, discount_max, status, search)
    kpis = compute_kpis(filtered)
    rows = []
    for event in filtered:
        row = {
            key: event[key]
            for key in (
                "id", "sku", "product_name", "emoji", "category", "cluster", "start_date", "end_date",
                "start_label", "end_label", "duration_days", "discount_pct", "promo_units",
                "promo_revenue", "promo_gross_profit", "gross_margin_pct", "discount_cost",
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
        units=("Quantity", "sum"),
    ).reset_index()
    monthly["label"] = monthly["Month"].map(month_label)
    events = filter_events(build_events(price_basis, base_month), date_from, date_to)
    kpis = compute_kpis(events)
    status_counts = {status: sum(1 for e in events if e["status"] == status) for status in ("GREEN", "YELLOW", "RED")}
    top_leaks = sorted(events, key=lambda e: e["net_profit_impact"])[:5]
    category_discounts = (
        scoped[scoped["IsPromo"]]
        .groupby("Category")["DiscCostAdj"]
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
                for key in ("id", "sku", "product_name", "emoji", "category", "cluster", "start_label", "discount_pct", "net_profit_impact", "status", "status_label", "data_quality_label")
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
    recent_regular = last30[(last30["Discount"] == 0) & (last30["Quantity"] > 0)]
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
    non_promo = baseline_source[baseline_source["Discount"] == 0]
    daily_units = non_promo.groupby("Date")["Quantity"].sum() if not non_promo.empty else baseline_source.groupby("Date")["Quantity"].sum()
    baseline_daily = float(np.median(daily_units)) if len(daily_units) else 0.0
    if baseline_daily <= 0:
        baseline_daily = float(non_promo["Quantity"].mean() or 0.0)

    events = build_events("nominal")
    sku_events = [e for e in events if e["sku"] == sku and e["data_quality"] != "Insufficient Data"]
    discount_values = [e["discount_pct"] for e in sku_events]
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
        "duration_days": 14,
        "baseline_sample_days": int(len(daily_units)),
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


def run_simulation(params: dict) -> dict:
    cleaned = {
        "price": float(params.get("price") or 0),
        "unit_cost": float(params.get("unit_cost") or 0),
        "inventory": float(params.get("inventory") or 0),
        "discount_pct": float(params.get("discount_pct") or 0),
        "elasticity": float(params.get("elasticity") if params.get("elasticity") is not None else -2.2),
        "inflation_rate": float(params.get("inflation_rate") or 0),
        "cannibalization_rate": float(params.get("cannibalization_rate") or 0),
        "duration_days": int(params.get("duration_days") or 14),
        "baseline_daily_units": float(params.get("baseline_daily_units") or 0),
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
        raise ValueError("مدت تخفیف باید بین ۱ تا ۹۰ روز باشد.")
    if cleaned["baseline_daily_units"] < 0:
        raise ValueError("تقاضای پایه روزانه نمی‌تواند منفی باشد.")
    cleaned["discount_pct"] = min(80.0, max(0.0, cleaned["discount_pct"]))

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
            "price": event["list_price"],
            "unit_cost": event["unit_cost"],
            "inventory": max(1e9, event["promo_units"] * 1000),
            "elasticity": elasticity,
            "inflation_rate": annual,
            "cannibalization_rate": cann,
            "duration_days": event["duration_days"],
            "baseline_daily_units": event["expected_units"] / max(1, event["duration_days"]),
            "discount_pct": event["discount_pct"],
        }
        try:
            simulation = run_simulation(params)
        except ValueError:
            continue
        delta = simulation["recommended"]["net_incremental_profit"] - simulation["traditional"]["net_incremental_profit"]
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
                    "id", "sku", "product_name", "emoji", "category", "cluster", "start_label", "end_label",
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
            "کالا": event.get("product_name"),
            "شناسه کالا": event.get("sku"),
            "دسته": event.get("category"),
            "خوشه شعبه": event.get("cluster"),
            "تخفیف (٪)": event.get("discount_pct"),
            "فروش دوره تخفیف (واحد)": event.get("promo_units"),
            "حاشیه سود ناخالص (٪)": event.get("gross_margin_pct"),
            "فروش افزایشی (واحد)": event.get("incremental_units"),
            "جانشینی (٪)": None if event.get("cannibalization_rate") is None else round(event.get("cannibalization_rate") * 100, 1),
            "اثر سود خالص (ریال)": event.get("net_profit_impact"),
            "وضعیت": event.get("status_label"),
            "کیفیت داده": event.get("data_quality_label"),
        })
    return rows
