"""Zij Retail mock dataset generator.

Creates realistic Iranian retail sales history (Rial, Persian product names,
emoji identity per SKU, monthly CPI-style inflation, and promotional events
with price elasticity and pull-forward / cannibalization effects).

The promo calendar is deliberately structured so that every SKU has a
profitable optimum in the simulator:

* a low-discount GREEN event (small pull-forward, profitable),
* a mid-discount YELLOW event (heavy pull-forward / cannibalization),
* a high-discount RED event (weak response, margin leakage).

Usage:
    python generate_mock_data.py
    python generate_mock_data.py --out data --days 365 --seed 42
"""

from __future__ import annotations

import argparse
import math
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

START_DATE = date(2025, 11, 1)
END_DATE = date(2026, 10, 31)

# Monthly inflation rates (percent) for Iran, CPI-like. Roughly 35-45% annual.
MONTHLY_INFLATION = {
    "2025-11": 2.9,
    "2025-12": 2.7,
    "2026-01": 2.8,
    "2026-02": 3.0,
    "2026-03": 3.2,
    "2026-04": 2.6,
    "2026-05": 2.4,
    "2026-06": 2.7,
    "2026-07": 3.1,
    "2026-08": 3.4,
    "2026-09": 3.0,
    "2026-10": 2.9,
}

BRANCHES = [
    {"Branch_ID": "BR-101", "Branch_Name": "هایپر ونک", "Branch_Cluster": "تهران", "Region": "تهران", "Store_Area": 1250, "Size": 1.35},
    {"Branch_ID": "BR-102", "Branch_Name": "بازار بزرگ", "Branch_Cluster": "تهران", "Region": "تهران", "Store_Area": 780, "Size": 1.05},
    {"Branch_ID": "BR-201", "Branch_Name": "احمدآباد", "Branch_Cluster": "مشهد", "Region": "خراسان رضوی", "Store_Area": 960, "Size": 1.00},
    {"Branch_ID": "BR-202", "Branch_Name": "وکیل‌آباد", "Branch_Cluster": "مشهد", "Region": "خراسان رضوی", "Store_Area": 720, "Size": 0.92},
    {"Branch_ID": "BR-301", "Branch_Name": "چهارباغ", "Branch_Cluster": "اصفهان", "Region": "اصفهان", "Store_Area": 860, "Size": 0.92},
    {"Branch_ID": "BR-401", "Branch_Name": "معالی‌آباد", "Branch_Cluster": "شیراز", "Region": "فارس", "Store_Area": 910, "Size": 0.95},
    {"Branch_ID": "BR-501", "Branch_Name": "ولیعصر", "Branch_Cluster": "تبریز", "Region": "آذربایجان شرقی", "Store_Area": 840, "Size": 0.88},
    {"Branch_ID": "BR-601", "Branch_Name": "عظیمیه", "Branch_Cluster": "کرج", "Region": "البرز", "Store_Area": 800, "Size": 0.90},
    {"Branch_ID": "BR-701", "Branch_Name": "گلسار", "Branch_Cluster": "رشت", "Region": "گیلان", "Store_Area": 760, "Size": 0.86},
]

