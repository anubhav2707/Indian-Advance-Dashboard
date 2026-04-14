import io
import re
from datetime import datetime
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch, mm
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ── Colour palette ─────────────────────────────────────────────────────────────
DARK_BLUE = colors.HexColor("#0D1B2A")
ACCENT = colors.HexColor("#1A6B8A")
LIGHT_BG = colors.HexColor("#F4F7FA")
MID_GREY = colors.HexColor("#B0B8C1")
TEXT_DARK = colors.HexColor("#1C1C1C")
TEXT_MUTED = colors.HexColor("#555555")
TABLE_HEADER_BG = colors.HexColor("#1A6B8A")
TABLE_ROW_ALT = colors.HexColor("#EAF2F8")


def _build_styles():
    base = getSampleStyleSheet()

    custom = {
        "report_title": ParagraphStyle(
            "report_title",
            fontName="Helvetica-Bold",
            fontSize=22,
            textColor=colors.white,
            alignment=TA_CENTER,
            spaceAfter=4,
        ),
        "report_subtitle": ParagraphStyle(
            "report_subtitle",
            fontName="Helvetica",
            fontSize=11,
            textColor=colors.HexColor("#AECDD8"),
            alignment=TA_CENTER,
            spaceAfter=0,
        ),
        "h1": ParagraphStyle(
            "h1",
            fontName="Helvetica-Bold",
            fontSize=16,
            textColor=DARK_BLUE,
            spaceBefore=14,
            spaceAfter=6,
            borderPad=4,
        ),
        "h2": ParagraphStyle(
            "h2",
            fontName="Helvetica-Bold",
            fontSize=13,
            textColor=ACCENT,
            spaceBefore=12,
            spaceAfter=4,
        ),
        "h3": ParagraphStyle(
            "h3",
            fontName="Helvetica-Bold",
            fontSize=11,
            textColor=TEXT_DARK,
            spaceBefore=8,
            spaceAfter=3,
        ),
        "body": ParagraphStyle(
            "body",
            fontName="Helvetica",
            fontSize=9.5,
            textColor=TEXT_DARK,
            leading=14,
            spaceAfter=3,
        ),
        "bullet_item": ParagraphStyle(
            "bullet_item",
            fontName="Helvetica",
            fontSize=9.5,
            textColor=TEXT_DARK,
            leading=13,
            leftIndent=12,
        ),
        "code": ParagraphStyle(
            "code",
            fontName="Courier",
            fontSize=8.5,
            textColor=TEXT_DARK,
            backColor=LIGHT_BG,
            leading=12,
            leftIndent=10,
            rightIndent=10,
            spaceAfter=4,
        ),
        "footer": ParagraphStyle(
            "footer",
            fontName="Helvetica",
            fontSize=7.5,
            textColor=MID_GREY,
            alignment=TA_CENTER,
        ),
    }
    return custom


def _inline_format(text: str) -> str:
    """Convert inline markdown to reportlab XML."""
    # Escape existing XML chars first (except in tags we add)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    # Bold
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    # Italic
    text = re.sub(r"\*(.+?)\*", r"<i>\1</i>", text)
    # Inline code
    text = re.sub(r"`([^`]+)`", r'<font name="Courier" size="8">\1</font>', text)
    return text


def _header_block(story, title: str, subtitle: str):
    """Dark banner header at top of first page."""
    header_data = [[
        Paragraph(title, _build_styles()["report_title"]),
    ]]
    t = Table(header_data, colWidths=[170 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), DARK_BLUE),
        ("TOPPADDING", (0, 0), (-1, -1), 18),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 14),
        ("RIGHTPADDING", (0, 0), (-1, -1), 14),
        ("ROUNDEDCORNERS", [4, 4, 4, 4]),
    ]))
    story.append(t)

    sub_data = [[Paragraph(subtitle, _build_styles()["report_subtitle"])]]
    sub_t = Table(sub_data, colWidths=[170 * mm])
    sub_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), DARK_BLUE),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 18),
        ("LEFTPADDING", (0, 0), (-1, -1), 14),
        ("RIGHTPADDING", (0, 0), (-1, -1), 14),
    ]))
    story.append(sub_t)
    story.append(Spacer(1, 10))


