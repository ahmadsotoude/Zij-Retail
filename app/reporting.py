"""PDF and Excel exports for the Zij Retail executive report and simulator."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .jalali import format_rial, to_persian_digits
from .engine import BASIS_LABELS, STATUS_LABELS

BASE_DIR = Path(__file__).resolve().parent.parent
FONT_REGULAR = BASE_DIR / "assets" / "fonts" / "Vazirmatn-Regular.ttf"
FONT_BOLD = BASE_DIR / "assets" / "fonts" / "Vazirmatn-Bold.ttf"

NAVY = (18, 43, 71)
NAVY_SOFT = (35, 67, 100)
LIGHT = (244, 246, 249)
LINE = (222, 229, 237)
GREEN = (27, 156, 106)
YELLOW = (217, 154, 27)
RED = (214, 69, 69)
MUTED = (107, 124, 147)
WHITE = (255, 255, 255)


class ReasonPDF(FPDF):
    def __init__(self) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.set_auto_page_break(auto=True, margin=18)
        self.set_margins(14, 14, 14)
        self.add_font("Vazir", "", str(FONT_REGULAR))
        self.add_font("Vazir", "B", str(FONT_BOLD))
        self.set_text_shaping(True)
        self.set_font("Vazir", "", 9)
        self.title_text = "Zij Retail"

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font("Vazir", "", 7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 8, f"زیج ریتیل · گزارش تولیدشده توسط موتور محاسباتی · صفحه {to_persian_digits(self.page_no())}", align="C")

    def header_band(self, title: str, subtitle: str, meta_lines: list[str]) -> None:
        self.set_fill_color(*NAVY)
        self.rect(0, 0, 210, 42, style="F")
        self.set_xy(14, 10)
        self.set_font("Vazir", "B", 8)
        self.set_text_color(170, 190, 215)
        self.cell(0, 5, "ZIJ RETAIL  |  INFLATION-NATIVE PROMOTION & PROFIT INTELLIGENCE", align="R")
        self.set_xy(14, 16)
        self.set_font("Vazir", "B", 18)
        self.set_text_color(*WHITE)
        self.cell(0, 10, title, align="R")
        self.set_xy(14, 26.5)
        self.set_font("Vazir", "", 9)
        self.set_text_color(215, 226, 240)
        self.cell(0, 6, subtitle, align="R")
        if meta_lines:
            self.set_xy(14, 32.5)
            self.set_font("Vazir", "", 7.5)
            self.set_text_color(185, 202, 223)
            self.cell(0, 5, "   |   ".join(meta_lines), align="R")
        self.set_y(48)
        self.set_text_color(20, 33, 48)

    def section_title(self, title: str) -> None:
        if self.get_y() > 255:
            self.add_page()
        self.set_font("Vazir", "B", 11)
        self.set_text_color(*NAVY)
        self.cell(0, 8, title, align="R", new_x="LMARGIN", new_y="NEXT")
        y = self.get_y()
        self.set_draw_color(*NAVY)
        self.set_line_width(0.4)
        self.line(14, y, 68, y)
        self.set_line_width(0.2)
        self.set_draw_color(*LINE)
        self.line(68, y, 196, y)
        self.ln(3)

    def paragraph(self, text: str, size: float = 8.5, color: tuple[int, int, int] = (35, 47, 61), height: float = 5.6) -> None:
        self.set_font("Vazir", "", size)
        self.set_text_color(*color)
        self.multi_cell(0, height, text, align="R", new_x="LMARGIN", new_y="NEXT")
        self.ln(1)

    def kpi_card(self, x: float, y: float, w: float, h: float, title: str, value: str, note: str, accent: tuple[int, int, int]) -> None:
        self.set_fill_color(*WHITE)
        self.set_draw_color(*LINE)
        self.rect(x, y, w, h, style="DF")
        self.set_fill_color(*accent)
        self.rect(x + w - 2.2, y, 2.2, h, style="F")
        self.set_xy(x + 2, y + 2.2)
        self.set_font("Vazir", "", 7.2)
        self.set_text_color(*MUTED)
        self.multi_cell(w - 6, 4.2, title, align="R")
        self.set_xy(x + 2, y + 10)
        self.set_font("Vazir", "B", 11)
        self.set_text_color(*NAVY)
        self.multi_cell(w - 6, 5.2, value, align="R")
        self.set_xy(x + 2, y + h - 7)
        self.set_font("Vazir", "", 6.6)
        self.set_text_color(*MUTED)
        self.multi_cell(w - 6, 4, note, align="R")

    def table(self, headers: list[str], rows: list[list[str]], widths: list[float], aligns: list[str] | None = None, row_height: float = 6.2, header_height: float = 7, font_size: float = 7.2) -> None:
        aligns = aligns or ["R"] * len(headers)
        total = sum(widths)
        if self.get_y() + header_height + row_height * min(len(rows), 3) > 275:
            self.add_page()
        y0 = self.get_y()
        x_right = 196
        self.set_font("Vazir", "B", font_size)
        self.set_fill_color(*NAVY)
        self.set_text_color(*WHITE)
        self.set_draw_color(*LINE)
        x = x_right
        for i, header in enumerate(headers):
            x -= widths[i]
            self.set_xy(x, y0)
            self.cell(widths[i], header_height, header, border=1, align="C", fill=True)
        y = y0 + header_height
        self.set_font("Vazir", "", font_size)
        self.set_text_color(35, 47, 61)
        for r_index, row in enumerate(rows):
            if y + row_height > 278:
                self.add_page()
                y = self.get_y()
                self.set_font("Vazir", "B", font_size)
                self.set_fill_color(*NAVY)
                self.set_text_color(*WHITE)
                x = x_right
                for i, header in enumerate(headers):
                    x -= widths[i]
                    self.set_xy(x, y)
                    self.cell(widths[i], header_height, header, border=1, align="C", fill=True)
                y += header_height
                self.set_font("Vazir", "", font_size)
                self.set_text_color(35, 47, 61)
            fill_color = (249, 250, 252) if r_index % 2 else WHITE
            self.set_fill_color(*fill_color)
            x = x_right
            for i, value in enumerate(row):
                x -= widths[i]
                self.set_xy(x, y)
                self.cell(widths[i], row_height, _shorten(str(value), 34), border=1, align=aligns[i], fill=True)
            y += row_height
        self.set_y(y + 3)

    def alert_box(self, level: str, title: str, message: str) -> None:
        colors = {"green": (232, 246, 240), "yellow": (253, 246, 228), "red": (252, 235, 235)}
        accents = {"green": GREEN, "yellow": YELLOW, "red": RED}
        self.set_fill_color(*colors.get(level, LIGHT))
        self.set_draw_color(*accents.get(level, MUTED))
        y = self.get_y()
        self.rect(14, y, 182, 16, style="DF")
        self.set_xy(17, y + 2)
        self.set_font("Vazir", "B", 9)
        self.set_text_color(*accents.get(level, NAVY))
        self.cell(0, 5, title, align="R")
        self.set_xy(17, y + 7.5)
        self.set_font("Vazir", "", 7.5)
        self.set_text_color(60, 70, 85)
        self.multi_cell(175, 4.2, message, align="R")
        self.set_y(y + 19)

    def line_chart(
        self,
        curve: list[dict],
        recommended: float,
        traditional: float,
        x_key: str = "discount_pct",
        x_max: float = 60.0,
        ticks: tuple[int, ...] = (0, 15, 30, 45, 60),
        x_suffix: str = "٪",
        chart_title: str = "سود افزایشی خالص (ریال) بر حسب درصد تخفیف",
    ) -> None:
        if not curve:
            return
        if self.get_y() > 200:
            self.add_page()
        x0, y0, width, height = 20, self.get_y() + 4, 170, 48
        values = [point["net_incremental_profit"] for point in curve]
        min_v, max_v = min(values + [0]), max(values + [0])
        if max_v == min_v:
            max_v += 1
        span = max(1.0, float(x_max))
        self.set_fill_color(250, 251, 253)
        self.set_draw_color(*LINE)
        self.rect(x0, y0, width, height, style="DF")
        zero_y = y0 + height - (0 - min_v) / (max_v - min_v) * height
        self.set_draw_color(190, 200, 212)
        self.line(x0, zero_y, x0 + width, zero_y)
        points = []
        for point in curve:
            xv = float(point.get(x_key, 0))
            px = x0 + min(span, max(0.0, xv)) / span * width
            py = y0 + height - (point["net_incremental_profit"] - min_v) / (max_v - min_v) * height
            points.append((px, py))
        self.set_draw_color(*NAVY)
        self.set_line_width(0.7)
        for i in range(1, len(points)):
            self.line(points[i - 1][0], points[i - 1][1], points[i][0], points[i][1])
        self.set_line_width(0.2)
        rx = x0 + min(span, max(0.0, float(recommended))) / span * width
        self.set_draw_color(*GREEN)
        self.line(rx, y0, rx, y0 + height)
        tx = x0 + min(span, max(0.0, float(traditional))) / span * width
        self.set_draw_color(*YELLOW)
        self.line(tx, y0, tx, y0 + height)
        self.set_font("Vazir", "", 6.5)
        self.set_text_color(*MUTED)
        for tick in ticks:
            self.set_xy(x0 + min(span, float(tick)) / span * width - 6, y0 + height + 1)
            self.cell(12, 4, to_persian_digits(tick) + x_suffix, align="C")
        self.set_xy(x0, y0 - 6)
        self.set_font("Vazir", "", 7)
        self.set_text_color(*NAVY)
        self.cell(0, 4, chart_title, align="R")
        self.set_y(y0 + height + 8)


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


def _status_color(status: str) -> tuple[int, int, int]:
    return {"GREEN": GREEN, "YELLOW": YELLOW, "RED": RED}.get(status, MUTED)


def report_pdf(report: dict) -> bytes:
    pdf = ReasonPDF()
    pdf.add_page()
    basis_label = BASIS_LABELS.get(report.get("price_basis", "nominal"), "اسمی")
    meta = [
        f"دوره: {report['period']['from_label']} تا {report['period']['to_label']}",
        f"مبنای قیمت: {basis_label}",
        f"تاریخ تولید: {report['generated_at_label']}",
    ]
    pdf.header_band("گزارش اثر مدیریتی", "خلاصه عملکرد تخفیف‌ها و فرصت‌های بهبود سود", meta)

    kpis = report["kpis"]
    status_counts = report["status_counts"]
    card_w = 43.0
    gap = 3.0
    y = pdf.get_y()
    x = 14 + 182 - card_w
    cards = [
        ("تخفیف‌های تحلیل‌شده", to_persian_digits(kpis["total_events"]) + " مورد", "در دوره انتخاب‌شده", NAVY),
        ("هزینه تخفیف کل", format_rial(kpis["total_discount"], compact=True), "مبلغ تخفیف ارائه‌شده", NAVY_SOFT),
        ("هدررفت حاشیه سود", format_rial(kpis["margin_leakage"], compact=True), "برآوردی، تخفیف‌های قرمز", RED),
        ("فرصت بازیابی سود", format_rial(kpis["potential_recovery"], compact=True), "برآوردی بر اساس داده", GREEN),
    ]
    for title, value, note, accent in cards:
        pdf.kpi_card(x, y, card_w, 23, title, value, note, accent)
        x -= card_w + gap
    pdf.set_y(y + 29)

    card_w2 = 27.0
    gap2 = 2.6
    x = 14 + 182 - card_w2
    small_cards = [
        ("سودآور", to_persian_digits(status_counts.get("GREEN", 0)), GREEN),
        ("ریسک جانشینی", to_persian_digits(status_counts.get("YELLOW", 0)), YELLOW),
        ("هدررفت سود", to_persian_digits(status_counts.get("RED", 0)), RED),
        ("سهم سودآور", to_persian_digits(f"{kpis['green_share']:.0f}") + "٪", NAVY),
        ("نرخ جانشینی", to_persian_digits(f"{(kpis['cannibalization_rate'] or 0) * 100:.0f}") + "٪", NAVY_SOFT),
        ("سود افزایشی کل", format_rial(kpis["net_profit_impact_total"], compact=True), GREEN if kpis["net_profit_impact_total"] >= 0 else RED),
    ]
    for title, value, accent in small_cards:
        pdf.kpi_card(x, y, card_w2, 17, title, value, "", accent)
        x -= card_w2 + gap2
    pdf.set_y(y + 23)

    pdf.section_title("۱. مقایسه سود اسمی و تعدیل‌شده با تورم")
    reported_inflation = report.get("reported_inflation") or 0
    pdf.paragraph(
        f"سود ناخالص اسمی دوره {format_rial(report['nominal_gp'], compact=True)} و سود تعدیل‌شده با تورم "
        f"{format_rial(report['real_gp'], compact=True)} است. مبالغ واقعی بر مبنای شاخص "
        f"{report.get('real_base_month_label') or 'آخرین دوره'} محاسبه شده‌اند. نرخ تورم سالانه مورد استفاده: "
        f"{to_persian_digits(f'{reported_inflation:.1f}')}٪."
    )
    monthly = report.get("monthly", [])[-12:]
    pdf.table(
        ["ماه", "سود ناخالص اسمی", "سود ناخالص تعدیل‌شده"],
        [[row["label"], format_rial(row["gross_profit_nominal"], compact=True), format_rial(row["gross_profit_real"], compact=True)] for row in monthly],
        [55, 65, 62],
        ["R", "C", "C"],
        font_size=7,
    )

    pdf.section_title("۲. یافته‌ها و پیشنهادهای کلیدی")
    for index, item in enumerate(report.get("recommendations", []), start=1):
        pdf.paragraph(f"{to_persian_digits(index)}. {item}", size=8.4, height=5.4)
    pdf.ln(1)

    pdf.section_title("۳. طرح‌ها و تخفیف‌های با بیشترین اثر منفی بر سود")
    top_rows = report.get("events", [])[:10]
    pdf.table(
        ["کالا", "خوشه", "نوع طرح", "فروش افزایشی", "جانشینی", "اثر سود خالص", "وضعیت"],
        [
            [
                event.get("product_name", ""),
                event.get("cluster", ""),
                (
                    f"قسطی {to_persian_digits(event.get('installment_months', 0))}م"
                    if event.get("event_type") == "installment"
                    else f"تخفیف {to_persian_digits(int(round(event.get('discount_pct', 0))))}٪"
                ),
                to_persian_digits(f"{event.get('incremental_units', 0):,.0f}"),
                "—" if event.get("cannibalization_rate") is None else to_persian_digits(f"{event.get('cannibalization_rate', 0) * 100:.0f}") + "٪",
                format_rial(event.get("net_profit_impact", 0), compact=True),
                event.get("status_label", ""),
            ]
            for event in top_rows
        ],
        [32, 17, 19, 21, 16, 36, 39],
        ["R", "R", "C", "C", "C", "C", "C"],
        font_size=6.8,
    )

    if pdf.get_y() > 210:
        pdf.add_page()
    pdf.section_title("۴. روش محاسبه و ردیابی")
    method = report.get("methodology", {})
    labels = {
        "revenue": "درآمد",
        "gross_profit": "سود ناخالص",
        "discount_cost": "هزینه تخفیف",
        "installment_pmt": "محاسبه قسط بازار ایران",
        "installment_pv": "ارزش حال فروش قسطی",
        "installment_cannibalization": "مهاجرت نقدی به قسطی",
        "baseline": "فروش مبنا و فروش افزایشی",
        "cannibalization": "جانشینی",
        "net_profit_impact": "اثر سود خالص",
        "inflation": "تعدیل تورم",
        "elasticity": "کشش قیمتی",
        "simulator": "شبیه‌ساز",
        "inflation_adjusted_profit": "سود واقعی",
        "status": "قواعد وضعیت",
        "traceability": "ردیابی",
        "causality": "محدودیت علیت",
        "currency": "واحد پول",
    }
    for key, text in method.items():
        if key not in labels:
            continue
        pdf.set_font("Vazir", "B", 7.4)
        pdf.set_text_color(*NAVY)
        pdf.multi_cell(0, 4.2, labels[key] + ":", align="R", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Vazir", "", 7.2)
        pdf.set_text_color(55, 66, 80)
        pdf.multi_cell(0, 4.2, text, align="R", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(0.6)
    pdf.ln(1)
    pdf.paragraph(
        "کیفیت داده: " + "، ".join(
            f"{quality_label}: {to_persian_digits(count)}"
            for quality_label, count in {
                "واقعی": report.get("data_quality_counts", {}).get("Actual", 0),
                "برآوردی": report.get("data_quality_counts", {}).get("Estimated", 0),
                "داده ناکافی": report.get("data_quality_counts", {}).get("Insufficient Data", 0),
            }.items()
        )
        + ". این گزارش برای تصمیم‌گیری مدیریتی است و جایگزین آزمون کنترل‌شده نیست.",
        size=7.2,
        color=MUTED,
    )
    return bytes(pdf.output())


def report_excel(report: dict) -> bytes:
    workbook = Workbook()
    header_fill = PatternFill("solid", fgColor="182B47")
    header_font = Font(name="Tahoma", bold=True, color="FFFFFF", size=10)
    title_font = Font(name="Tahoma", bold=True, color="182B47", size=16)
    body_font = Font(name="Tahoma", size=9, color="23303D")
    muted_font = Font(name="Tahoma", size=8, color="6B7C93")
    thin = Side(style="thin", color="DEE5ED")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    summary = workbook.active
    summary.title = "خلاصه مدیریتی"
    summary.sheet_view.rightToLeft = True
    summary["B2"] = "گزارش اثر مدیریتی زیج ریتیل"
    summary["B2"].font = title_font
    summary["B3"] = "خلاصه عملکرد تخفیف‌ها و فرصت‌های بهبود سود"
    summary["B3"].font = muted_font
    summary["B5"] = "دوره"
    summary["C5"] = f"{report['period']['from_label']} تا {report['period']['to_label']}"
    summary["B6"] = "مبنای قیمت"
    summary["C6"] = BASIS_LABELS.get(report.get("price_basis", "nominal"), "اسمی")
    summary["B7"] = "تاریخ تولید"
    summary["C7"] = report["generated_at_label"]
    summary["B8"] = "واحد پول"
    summary["C8"] = "ریال"
    for row in range(5, 9):
        summary[f"B{row}"].font = Font(name="Tahoma", bold=True, size=9)
        summary[f"C{row}"].font = body_font

    kpis = report["kpis"]
    summary["B10"] = "شاخص کلیدی"
    summary["C10"] = "مقدار"
    summary["B10"].fill = header_fill
    summary["C10"].fill = header_fill
    summary["B10"].font = header_font
    summary["C10"].font = header_font
    kpi_rows = [
        ("تعداد پروموشن‌ها و طرح‌های تحلیل‌شده", kpis["total_events"]),
        ("تعداد طرح‌های فروش قسطی", kpis.get("installment_events", 0)),
        ("هزینه تخفیف نقدی کل (ریال)", kpis["total_discount"]),
        ("هزینه تأمین مالی و کارمزد قسطی (ریال)", kpis.get("total_installment_cost", 0)),
        ("هدررفت برآوردی حاشیه سود (ریال)", kpis["margin_leakage"]),
        ("فرصت بازیابی سود (ریال)", kpis["potential_recovery"]),
        ("نرخ جانشینی (٪)", round((kpis["cannibalization_rate"] or 0) * 100, 1)),
        ("تعداد طرح سودآور", kpis["green_count"]),
        ("تعداد طرح با ریسک جانشینی", kpis["yellow_count"]),
        ("تعداد طرح هدررفت سود", kpis["red_count"]),
        ("سود افزایشی تخمینی پیشنهاد زیج نسبت به وضع موجود (ریال)", report["estimated_uplift_vs_traditional"]),
        ("سود ناخالص اسمی (ریال)", report["nominal_gp"]),
        ("سود ناخالص تعدیل‌شده با تورم (ریال)", report["real_gp"]),
    ]
    for i, (label, value) in enumerate(kpi_rows, start=11):
        summary[f"B{i}"] = label
        summary[f"C{i}"] = value
        summary[f"B{i}"].font = body_font
        summary[f"C{i}"].font = body_font
        summary[f"C{i}"].alignment = Alignment(horizontal="left")
        if isinstance(value, (int, float)):
            summary[f"C{i}"].number_format = "#,##0"
        summary[f"B{i}"].border = border
        summary[f"C{i}"].border = border

    summary["B26"] = "پیشنهادهای کلیدی"
    summary["B26"].font = Font(name="Tahoma", bold=True, color="182B47", size=11)
    for i, item in enumerate(report.get("recommendations", []), start=27):
        summary[f"B{i}"] = f"{i - 26}. {item}"
        summary[f"B{i}"].font = body_font
        summary[f"B{i}"].alignment = Alignment(wrap_text=True, horizontal="right")
        summary.row_dimensions[i].height = 30
    summary.column_dimensions["A"].width = 2
    summary.column_dimensions["B"].width = 58
    summary.column_dimensions["C"].width = 24

    events_sheet = workbook.create_sheet("طرح‌ها و تخفیف‌ها")
    events_sheet.sheet_view.rightToLeft = True
    headers = ["کالا", "شناسه کالا", "نوع طرح", "دسته", "خوشه شعبه", "شروع", "پایان", "تخفیف (٪)", "تعداد اقساط", "هزینه اقساط (ریال)", "فروش دوره (واحد)", "حاشیه ناخالص (٪)", "فروش افزایشی (واحد)", "جانشینی (٪)", "اثر سود خالص (ریال)", "وضعیت", "کیفیت داده"]
    for col, header in enumerate(headers, start=1):
        cell = events_sheet.cell(row=1, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
    for r, event in enumerate(report.get("events", []), start=2):
        values = [
            event.get("product_name"),
            event.get("sku"),
            event.get("event_type_label", "تخفیف نقدی"),
            event.get("category"),
            event.get("cluster"),
            event.get("start_label"),
            event.get("end_label"),
            event.get("discount_pct"),
            event.get("installment_months", 0),
            event.get("installment_cost", 0),
            event.get("promo_units"),
            event.get("gross_margin_pct"),
            event.get("incremental_units"),
            None if event.get("cannibalization_rate") is None else round(event.get("cannibalization_rate") * 100, 1),
            event.get("net_profit_impact"),
            event.get("status_label"),
            event.get("data_quality_label"),
        ]
        for col, value in enumerate(values, start=1):
            cell = events_sheet.cell(row=r, column=col, value=value)
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(horizontal="right" if col in (1, 3, 4, 5, 6, 7, 16, 17) else "center", vertical="center")
            if col in (10, 15):
                cell.number_format = "#,##0"
        if r % 2 == 0:
            for col in range(1, len(headers) + 1):
                events_sheet.cell(row=r, column=col).fill = PatternFill("solid", fgColor="F7F9FC")
    widths = [32, 13, 14, 16, 15, 17, 17, 11, 12, 18, 15, 15, 17, 13, 21, 19, 14]
    for i, width in enumerate(widths, start=1):
        events_sheet.column_dimensions[get_column_letter(i)].width = width
    events_sheet.freeze_panes = "A2"
    events_sheet.row_dimensions[1].height = 32

    nominal_sheet = workbook.create_sheet("تورم و سود واقعی")
    nominal_sheet.sheet_view.rightToLeft = True
    for col, header in enumerate(["ماه", "سود ناخالص اسمی", "سود ناخالص تعدیل‌شده", "درآمد اسمی", "درآمد تعدیل‌شده"], start=1):
        cell = nominal_sheet.cell(row=1, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")
        cell.border = border
    for r, row in enumerate(report.get("monthly", []), start=2):
        values = [row["label"], row["gross_profit_nominal"], row["gross_profit_real"], row["revenue_nominal"], row["revenue_real"]]
        for col, value in enumerate(values, start=1):
            cell = nominal_sheet.cell(row=r, column=col, value=value)
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(horizontal="right" if col == 1 else "left")
            if col > 1:
                cell.number_format = "#,##0"
    for i, width in enumerate([24, 22, 24, 22, 24], start=1):
        nominal_sheet.column_dimensions[get_column_letter(i)].width = width

    inflation_sheet = workbook.create_sheet("شاخص تورم")
    inflation_sheet.sheet_view.rightToLeft = True
    for col, header in enumerate(["ماه", "نرخ تورم ماهانه (٪)", "شاخص تجمعی"], start=1):
        cell = inflation_sheet.cell(row=1, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")
        cell.border = border
    for r, row in enumerate(report.get("inflation", []), start=2):
        for col, value in enumerate([row["label"], row["rate"], row["index"]], start=1):
            cell = inflation_sheet.cell(row=r, column=col, value=value)
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(horizontal="right" if col == 1 else "left")
            if col > 1:
                cell.number_format = "0.00"
    for i, width in enumerate([22, 20, 18], start=1):
        inflation_sheet.column_dimensions[get_column_letter(i)].width = width

    method_sheet = workbook.create_sheet("روش محاسبه")
    method_sheet.sheet_view.rightToLeft = True
    method_sheet["B2"] = "روش محاسبه و ردیابی"
    method_sheet["B2"].font = title_font
    labels = {
        "revenue": "درآمد",
        "gross_profit": "سود ناخالص",
        "discount_cost": "هزینه تخفیف",
        "installment_pmt": "محاسبه قسط بازار ایران",
        "installment_pv": "ارزش حال فروش قسطی",
        "installment_cannibalization": "مهاجرت نقدی به قسطی",
        "baseline": "فروش مبنا و افزایشی",
        "cannibalization": "جانشینی",
        "net_profit_impact": "اثر سود خالص",
        "inflation": "تعدیل تورم",
        "elasticity": "کشش قیمتی",
        "simulator": "شبیه‌ساز",
        "inflation_adjusted_profit": "سود واقعی",
        "status": "قواعد وضعیت",
        "traceability": "ردیابی",
        "causality": "محدودیت علیت",
        "currency": "واحد پول",
    }
    row = 4
    for key, label in labels.items():
        text = report.get("methodology", {}).get(key)
        if not text:
            continue
        method_sheet.cell(row=row, column=2, value=label).font = Font(name="Tahoma", bold=True, size=9, color="182B47")
        cell = method_sheet.cell(row=row, column=3, value=text)
        cell.font = body_font
        cell.alignment = Alignment(wrap_text=True, horizontal="right", vertical="top")
        method_sheet.row_dimensions[row].height = 34
        method_sheet.merge_cells(start_row=row, start_column=3, end_row=row, end_column=7)
        row += 1
    method_sheet.column_dimensions["B"].width = 26
    for col in "CDEFG":
        method_sheet.column_dimensions[col].width = 22

    buffer = BytesIO()
    workbook.save(buffer)
    return bytes(buffer.getvalue())


def simulation_pdf(result: dict, product: dict, user: str = "") -> bytes:
    pdf = ReasonPDF()
    pdf.add_page()
    is_inst = result.get("sale_mode") == "installment"
    meta = [
        f"کالا: {product.get('product_name', '')} ({product.get('sku', '')})",
        f"خوشه: {product.get('cluster', '—')}",
        f"تاریخ: {result.get('generated_at', '')[:10]}",
    ]
    if is_inst:
        pdf.header_band("گزارش شبیه‌سازی فروش قسطی", "مقایسه فروش نقدی، تخفیف سنتی، طرح قسطی انتخابی و پیشنهاد بهینه زیج", meta)
    else:
        pdf.header_band("گزارش شبیه‌سازی پروموشن", "مقایسه سناریوی بدون تخفیف، تخفیف سنتی و پیشنهاد زیج", meta)

    inputs = result["inputs"]
    pdf.section_title("۱. پارامترهای شبیه‌سازی")
    pdf.table(
        ["قیمت فروش", "بهای تمام‌شده", "موجودی", "تقاضای پایه روزانه", "کشش قیمتی", "نرخ تورم سالانه", "جانشینی", "مدت"],
        [[
            format_rial(inputs["price"]),
            format_rial(inputs["unit_cost"]),
            to_persian_digits(f"{inputs['inventory']:,.0f}"),
            to_persian_digits(f"{inputs['baseline_daily_units']:,.1f}"),
            to_persian_digits(f"{inputs['elasticity']:,.2f}"),
            to_persian_digits(f"{inputs['inflation_rate']:,.1f}") + "٪",
            to_persian_digits(f"{inputs['cannibalization_rate']:,.1f}") + "٪",
            to_persian_digits(inputs["duration_days"]) + " روز",
        ]],
        [28, 26, 20, 26, 18, 23, 18, 18],
        ["C"] * 8,
        font_size=6.8,
    )

    recommended = result["recommended"]
    pdf.set_y(pdf.get_y() + 2)
    if is_inst:
        plan = result.get("recommended_plan") or {}
        pdf.kpi_card(106, pdf.get_y(), 90, 22, "پیشنهاد بهینه زیج برای فروش قسطی", plan.get("label", "—"), "حداکثر سود افزایشی خالص ارزش‌حال‌شده با محدودیت موجودی", GREEN)
        pdf.kpi_card(14, pdf.get_y(), 88, 22, "سود افزایشی خالص ارزش‌حال‌شده", format_rial(recommended["net_incremental_profit"], compact=True), f"در برابر سود ظاهری اسمی {format_rial(recommended.get('nominal_net_incremental_profit', 0), compact=True)}", NAVY)
        pdf.set_y(pdf.get_y() + 27)

        selected = result.get("selected") or recommended
        ue = selected.get("unit_economics") or {}
        pdf.section_title("۲. ساختار قسطی انتخابی (به‌ازای هر واحد کالا)")
        pdf.table(
            ["پیش‌پرداخت", "مبلغ هر قسط", "جمع پرداختی مشتری", "کارمزد پلتفرم", "هزینه زمانی پول", "ارزش حال دریافتی", "نرخ سر‌به‌سر ماهانه"],
            [[
                format_rial(ue.get("down_payment", 0), compact=True),
                format_rial(ue.get("monthly_installment", 0), compact=True),
                format_rial(ue.get("customer_total_paid", 0), compact=True),
                format_rial(ue.get("platform_fee", 0), compact=True),
                format_rial(ue.get("financing_cost", 0), compact=True),
                format_rial(ue.get("pv_inflow", 0), compact=True),
                to_persian_digits(f"{ue.get('breakeven_monthly_rate_pct', 0):.2f}") + "٪",
            ]],
            [25, 27, 28, 24, 26, 28, 24],
            ["C"] * 7,
            font_size=6.8,
        )

        pdf.section_title("۳. نمودار سود واقعی بر حسب تعداد اقساط")
        max_m = max((pt.get("months", 0) for pt in result.get("curve", [])), default=18)
        pdf.line_chart(
            result["curve"],
            plan.get("months", 0),
            inputs.get("installment_months", 0),
            x_key="months",
            x_max=float(max(18, max_m)),
            ticks=(0, 3, 6, 9, 12, 15, 18),
            x_suffix=" قسط",
            chart_title="سود افزایشی خالص ارزش‌حال‌شده (ریال) بر حسب تعداد اقساط",
        )
    else:
        pdf.kpi_card(106, pdf.get_y(), 90, 22, "درصد تخفیف پیشنهادی زیج", to_persian_digits(f"{result['recommended_discount']:.0f}") + "٪", "نقطه حداکثر سود افزایشی خالص با محدودیت موجودی", GREEN)
        pdf.kpi_card(14, pdf.get_y(), 88, 22, "سود افزایشی خالص (تعدیل‌شده با تورم)", format_rial(recommended["real_net_incremental_profit"], compact=True), "در مقایسه با عدم اجرای تخفیف", NAVY)
        pdf.set_y(pdf.get_y() + 27)

        pdf.section_title("۲. نمودار بهینه‌سازی سود")
        pdf.line_chart(result["curve"], result["recommended_discount"], result["traditional"]["discount_pct"])

    pdf.section_title("۴. مقایسه سناریوها" if is_inst else "۳. مقایسه سناریوها")
    comparison = result["comparison"]
    pdf.table(
        ["سناریو", "طرح / تخفیف", "حجم فروش", "درآمد", "سود ناخالص", "هزینه طرح", "سود افزایشی خالص", "سود واقعی افزایشی"],
        [[
            item["label"],
            (
                f"{to_persian_digits(item.get('installment_months', 0))} قسط"
                if item.get("installment_months", 0) > 0
                else to_persian_digits(f"{item['discount_pct']:.0f}") + "٪"
            ),
            to_persian_digits(f"{item['sold_volume']:,.0f}"),
            format_rial(item["revenue"], compact=True),
            format_rial(item["gross_profit"], compact=True),
            format_rial(item.get("installment_cost", 0) + item.get("discount_cost", 0), compact=True),
            format_rial(item["net_incremental_profit"], compact=True),
            format_rial(item["real_net_incremental_profit"], compact=True),
        ] for item in comparison],
        [27, 15, 18, 24, 24, 21, 26, 25],
        ["R", "C", "C", "C", "C", "C", "C", "C"],
        font_size=6.8,
    )

    stock = result["stock_alert"]
    pdf.section_title("۵. هشدار موجودی" if is_inst else "۴. هشدار موجودی")
    coverage = stock.get("coverage_pct") or 0
    pdf.alert_box(stock["level"], stock["label"], stock["message"] + f" پوشش موجودی: {to_persian_digits(f'{coverage:.0f}')}٪")
    pdf.section_title("۶. مفروضات و روش" if is_inst else "۵. مفروضات و روش")
    for item in result.get("assumptions", []):
        pdf.paragraph("• " + item, size=7.6, height=4.6)
    pdf.paragraph(
        "این خروجی بر پایه داده تاریخی و مفروضات انتخابی تولید شده است و پیش‌بینی قطعی نیست. "
        "برای اعتبارسنجی، اجرای آزمون کنترل‌شده در شعبه‌های منتخب توصیه می‌شود.",
        size=7.2,
        color=MUTED,
    )
    return bytes(pdf.output())