# Base list prices are in Rial at START_DATE, before inflation escalation.
# Elasticity is the true price response of the SKU; StockDays is the shelf
# replenishment depth, which bounds how much of the demand curve is reachable.
PRODUCTS = [
    # لبنیات
    {"SKU": "SKU-1001", "Product_Name": "شیر پرچرب ۱ لیتری", "Emoji": "🥛", "Category": "لبنیات", "Price": 380_000, "CostRatio": 0.54, "Demand": 26, "Elasticity": -5.4, "StockDays": 44},
    {"SKU": "SKU-1002", "Product_Name": "ماست طبیعی ۹۰۰ گرمی", "Emoji": "🥣", "Category": "لبنیات", "Price": 520_000, "CostRatio": 0.55, "Demand": 17, "Elasticity": -5.2, "StockDays": 40},
    {"SKU": "SKU-1003", "Product_Name": "پنیر سفید ۴۰۰ گرمی", "Emoji": "🧀", "Category": "لبنیات", "Price": 690_000, "CostRatio": 0.56, "Demand": 9, "Elasticity": -5.0, "StockDays": 40},
    {"SKU": "SKU-1004", "Product_Name": "کره حیوانی ۱۰۰ گرمی", "Emoji": "🧈", "Category": "لبنیات", "Price": 480_000, "CostRatio": 0.58, "Demand": 7, "Elasticity": -5.1, "StockDays": 36},
    {"SKU": "SKU-1005", "Product_Name": "دوغ ۱.۵ لیتری", "Emoji": "🍶", "Category": "لبنیات", "Price": 420_000, "CostRatio": 0.52, "Demand": 12, "Elasticity": -5.6, "StockDays": 46},
    {"SKU": "SKU-1006", "Product_Name": "شیرکاکائو ۲۰۰ میلی‌لیتری", "Emoji": "🍫", "Category": "لبنیات", "Price": 280_000, "CostRatio": 0.50, "Demand": 11, "Elasticity": -5.8, "StockDays": 48},
    {"SKU": "SKU-1007", "Product_Name": "خامه صبحانه ۲۰۰ گرمی", "Emoji": "🍦", "Category": "لبنیات", "Price": 360_000, "CostRatio": 0.58, "Demand": 6, "Elasticity": -4.6, "StockDays": 17},
    # مواد غذایی
    {"SKU": "SKU-2001", "Product_Name": "ماکارونی ۵۰۰ گرمی", "Emoji": "🍝", "Category": "مواد غذایی", "Price": 290_000, "CostRatio": 0.54, "Demand": 15, "Elasticity": -5.4, "StockDays": 44},
    {"SKU": "SKU-2002", "Product_Name": "برنج ایرانی ۵ کیلویی", "Emoji": "🍚", "Category": "مواد غذایی", "Price": 7_800_000, "CostRatio": 0.72, "Demand": 3, "Elasticity": -6.0, "StockDays": 30},
    {"SKU": "SKU-2003", "Product_Name": "روغن سرخ‌کردنی ۱.۸ لیتری", "Emoji": "🛢️", "Category": "مواد غذایی", "Price": 1_650_000, "CostRatio": 0.58, "Demand": 8, "Elasticity": -5.2, "StockDays": 40},
    {"SKU": "SKU-2004", "Product_Name": "شکر ۱ کیلویی", "Emoji": "🧂", "Category": "مواد غذایی", "Price": 320_000, "CostRatio": 0.52, "Demand": 11, "Elasticity": -5.6, "StockDays": 46},
    {"SKU": "SKU-2005", "Product_Name": "چای کیسه‌ای ۱۰۰ عددی", "Emoji": "🍵", "Category": "مواد غذایی", "Price": 2_350_000, "CostRatio": 0.64, "Demand": 5, "Elasticity": -4.8, "StockDays": 32},
    {"SKU": "SKU-2006", "Product_Name": "رب گوجه ۸۰۰ گرمی", "Emoji": "🍅", "Category": "مواد غذایی", "Price": 780_000, "CostRatio": 0.56, "Demand": 7, "Elasticity": -5.3, "StockDays": 42},
    {"SKU": "SKU-2007", "Product_Name": "لوبیا قرمز ۹۰۰ گرمی", "Emoji": "🥫", "Category": "مواد غذایی", "Price": 680_000, "CostRatio": 0.58, "Demand": 5, "Elasticity": -5.0, "StockDays": 38},
    {"SKU": "SKU-2008", "Product_Name": "عدس ۹۰۰ گرمی", "Emoji": "🌾", "Category": "مواد غذایی", "Price": 560_000, "CostRatio": 0.62, "Demand": 4, "Elasticity": -4.9, "StockDays": 30},
    {"SKU": "SKU-2009", "Product_Name": "قند حبه‌ای ۵۰۰ گرمی", "Emoji": "🍬", "Category": "مواد غذایی", "Price": 450_000, "CostRatio": 0.45, "Demand": 8, "Elasticity": -7.4, "StockDays": 56},
    {"SKU": "SKU-2010", "Product_Name": "کنسرو ذرت ۴۰۰ گرمی", "Emoji": "🌽", "Category": "مواد غذایی", "Price": 380_000, "CostRatio": 0.50, "Demand": 6, "Elasticity": -6.2, "StockDays": 38},
    # شوینده
    {"SKU": "SKU-3001", "Product_Name": "مایع ظرفشویی ۱ لیتری", "Emoji": "🧴", "Category": "شوینده", "Price": 890_000, "CostRatio": 0.45, "Demand": 12, "Elasticity": -7.5, "StockDays": 55},
    {"SKU": "SKU-3002", "Product_Name": "پودر لباسشویی ۵۰۰ گرمی", "Emoji": "🧺", "Category": "شوینده", "Price": 640_000, "CostRatio": 0.52, "Demand": 9, "Elasticity": -5.7, "StockDays": 48},
    {"SKU": "SKU-3003", "Product_Name": "سفیدکننده ۱ لیتری", "Emoji": "🧽", "Category": "شوینده", "Price": 350_000, "CostRatio": 0.50, "Demand": 8, "Elasticity": -5.9, "StockDays": 46},
    {"SKU": "SKU-3004", "Product_Name": "دستمال کاغذی ۳۰۰ برگ", "Emoji": "🧻", "Category": "شوینده", "Price": 540_000, "CostRatio": 0.60, "Demand": 12, "Elasticity": -4.8, "StockDays": 34},
    {"SKU": "SKU-3005", "Product_Name": "نرم‌کننده لباس ۱ لیتری", "Emoji": "🫗", "Category": "شوینده", "Price": 720_000, "CostRatio": 0.54, "Demand": 6, "Elasticity": -5.5, "StockDays": 44},
    {"SKU": "SKU-3006", "Product_Name": "جرم‌گیر حمام ۷۵۰ میلی‌لیتری", "Emoji": "🚿", "Category": "شوینده", "Price": 480_000, "CostRatio": 0.52, "Demand": 5, "Elasticity": -5.5, "StockDays": 42},
    # بهداشتی
    {"SKU": "SKU-4001", "Product_Name": "شامپو ۴۰۰ میلی‌لیتری", "Emoji": "💆", "Category": "بهداشتی", "Price": 1_950_000, "CostRatio": 0.44, "Demand": 4, "Elasticity": -7.6, "StockDays": 50},
    {"SKU": "SKU-4002", "Product_Name": "صابون ۱۰۰ گرمی", "Emoji": "🧼", "Category": "بهداشتی", "Price": 180_000, "CostRatio": 0.48, "Demand": 14, "Elasticity": -6.0, "StockDays": 44},
    {"SKU": "SKU-4003", "Product_Name": "خمیردندان ۱۰۰ میلی‌لیتری", "Emoji": "🦷", "Category": "بهداشتی", "Price": 620_000, "CostRatio": 0.48, "Demand": 8, "Elasticity": -6.1, "StockDays": 46},
    {"SKU": "SKU-4004", "Product_Name": "مایع دستشویی ۵۰۰ میلی‌لیتری", "Emoji": "🫧", "Category": "بهداشتی", "Price": 710_000, "CostRatio": 0.44, "Demand": 9, "Elasticity": -7.5, "StockDays": 50},
    {"SKU": "SKU-4005", "Product_Name": "دستمال مرطوب ۸۰ برگ", "Emoji": "🧻", "Category": "بهداشتی", "Price": 260_000, "CostRatio": 0.62, "Demand": 5, "Elasticity": -4.9, "StockDays": 32},
    {"SKU": "SKU-4006", "Product_Name": "کرم اصلاح ۱۰۰ میلی‌لیتری", "Emoji": "💈", "Category": "بهداشتی", "Price": 320_000, "CostRatio": 0.64, "Demand": 3, "Elasticity": -4.6, "StockDays": 28},
    # نوشیدنی
    {"SKU": "SKU-5001", "Product_Name": "آب معدنی ۱.۵ لیتری", "Emoji": "💧", "Category": "نوشیدنی", "Price": 120_000, "CostRatio": 0.46, "Demand": 22, "Elasticity": -7.8, "StockDays": 60},
    {"SKU": "SKU-5002", "Product_Name": "نوشابه ۱.۵ لیتری", "Emoji": "🥤", "Category": "نوشیدنی", "Price": 350_000, "CostRatio": 0.46, "Demand": 16, "Elasticity": -7.6, "StockDays": 56},
    {"SKU": "SKU-5003", "Product_Name": "آبمیوه ۱ لیتری", "Emoji": "🧃", "Category": "نوشیدنی", "Price": 480_000, "CostRatio": 0.54, "Demand": 7, "Elasticity": -5.4, "StockDays": 42},
    {"SKU": "SKU-5004", "Product_Name": "شربت آلبالو ۱ لیتری", "Emoji": "🍒", "Category": "نوشیدنی", "Price": 620_000, "CostRatio": 0.58, "Demand": 5, "Elasticity": -4.4, "StockDays": 18},
    {"SKU": "SKU-5005", "Product_Name": "نوشابه انرژی‌زا ۲۵۰ میلی‌لیتری", "Emoji": "⚡", "Category": "نوشیدنی", "Price": 180_000, "CostRatio": 0.46, "Demand": 8, "Elasticity": -7.7, "StockDays": 52},
    # تنقلات
    {"SKU": "SKU-6001", "Product_Name": "چیپس ۱۰۰ گرمی", "Emoji": "🍟", "Category": "تنقلات", "Price": 310_000, "CostRatio": 0.46, "Demand": 12, "Elasticity": -7.9, "StockDays": 54},
    {"SKU": "SKU-6002", "Product_Name": "پفک ۹۰ گرمی", "Emoji": "🍿", "Category": "تنقلات", "Price": 260_000, "CostRatio": 0.46, "Demand": 10, "Elasticity": -7.8, "StockDays": 56},
    {"SKU": "SKU-6003", "Product_Name": "شکلات تخته‌ای ۱۰۰ گرمی", "Emoji": "🍫", "Category": "تنقلات", "Price": 240_000, "CostRatio": 0.44, "Demand": 13, "Elasticity": -8.0, "StockDays": 60},
    {"SKU": "SKU-6004", "Product_Name": "بیسکویت ۲۰۰ گرمی", "Emoji": "🍪", "Category": "تنقلات", "Price": 210_000, "CostRatio": 0.60, "Demand": 11, "Elasticity": -4.9, "StockDays": 34},
    {"SKU": "SKU-6005", "Product_Name": "آجیل مخلوط ۵۰۰ گرمی", "Emoji": "🥜", "Category": "تنقلات", "Price": 950_000, "CostRatio": 0.68, "Demand": 3, "Elasticity": -5.4, "StockDays": 28},
    {"SKU": "SKU-6006", "Product_Name": "کیک صبحانه ۴۵ گرمی", "Emoji": "🍰", "Category": "تنقلات", "Price": 150_000, "CostRatio": 0.58, "Demand": 14, "Elasticity": -4.8, "StockDays": 32},
    # هدایا و آرایشی — high-margin, highly elastic mix where deeper discounts stay profitable
    {"SKU": "SKU-7001", "Product_Name": "ست هدیه شکلات و آجیل", "Emoji": "🎁", "Category": "هدایا و آرایشی", "Price": 1_850_000, "CostRatio": 0.22, "Demand": 5, "Elasticity": -7.9, "StockDays": 85},
    {"SKU": "SKU-7002", "Product_Name": "عطر و ادکلن ۵۰ میلی‌لیتری", "Emoji": "🌸", "Category": "هدایا و آرایشی", "Price": 4_900_000, "CostRatio": 0.15, "Demand": 2.5, "Elasticity": -8.0, "StockDays": 90},
    {"SKU": "SKU-7003", "Product_Name": "کرم ضدآفتاب SPF50", "Emoji": "☀️", "Category": "هدایا و آرایشی", "Price": 1_450_000, "CostRatio": 0.20, "Demand": 4, "Elasticity": -7.8, "StockDays": 80},
    {"SKU": "SKU-7004", "Product_Name": "ست مراقبت از پوست", "Emoji": "🧖", "Category": "هدایا و آرایشی", "Price": 3_200_000, "CostRatio": 0.18, "Demand": 3, "Elasticity": -8.0, "StockDays": 85},
    # لوازم خانگی و دیجیتال — high-ticket items ideal for BNPL & Iranian installment plans
    {"SKU": "SKU-8001", "Product_Name": "اسپرسوساز خانگی اتوماتیک", "Emoji": "☕", "Category": "لوازم خانگی و دیجیتال", "Price": 28_500_000, "CostRatio": 0.64, "Demand": 1.4, "Elasticity": -4.8, "StockDays": 45},
    {"SKU": "SKU-8002", "Product_Name": "جاروبرقی ۲۰۰۰ وات", "Emoji": "🧹", "Category": "لوازم خانگی و دیجیتال", "Price": 19_200_000, "CostRatio": 0.68, "Demand": 1.8, "Elasticity": -4.6, "StockDays": 42},
    {"SKU": "SKU-8003", "Product_Name": "سرخ‌کن بدون روغن ۶ لیتری", "Emoji": "🍟", "Category": "لوازم خانگی و دیجیتال", "Price": 14_800_000, "CostRatio": 0.62, "Demand": 2.1, "Elasticity": -5.1, "StockDays": 46},
    {"SKU": "SKU-8004", "Product_Name": "هدفون بی‌سیم نویزکنسلینگ", "Emoji": "🎧", "Category": "لوازم خانگی و دیجیتال", "Price": 9_600_000, "CostRatio": 0.58, "Demand": 2.4, "Elasticity": -5.3, "StockDays": 48},
]

