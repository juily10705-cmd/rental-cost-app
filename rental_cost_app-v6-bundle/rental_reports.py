# ==========================================
# rental_reports.py - CSV 與 PDF 比較報表匯出
# ==========================================
import os
from datetime import datetime
import pandas as pd
from fpdf import FPDF


def find_chinese_font():
    candidates = [
        "C:/Windows/Fonts/msjh.ttc",
        "C:/Windows/Fonts/kaiu.ttf",
        "C:/Windows/Fonts/simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def generate_comparison_pdf(df_summary: pd.DataFrame, period_label: str, habits: dict) -> bytes:
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.add_page()

    font_path = find_chinese_font()
    use_unicode = False
    if font_path:
        try:
            pdf.add_font("CJK", "", font_path)
            pdf.set_font("CJK", size=14)
            use_unicode = True
        except Exception:
            pdf.set_font("Helvetica", size=12)
    else:
        pdf.set_font("Helvetica", size=12)

    title = f"租屋真實成本比較報表 ({period_label})" if use_unicode else f"Rental Cost Comparison Report ({period_label})"
    pdf.cell(0, 10, title, new_x="LMARGIN", new_y="NEXT")

    gh = habits["globalHabits"]
    sub = (
        f"計算基準：夏月用電 {gh['summerMonthlyKwh']} 度/月、非夏月 {gh['nonSummerMonthlyKwh']} 度/月、自備網路基準 {gh['neededInternetCost']} 元/月 | 產出日期：{datetime.now().strftime('%Y-%m-%d')}"
        if use_unicode
        else f"Summer: {gh['summerMonthlyKwh']} kWh/mo, Non-Summer: {gh['nonSummerMonthlyKwh']} kWh/mo | Date: {datetime.now().strftime('%Y-%m-%d')}"
    )
    pdf.set_font_size(9)
    pdf.cell(0, 7, sub, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    cols = list(df_summary.columns)
    if len(cols) == 13:
        col_widths = [38, 28, 22, 18, 18, 19, 18, 18, 19, 20, 18, 14, 19]
    else:
        col_widths = [50, 23, 23, 25, 23, 23, 25, 25, 23, 18, 22][: len(cols)]

    pdf.set_fill_color(30, 58, 95)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font_size(8)
    for col, w in zip(cols, col_widths):
        header_txt = str(col) if use_unicode else col.encode("ascii", "ignore").decode("ascii")
        pdf.cell(w, 8, header_txt, border=1, fill=True, align="C")
    pdf.ln()

    pdf.set_text_color(20, 20, 20)
    for idx, row in df_summary.iterrows():
        fill = idx % 2 == 1
        pdf.set_fill_color(245, 248, 252)
        for col, w in zip(cols, col_widths):
            val = str(row[col])
            if not use_unicode:
                val = val.encode("ascii", "ignore").decode("ascii")
            if len(val) > 20 and col == cols[0]:
                val = val[:18] + ".."
            align = "L" if col == cols[0] else "R"
            pdf.cell(w, 8, val, border=1, fill=fill, align=align)
        pdf.ln()

    return bytes(pdf.output())
