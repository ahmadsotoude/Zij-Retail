"""Solar Hijri (Jalali) conversion and Persian formatting helpers."""

from __future__ import annotations

from datetime import date, datetime
from typing import Iterable

JALALI_MONTHS = [
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
]

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
ARABIC_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def to_english_digits(value: object) -> str:
    return str(value).translate(ARABIC_DIGITS)


def to_persian_digits(value: object) -> str:
    return str(value).translate(PERSIAN_DIGITS)


def g2j(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Gregorian to Jalali conversion (jalaali algorithm)."""
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy = 979
        gy -= 1600
    else:
        jy = 0
        gy -= 621
    gy2 = gy + 1 if gm > 2 else gy
    days = (365 * gy) + ((gy2 + 3) // 4) - ((gy2 + 99) // 100) + ((gy2 + 399) // 400) + gd + g_d_m[gm - 1] - 80
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def parse_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = to_english_digits(str(value)).strip()
    # Persian users often upload Jalali dates such as 1404/08/15.
    cleaned = text.replace("-", "/")
    parts = cleaned.split("/")
    if len(parts) == 3 and parts[0].isdigit() and 1200 <= int(parts[0]) <= 1600:
        try:
            jy, jm, jd = (int(p) for p in parts)
            gy, gm, gd = j2g(jy, jm, jd)
            return date(gy, gm, gd)
        except (ValueError, OverflowError):
            pass
    return datetime.strptime(text[:10], "%Y-%m-%d").date()


def jal_cal(jy: int) -> tuple[int, int, int]:
    breaks = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178]
    gy = jy + 621
    leap_j = -14
    jp = breaks[0]
    jump = 0
    if jy < jp or jy >= breaks[-1]:
        raise ValueError("Jalali year out of supported range")
    for i in range(1, len(breaks)):
        jm = breaks[i]
        jump = jm - jp
        if jy < jm:
            break
        leap_j += jump // 33 * 8 + (jump % 33) // 4
        jp = jm
    n = jy - jp
    leap_j += n // 33 * 8 + ((n % 33) + 3) // 4
    if jump % 33 == 4 and jump - n == 4:
        leap_j += 1
    leap_g = gy // 4 - ((gy // 100 + 1) * 3) // 4 - 150
    march = 20 + leap_j - leap_g
    if jump - n < 6:
        n = n - jump + ((jump + 4) // 33) * 33
    leap = ((n + 1) % 33 - 1) % 4
    if leap == -1:
        leap = 4
    return leap, gy, march


def j2g(jy: int, jm: int, jd: int) -> tuple[int, int, int]:
    """Jalali to Gregorian conversion."""
    _, gy, march = jal_cal(jy)
    ordinal = date(gy, 3, march).toordinal() + (jm - 1) * 31 - (jm // 7) * (jm - 7) + jd - 1
    result = date.fromordinal(ordinal)
    return result.year, result.month, result.day


def jalali_parts(value: date | datetime | str) -> tuple[int, int, int]:
    d = parse_date(value)
    return g2j(d.year, d.month, d.day)


def format_jalali(value: date | datetime | str, with_month_name: bool = True) -> str:
    jy, jm, jd = jalali_parts(value)
    if with_month_name:
        return f"{to_persian_digits(jd)} {JALALI_MONTHS[jm - 1]} {to_persian_digits(jy)}"
    return f"{to_persian_digits(jy)}/{to_persian_digits(jm)}/{to_persian_digits(jd)}"


def format_datetime_label(value: datetime) -> str:
    return f"{format_jalali(value)} – {to_persian_digits(value.strftime('%H:%M'))}"


def month_label(month_key: str) -> str:
    """Label a Gregorian YYYY-MM bucket with its Jalali span."""
    year, month = int(month_key[:4]), int(month_key[5:7])
    first = date(year, month, 1)
    if month == 12:
        last = date(year + 1, 1, 1)
    else:
        last = date(year, month + 1, 1)
    from datetime import timedelta

    last = last - timedelta(days=1)
    jy1, jm1, _ = jalali_parts(first)
    jy2, jm2, _ = jalali_parts(last)
    if (jy1, jm1) == (jy2, jm2):
        return f"{JALALI_MONTHS[jm1 - 1]} {to_persian_digits(jy1)}"
    if jy1 == jy2:
        return f"{JALALI_MONTHS[jm1 - 1]}–{JALALI_MONTHS[jm2 - 1]} {to_persian_digits(jy1)}"
    return f"{JALALI_MONTHS[jm1 - 1]} {to_persian_digits(jy1)} – {JALALI_MONTHS[jm2 - 1]} {to_persian_digits(jy2)}"


def format_rial(value: float, compact: bool = False) -> str:
    """Format an amount in Rial with Persian digits."""
    value = float(value or 0)
    if compact:
        for threshold, suffix in ((1_000_000_000_000, "هزار میلیارد"), (1_000_000_000, "میلیارد"), (1_000_000, "میلیون")):
            if abs(value) >= threshold:
                return f"{to_persian_digits(f'{value / threshold:,.1f}')} {suffix} ریال"
    formatted = f"{round(value):,}"
    return f"{to_persian_digits(formatted)} ریال"


def format_percent(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{to_persian_digits(f'{value:.{digits}f}')}٪"


def month_keys_between(start_iso: str, end_iso: str) -> list[str]:
    start = parse_date(start_iso)
    end = parse_date(end_iso)
    keys: list[str] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        keys.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y += 1
            m = 1
    return keys


def sample_dates(values: Iterable[date], limit: int = 3) -> str:
    values = list(values)
    if not values:
        return "—"
    shown = "، ".join(format_jalali(v) for v in values[:limit])
    return shown + ("..." if len(values) > limit else "")