INSTALLMENT_ELIGIBLE_SKUS = {
    "SKU-2002", "SKU-7001", "SKU-7002", "SKU-7004",
    "SKU-8001", "SKU-8002", "SKU-8003", "SKU-8004",
}

# Multiplicative monthly seasonality by category (month numbers 1..12).
SEASONALITY = {
    "لبنیات": {1: 0.97, 2: 0.97, 3: 1.0, 4: 1.02, 5: 1.07, 6: 1.12, 7: 1.14, 8: 1.12, 9: 1.05, 10: 1.0, 11: 0.95, 12: 0.94},
    "مواد غذایی": {1: 1.05, 2: 1.03, 3: 1.08, 4: 1.04, 5: 1.0, 6: 0.97, 7: 0.96, 8: 0.98, 9: 1.0, 10: 1.02, 11: 1.03, 12: 1.06},
    "شوینده": {1: 1.0, 2: 1.02, 3: 1.12, 4: 1.1, 5: 1.03, 6: 0.97, 7: 0.95, 8: 0.96, 9: 0.99, 10: 1.02, 11: 1.0, 12: 1.05},
    "بهداشتی": {1: 1.0, 2: 1.0, 3: 1.03, 4: 1.02, 5: 1.0, 6: 0.99, 7: 0.98, 8: 0.99, 9: 1.0, 10: 1.01, 11: 1.0, 12: 1.02},
    "نوشیدنی": {1: 0.8, 2: 0.82, 3: 0.92, 4: 1.05, 5: 1.2, 6: 1.32, 7: 1.38, 8: 1.32, 9: 1.15, 10: 0.98, 11: 0.85, 12: 0.8},
    "تنقلات": {1: 1.1, 2: 1.08, 3: 1.12, 4: 1.05, 5: 1.0, 6: 0.96, 7: 0.95, 8: 0.96, 9: 1.0, 10: 1.04, 11: 1.08, 12: 1.12},
    "هدایا و آرایشی": {1: 1.26, 2: 1.18, 3: 1.14, 4: 1.06, 5: 1.0, 6: 0.94, 7: 0.9, 8: 0.94, 9: 1.0, 10: 1.06, 11: 1.16, 12: 1.24},
    "لوازم خانگی و دیجیتال": {1: 1.16, 2: 1.10, 3: 1.12, 4: 1.02, 5: 0.96, 6: 0.95, 7: 0.94, 8: 0.98, 9: 1.02, 10: 1.04, 11: 1.08, 12: 1.15},
}