def _parse_table(lines: list, styles: dict) -> Optional[Table]:
    """Parse a markdown table and return a reportlab Table or None."""
    rows = []
    for line in lines:
        if re.match(r"^\|[-| :]+\|$", line.strip()):
            continue  # separator row
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(cells)

    if not rows:
        return None

    col_count = max(len(r) for r in rows)
    # Pad rows
    rows = [r + [""] * (col_count - len(r)) for r in rows]

    col_width = (170 * mm) / col_count

    styled_rows = []
    for ri, row in enumerate(rows):
        style = styles["h3"] if ri == 0 else styles["body"]
        styled_rows.append([Paragraph(_inline_format(cell), style) for cell in row])

    t = Table(styled_rows, colWidths=[col_width] * col_count, repeatRows=1)
    ts = TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), TABLE_HEADER_BG),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, TABLE_ROW_ALT]),
        ("GRID", (0, 0), (-1, -1), 0.4, MID_GREY),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ])
    t.setStyle(ts)
    return t


def _markdown_to_story(text: str, styles: dict) -> list:
    story = []
    lines = text.split("\n")
    i = 0
    bullet_buffer = []

    def flush_bullets():
        if bullet_buffer:
            items = [
                ListItem(
                    Paragraph(_inline_format(b), styles["bullet_item"]),
                    leftIndent=18,
                    bulletColor=ACCENT,
                )
                for b in bullet_buffer
            ]
            story.append(ListFlowable(items, bulletType="bullet", start="•", leftIndent=10))
            bullet_buffer.clear()

    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()

        # ── H1
        if line.startswith("# ") and not line.startswith("## "):
            flush_bullets()
            story.append(Paragraph(_inline_format(line[2:]), styles["h1"]))
            story.append(HRFlowable(width="100%", thickness=1.2, color=ACCENT, spaceAfter=4))
            i += 1
            continue

        # ── H2
        if line.startswith("## "):
            flush_bullets()
            story.append(Spacer(1, 4))
            story.append(Paragraph(_inline_format(line[3:]), styles["h2"]))
            i += 1
            continue

        # ── H3
        if line.startswith("### "):
            flush_bullets()
            story.append(Paragraph(_inline_format(line[4:]), styles["h3"]))
            i += 1
            continue

        # ── H4
        if line.startswith("#### "):
            flush_bullets()
            story.append(Paragraph(_inline_format(line[5:]), styles["h3"]))
            i += 1
            continue

        # ── Horizontal rule
        if re.match(r"^---+$", line.strip()) or re.match(r"^===+$", line.strip()):
            flush_bullets()
            story.append(HRFlowable(width="100%", thickness=0.5, color=MID_GREY, spaceBefore=4, spaceAfter=4))
            i += 1
            continue

        # ── Markdown table (look ahead for | lines)
        if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[-| :]+\|", lines[i + 1]):
            flush_bullets()
            table_lines = []
            while i < len(lines) and lines[i].startswith("|"):
                table_lines.append(lines[i])
                i += 1
            t = _parse_table(table_lines, styles)
            if t:
                story.append(Spacer(1, 4))
                story.append(t)
                story.append(Spacer(1, 6))
            continue

        # ── Bullet point (-, *, or numbered)
        bullet_match = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)", line)
        if bullet_match:
            bullet_buffer.append(bullet_match.group(3))
            i += 1
            continue
        else:
            flush_bullets()

        # ── Empty line
        if not line.strip():
            story.append(Spacer(1, 5))
            i += 1
            continue

        # ── Regular paragraph
        story.append(Paragraph(_inline_format(line), styles["body"]))
        i += 1

    flush_bullets()
    return story


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MID_GREY)
    page_num = f"Page {doc.page}"
    canvas.drawRightString(A4[0] - 0.75 * inch, 0.5 * inch, page_num)
    canvas.drawString(
        0.75 * inch,
        0.5 * inch,
        "Quant Strategy Analyzer | NSE/BSE Focus | Confidential",
    )
    canvas.restoreState()


def generate_pdf(markdown_text: str, title: str = "Strategy Analysis") -> bytes:
    """
    Convert a markdown strategy report to a professional PDF.
    Returns raw bytes suitable for st.download_button.
    """
    buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=0.75 * inch,
        leftMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
        title=title,
        author="Quant Strategy Analyzer",
    )

    styles = _build_styles()
    story = []

    # Cover header
    subtitle = f"Generated: {datetime.now().strftime('%d %b %Y  %H:%M IST')} | {title}"
    _header_block(story, "Quant Strategy Analysis Report", subtitle)
    story.append(Spacer(1, 6))

    # Body
    story += _markdown_to_story(markdown_text, styles)

    # Footer note
    story.append(Spacer(1, 20))
    story.append(HRFlowable(width="100%", thickness=0.5, color=MID_GREY))
    story.append(Spacer(1, 4))
    story.append(
        Paragraph(
            "This report is generated by an AI-assisted quant strategy analyzer. "
            "It is for research and educational purposes only and does not constitute financial advice. "
            "Always validate strategies with rigorous backtesting and consult a SEBI-registered advisor before trading.",
            styles["footer"],
        )
    )

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()