WEEKDAY_FACTOR = {0: 0.96, 1: 0.95, 2: 0.97, 3: 1.06, 4: 1.14, 5: 1.02, 6: 0.99}

# Daily unit volumes are scaled up so short promo windows are not dominated by
# Poisson noise; otherwise low-velocity SKUs yield unstable elasticity and
# pull-forward estimates.
VOLUME_SCALE = 3.0

# Promo windows are anchored to the dataset end so the default date filter
# (last six months) always contains all three event archetypes.
EVENT_WINDOWS = [
    {
        "profile": "yellow",
        "offset_days": 183,
        "discount": (17, 24),
        "post_pull": (0.80, 0.92),
        "visibility": (1.04, 1.09),
        "prepull": (0.06, 0.12),
        "elasticity_factor": 1.0,
    },
    {
        "profile": "red",
        "offset_days": 122,
        "discount": (26, 33),
        "post_pull": (0.08, 0.16),
        "visibility": (1.0, 1.02),
        "prepull": (0.0, 0.02),
        "elasticity_factor": 0.42,
    },
    {
        "profile": "green",
        "offset_days": 60,
        "discount": (6, 9),
        "post_pull": (0.04, 0.09),
        "visibility": (1.10, 1.15),
        "prepull": (0.01, 0.04),
        "elasticity_factor": 1.0,
    },
]

# Installment / BNPL campaigns reflecting Iranian market archetypes:
# - green: 6-month store installment (30% down, 2.5%/mo) or 4-month BNPL (25% down, 3% fee)
# - yellow: 6-month 0% customer rate (10% down, 4% fee, notable pull-forward)
# - red: 12-month 0% customer rate, 0% down, 4.5% fee + 2.5% default (inflation-eroded leak)
INSTALLMENT_WINDOWS = [
    {
        "profile": "green",
        "offset_days": 38,
        "months": 6,
        "down_payment": 30.0,
        "monthly_rate": 2.5,
        "platform_fee": 0.0,
        "default_rate": 1.0,
        "method": "reducing",
        "lift": (1.28, 1.40),
        "post_pull": (0.05, 0.12),
        "prepull": (0.01, 0.03),
    },
    {
        "profile": "yellow",
        "offset_days": 92,
        "months": 4,
        "down_payment": 0.0,
        "monthly_rate": 0.0,
        "platform_fee": 4.2,
        "default_rate": 0.0,
        "method": "reducing",
        "lift": (1.18, 1.26),
        "post_pull": (0.76, 0.90),
        "prepull": (0.05, 0.10),
    },
    {
        "profile": "red",
        "offset_days": 152,
        "months": 12,
        "down_payment": 0.0,
        "monthly_rate": 0.0,
        "platform_fee": 4.8,
        "default_rate": 2.5,
        "method": "reducing",
        "lift": (1.08, 1.15),
        "post_pull": (0.12, 0.20),
        "prepull": (0.01, 0.03),
    },
]


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def build_inflation_index() -> dict[str, float]:
    index: dict[str, float] = {}
    value = 100.0
    for key in sorted(MONTHLY_INFLATION):
        index[key] = round(value, 4)
        value *= 1 + MONTHLY_INFLATION[key] / 100.0
    return index


def _round_price(value: float) -> int:
    return int(round(value / 1000.0)) * 1000


def build_events(rng: random.Random, start: date, end: date) -> list[dict]:
    clusters = sorted({b["Branch_Cluster"] for b in BRANCHES})
    events: list[dict] = []
    event_idx = 0

    for product_index, product in enumerate(PRODUCTS):
        for window_index, window in enumerate(EVENT_WINDOWS):
            window_start = end - timedelta(days=window["offset_days"])
            duration = rng.randint(7, 10)
            event_start = window_start + timedelta(days=rng.randint(0, 2))
            event_end = event_start + timedelta(days=duration - 1)
            if event_start < start:
                continue
            # Each SKU runs its three promos in three different clusters so the
            # leak detector sees independent events rather than one long run.
            cluster = clusters[(product_index + window_index) % len(clusters)]
            elasticity = max(-8.0, min(-0.6, float(product["Elasticity"]) * window["elasticity_factor"]))
            event_idx += 1
            events.append(
                {
                    "Event_ID": f"EVT-{event_idx:03d}",
                    "SKU": product["SKU"],
                    "Product_Name": product["Product_Name"],
                    "Emoji": product["Emoji"],
                    "Category": product["Category"],
                    "Branch_Cluster": cluster,
                    "Start_Date": event_start,
                    "End_Date": event_end,
                    "Duration": duration,
                    "Discount": rng.randint(*window["discount"]),
                    "Payment_Type": "cash",
                    "Installment_Months": 0,
                    "Down_Payment_Pct": 0.0,
                    "Installment_Rate_Pct": 0.0,
                    "Platform_Fee_Pct": 0.0,
                    "Default_Rate_Pct": 0.0,
                    "Installment_Method": "reducing",
                    "Profile": window["profile"],
                    "Elasticity": round(elasticity, 2),
                    "Post_Pull": round(rng.uniform(*window["post_pull"]), 2),
                    "Visibility": round(rng.uniform(*window["visibility"]), 3),
                    "PrePull": round(rng.uniform(*window["prepull"]), 3),
                }
            )

        if product["SKU"] in INSTALLMENT_ELIGIBLE_SKUS:
            for w_idx, window in enumerate(INSTALLMENT_WINDOWS):
                window_start = end - timedelta(days=window["offset_days"])
                duration = rng.randint(7, 10)
                event_start = window_start + timedelta(days=rng.randint(0, 2))
                event_end = event_start + timedelta(days=duration - 1)
                if event_start < start:
                    continue
                cluster = clusters[(product_index + 3 + w_idx) % len(clusters)]
                event_idx += 1
                events.append(
                    {
                        "Event_ID": f"EVT-{event_idx:03d}",
                        "SKU": product["SKU"],
                        "Product_Name": product["Product_Name"],
                        "Emoji": product["Emoji"],
                        "Category": product["Category"],
                        "Branch_Cluster": cluster,
                        "Start_Date": event_start,
                        "End_Date": event_end,
                        "Duration": duration,
                        "Discount": 0,
                        "Payment_Type": "installment",
                        "Installment_Months": window["months"],
                        "Down_Payment_Pct": window["down_payment"],
                        "Installment_Rate_Pct": window["monthly_rate"],
                        "Platform_Fee_Pct": window["platform_fee"],
                        "Default_Rate_Pct": window["default_rate"],
                        "Installment_Method": window["method"],
                        "Profile": window["profile"],
                        "Elasticity": round(float(product["Elasticity"]), 2),
                        "Post_Pull": round(rng.uniform(*window["post_pull"]), 2),
                        "Visibility": round(rng.uniform(*window["lift"]), 3),
                        "PrePull": round(rng.uniform(*window["prepull"]), 3),
                    }
                )
    return events


def generate(out_dir: Path, seed: int = 42, days: int | None = None) -> dict:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    start = START_DATE
    end = START_DATE + timedelta(days=days - 1) if days else END_DATE
    index = build_inflation_index()
    events = build_events(rng, start, end)

    events_by_key: dict[tuple[str, str], list[dict]] = {}
    for ev in events:
        events_by_key.setdefault((ev["SKU"], ev["Branch_Cluster"]), []).append(ev)

    rows: list[dict] = []

    for branch in BRANCHES:
        for product in PRODUCTS:
            sku = product["SKU"]
            branch_factor = branch["Size"]
            sku_price_noise = rng.uniform(0.97, 1.03)
            capacity_days = float(product["StockDays"]) * rng.uniform(0.96, 1.04)
            stock = 0.0
            last_replenish = None

            d = start
            while d <= end:
                mkey = month_key(d)
                month_idx = index.get(mkey, 100.0)
                base_index = index.get(sorted(index)[0], 100.0)
                inflation_factor = month_idx / base_index

                list_price = _round_price(product["Price"] * inflation_factor * sku_price_noise * rng.uniform(0.995, 1.005))
                unit_cost = _round_price(list_price * product["CostRatio"] * rng.uniform(0.97, 1.03))

                season = SEASONALITY.get(product["Category"], {}).get(d.month, 1.0)
                trend = 1.0 + 0.00018 * (d - start).days
                base_daily = max(0.2, product["Demand"] * VOLUME_SCALE * branch_factor * season * WEEKDAY_FACTOR[d.weekday()] * trend)

                event_multiplier = 1.0
                discount_pct = 0.0
                active_event = None
                for ev in events_by_key.get((sku, branch["Branch_Cluster"]), []):
                    pre_start = ev["Start_Date"] - timedelta(days=3)
                    post_end = ev["End_Date"] + timedelta(days=max(5, int(ev["Duration"] * 1.2)))
                    if pre_start <= d < ev["Start_Date"]:
                        active_event = ev
                        event_multiplier = 1 - ev["PrePull"] * 0.5
                    elif ev["Start_Date"] <= d <= ev["End_Date"]:
                        active_event = ev
                        discount_pct = float(ev["Discount"])
                        event_infl = month_idx / index.get(month_key(ev["Start_Date"]), month_idx) - 1
                        if ev["Payment_Type"] == "installment":
                            event_multiplier = max(0.75, ev["Visibility"])
                        else:
                            real_price_change = (1 - discount_pct / 100.0) / (1 + event_infl) - 1
                            event_multiplier = max(0.55, (1 + ev["Elasticity"] * real_price_change) * ev["Visibility"])
                    elif ev["End_Date"] < d <= post_end:
                        active_event = ev
                        elapsed = (d - ev["End_Date"]).days
                        span = max(1, (post_end - ev["End_Date"]).days)
                        decay = max(0.35, 1 - 0.75 * elapsed / span)
                        if ev["Payment_Type"] == "installment":
                            lift_ratio = max(0.0, ev["Visibility"] - 1)
                        else:
                            lift_ratio = max(0.0, (ev["Visibility"] * (1 + ev["Elasticity"] * (-float(ev["Discount"]) / 100.0))) - 1)
                        event_multiplier = max(0.2, 1 - ev["Post_Pull"] * lift_ratio * decay)
                    else:
                        continue
                    break

                mean_demand = base_daily * event_multiplier
                demand = max(0, int(rng.gauss(mean_demand, math.sqrt(max(mean_demand, 0.5)))))

                if last_replenish is None or (d - last_replenish).days >= 3:
                    target = base_daily * capacity_days * rng.uniform(0.97, 1.05)
                    stock = max(stock, target)
                    last_replenish = d

                available = max(0.0, stock)
                sold = min(demand, int(available))
                stock = available - sold
                stockout = 1 if demand > int(available) else 0

                selling_price = list_price
                if discount_pct > 0:
                    selling_price = _round_price(list_price * (1 - discount_pct / 100))
                is_active_window = bool(active_event and active_event["Start_Date"] <= d <= active_event["End_Date"])
                if is_active_window:
                    discount_value = round(float(active_event["Discount"]), 1)
                    payment_type = active_event["Payment_Type"]
                    inst_months = int(active_event["Installment_Months"])
                    down_pct = float(active_event["Down_Payment_Pct"])
                    inst_rate = float(active_event["Installment_Rate_Pct"])
                    plat_fee = float(active_event["Platform_Fee_Pct"])
                    def_rate = float(active_event["Default_Rate_Pct"])
                    inst_method = active_event["Installment_Method"]
                else:
                    discount_value = 0.0
                    payment_type = "cash"
                    inst_months = 0
                    down_pct = 0.0
                    inst_rate = 0.0
                    plat_fee = 0.0
                    def_rate = 0.0
                    inst_method = "reducing"

                rows.append(
                    {
                        "Date": d.isoformat(),
                        "Branch_ID": branch["Branch_ID"],
                        "SKU": sku,
                        "Category": product["Category"],
                        "Quantity": sold,
                        "Selling_Price": selling_price,
                        "Unit_Cost": unit_cost,
                        "Discount": discount_value,
                        "Inventory": int(stock),
                        "Inflation_Index": MONTHLY_INFLATION.get(mkey, 0.0),
                        "Product_Name": product["Product_Name"],
                        "Emoji": product["Emoji"],
                        "Branch_Name": branch["Branch_Name"],
                        "Branch_Cluster": branch["Branch_Cluster"],
                        "Region": branch["Region"],
                        "Store_Area": branch["Store_Area"],
                        "Customer_Count": int(max(0, round(sold * rng.uniform(2.2, 4.2) + rng.uniform(0, 5)))),
                        "Competitor_Price": _round_price(list_price * rng.uniform(0.93, 1.07)),
                        "Stockout_Flag": stockout,
                        "Payment_Type": payment_type,
                        "Installment_Months": inst_months,
                        "Down_Payment_Pct": down_pct,
                        "Installment_Rate_Pct": inst_rate,
                        "Platform_Fee_Pct": plat_fee,
                        "Default_Rate_Pct": def_rate,
                        "Installment_Method": inst_method,
                    }
                )
                d += timedelta(days=1)

    df = pd.DataFrame(rows)
    df.sort_values(["Date", "Branch_ID", "SKU"], inplace=True)

    sales_path = out_dir / "sales.csv"
    df.to_csv(sales_path, index=False, encoding="utf-8-sig")

    inflation_df = pd.DataFrame(
        [{"Month": k, "Monthly_Inflation_Rate": MONTHLY_INFLATION[k], "Index": v} for k, v in sorted(index.items())]
    )
    inflation_path = out_dir / "inflation.csv"
    inflation_df.to_csv(inflation_path, index=False, encoding="utf-8-sig")

    calendar = pd.DataFrame(events)
    if not calendar.empty:
        calendar["Start_Date"] = calendar["Start_Date"].astype(str)
        calendar["End_Date"] = calendar["End_Date"].astype(str)
    calendar_path = out_dir / "mock_promo_calendar.csv"
    calendar.to_csv(calendar_path, index=False, encoding="utf-8-sig")

    # A small upload template with the required schema + optional installment columns.
    template_cols = [
        "Date", "Branch_ID", "SKU", "Category", "Quantity", "Selling_Price",
        "Unit_Cost", "Discount", "Inventory", "Inflation_Index", "Product_Name", "Emoji",
        "Payment_Type", "Installment_Months", "Down_Payment_Pct", "Installment_Rate_Pct",
        "Platform_Fee_Pct", "Default_Rate_Pct", "Installment_Method",
    ]
    sample = pd.DataFrame(
        [
            {"Date": "2026-10-01", "Branch_ID": "BR-101", "SKU": "SKU-1001", "Category": "لبنیات", "Quantity": 32, "Selling_Price": 512000, "Unit_Cost": 401000, "Discount": 0, "Inventory": 210, "Inflation_Index": 2.9, "Product_Name": "شیر پرچرب ۱ لیتری", "Emoji": "🥛", "Payment_Type": "cash", "Installment_Months": 0, "Down_Payment_Pct": 0, "Installment_Rate_Pct": 0, "Platform_Fee_Pct": 0, "Default_Rate_Pct": 0, "Installment_Method": "reducing"},
            {"Date": "2026-10-02", "Branch_ID": "BR-101", "SKU": "SKU-1001", "Category": "لبنیات", "Quantity": 48, "Selling_Price": 435000, "Unit_Cost": 402000, "Discount": 15, "Inventory": 160, "Inflation_Index": 2.9, "Product_Name": "شیر پرچرب ۱ لیتری", "Emoji": "🥛", "Payment_Type": "cash", "Installment_Months": 0, "Down_Payment_Pct": 0, "Installment_Rate_Pct": 0, "Platform_Fee_Pct": 0, "Default_Rate_Pct": 0, "Installment_Method": "reducing"},
            {"Date": "2026-10-03", "Branch_ID": "BR-101", "SKU": "SKU-8001", "Category": "لوازم خانگی و دیجیتال", "Quantity": 6, "Selling_Price": 38900000, "Unit_Cost": 24900000, "Discount": 0, "Inventory": 40, "Inflation_Index": 2.9, "Product_Name": "اسپرسوساز خانگی اتوماتیک", "Emoji": "☕", "Payment_Type": "installment", "Installment_Months": 6, "Down_Payment_Pct": 30, "Installment_Rate_Pct": 2.5, "Platform_Fee_Pct": 0, "Default_Rate_Pct": 1.0, "Installment_Method": "reducing"},
        ],
        columns=template_cols,
    )
    template_path = out_dir / "sales_template.csv"
    sample.to_csv(template_path, index=False, encoding="utf-8-sig")

    return {
        "sales": str(sales_path),
        "inflation": str(inflation_path),
        "calendar": str(calendar_path),
        "template": str(template_path),
        "rows": len(df),
        "events": len(events),
        "products": len(PRODUCTS),
        "branches": len(BRANCHES),
        "start": start.isoformat(),
        "end": end.isoformat(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Zij Retail mock retail data")
    parser.add_argument("--out", default="data", help="output directory")
    parser.add_argument("--days", type=int, default=None, help="number of days (default 365)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    result = generate(Path(args.out), seed=args.seed, days=args.days)
    print("Zij Retail mock dataset generated:")
    for key, value in result.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
