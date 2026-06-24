from __future__ import annotations

from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


OUTPUT = Path(__file__).with_name("welspun_corp_equity_research_report_2026-06-11.pdf")

SOURCE_URLS = {
    "Official website": "https://www.welspuncorp.com/",
    "Financial results page": "https://www.welspuncorp.com/financial-results.php",
    "Q4 FY26 audited results": "https://www.welspuncorp.com/uploads/investor_data/investorreport_Financial%20year%202025%20-%202026_1632.pdf",
    "Q4 FY26 investor presentation": "https://www.welspuncorp.com/uploads/investor_data/investorreport_Financial%20year%202025%20-%202026_1638.pdf",
    "Credit rating update": "https://www.welspuncorp.com/uploads/investor_data/investorreport__1569.pdf",
    "Screener consolidated snapshot": "https://www.screener.in/company/WELCORP/consolidated/",
}


def pct(new: float, old: float) -> str:
    return f"{((new / old) - 1) * 100:.1f}%"


def p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(text, style)


def bullets(items: list[str], style: ParagraphStyle) -> ListFlowable:
    return ListFlowable(
        [ListItem(Paragraph(item, style), leftIndent=12) for item in items],
        bulletType="bullet",
        start="circle",
        leftIndent=16,
        bulletFontName="Helvetica",
        bulletFontSize=7,
    )


def table(data: list[list[str]], col_widths: list[float] | None = None, header_rows: int = 1) -> Table:
    header_style = ParagraphStyle(
        "TableHeader",
        fontName="Helvetica-Bold",
        fontSize=7.6,
        leading=9.2,
        textColor=colors.white,
        wordWrap="CJK",
    )
    body_style = ParagraphStyle(
        "TableBody",
        fontName="Helvetica",
        fontSize=7.4,
        leading=9.0,
        textColor=colors.black,
        wordWrap="CJK",
    )
    wrapped = []
    for row_idx, row in enumerate(data):
        style = header_style if row_idx < header_rows else body_style
        wrapped.append([Paragraph(str(cell), style) for cell in row])

    t = Table(wrapped, colWidths=col_widths, hAlign="LEFT", repeatRows=header_rows)
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, header_rows - 1), colors.HexColor("#17324D")),
                ("TEXTCOLOR", (0, 0), (-1, header_rows - 1), colors.white),
                ("FONTNAME", (0, 0), (-1, header_rows - 1), "Helvetica-Bold"),
                ("FONTNAME", (0, header_rows), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.3),
                ("LEADING", (0, 0), (-1, -1), 10.2),
                ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B8C4D1")),
                ("ROWBACKGROUNDS", (0, header_rows), (-1, -1), [colors.white, colors.HexColor("#F3F7FB")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return t


def draw_page(canvas, doc):
    canvas.saveState()
    width, height = A4
    canvas.setFillColor(colors.white)
    canvas.rect(0, 0, width, height, stroke=0, fill=1)
    canvas.setStrokeColor(colors.HexColor("#17324D"))
    canvas.setLineWidth(0.5)
    canvas.line(doc.leftMargin, height - 1.25 * cm, width - doc.rightMargin, height - 1.25 * cm)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#5E6B78"))
    canvas.drawString(doc.leftMargin, height - 0.95 * cm, "Welspun Corp Ltd. Equity Research | Prepared 11 June 2026")
    canvas.drawRightString(width - doc.rightMargin, 0.8 * cm, f"Page {doc.page}")
    canvas.restoreState()


def build_report() -> None:
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            "TitleCenter",
            parent=styles["Title"],
            fontName="Helvetica-Bold",
            fontSize=22,
            leading=26,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#17324D"),
            spaceAfter=10,
        )
    )
    styles.add(
        ParagraphStyle(
            "Subtitle",
            parent=styles["Normal"],
            fontSize=10,
            leading=14,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#435466"),
            spaceAfter=18,
        )
    )
    styles.add(
        ParagraphStyle(
            "H1",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=18,
            textColor=colors.HexColor("#17324D"),
            spaceBefore=10,
            spaceAfter=6,
        )
    )
    styles.add(
        ParagraphStyle(
            "H2",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=11.5,
            leading=14,
            textColor=colors.HexColor("#1F4E79"),
            spaceBefore=7,
            spaceAfter=4,
        )
    )
    styles.add(
        ParagraphStyle(
            "Body",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=9.2,
            leading=12.2,
            spaceAfter=5,
            alignment=TA_LEFT,
        )
    )
    styles.add(
        ParagraphStyle(
            "Small",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=9.5,
            textColor=colors.HexColor("#4D5966"),
            spaceAfter=4,
        )
    )
    styles.add(
        ParagraphStyle(
            "Callout",
            parent=styles["BodyText"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=13,
            textColor=colors.HexColor("#0B3D2E"),
            backColor=colors.HexColor("#EAF6EF"),
            borderColor=colors.HexColor("#9CC7AA"),
            borderWidth=0.5,
            borderPadding=7,
            spaceBefore=8,
            spaceAfter=8,
        )
    )

    doc = SimpleDocTemplate(
        str(OUTPUT),
        pagesize=A4,
        rightMargin=1.35 * cm,
        leftMargin=1.35 * cm,
        topMargin=1.6 * cm,
        bottomMargin=1.2 * cm,
        title="Welspun Corp Equity Research Report",
        author="OpenAI Codex",
    )

    story: list = []

    story.append(p("Welspun Corp Ltd. (WELCORP)", styles["TitleCenter"]))
    story.append(p("Detailed Equity Research Report | Latest available financial data as of 11 June 2026", styles["Subtitle"]))
    story.append(
        p(
            "<b>Investment call: HOLD / ACCUMULATE ON DIPS.</b> This is not a clean fresh-buy at the 11 June 2026 quote of Rs. 1,392, because valuation already prices in much of the FY27 growth plan. It is also not a sell for existing investors, given the strong order book, net-cash balance sheet, operating cash generation and FY27 EBITDA guidance. Suggested action: hold existing positions; add only on declines toward Rs. 1,250-1,300; reassess or trim if the stock moves materially above Rs. 1,550 without an upgrade to FY27/FY28 earnings visibility.",
            styles["Callout"],
        )
    )

    story.append(table(
        [
            ["Ticker", "Exchange", "Market price", "Market cap", "Trailing P/E", "Report basis"],
            ["WELCORP", "NSE/BSE", "Rs. 1,392 at 11 Jun 2026, 2:11 p.m. IST", "Rs. 36,733 cr", "22.8x", "Consolidated FY26 audited results"],
        ],
        [2.0 * cm, 1.8 * cm, 4.5 * cm, 2.8 * cm, 1.8 * cm, 5.1 * cm],
    ))
    story.append(Spacer(1, 6))
    story.append(
        p(
            "Note: This report is informational research, not personalized investment advice. Market prices are point-in-time snapshots and should be rechecked before trading.",
            styles["Small"],
        )
    )

    story.append(p("Executive Summary", styles["H1"]))
    story.append(
        bullets(
            [
                "Welspun Corp is a global pipe-solutions and building-materials platform. Its core franchise is large-diameter steel line pipes for oil, gas and water transmission, complemented by ductile iron pipes, TMT rebars, stainless steel pipes/tubes/bars, pig iron, Sintex water tanks and plastic pipes.",
                "FY26 was operationally strong: revenue rose to Rs. 16,770 cr, EBITDA rose to Rs. 2,371 cr and margin improved to about 14.1%. Reported PAT fell to Rs. 1,613 cr from Rs. 1,908 cr because FY25 had large one-off gains; adjusted PAT grew sharply from Rs. 1,133 cr to Rs. 1,613 cr.",
                "The balance sheet is the main comfort. Net cash improved to Rs. 1,627 cr despite Rs. 2,532 cr capex, operating cash flow was Rs. 3,204 cr and ROCE was above 22%. Finance cost fell 34% YoY.",
                "The order book is large at about Rs. 25,350 cr, with US spiral mill visibility through FY28. Management guides FY27 revenue of Rs. 20,000 cr and EBITDA of Rs. 2,850 cr, implying about 19%-20% growth over FY26 actuals.",
                "The valuation no longer offers a large margin of safety. At Rs. 1,392, the stock trades at 22.8x trailing earnings and roughly 12.3x FY27 guided EV/EBITDA after adjusting for FY26 net cash. That supports a hold/accumulate-on-dips stance rather than an outright aggressive buy.",
            ],
            styles["Body"],
        )
    )

    story.append(p("Business Overview", styles["H1"]))
    story.append(
        p(
            "Welspun Corp Ltd. is the flagship pipe-solutions company of Welspun World. The company describes itself as a one-stop service provider for pipe solutions ranging from 1.5 inches to 143 inches, with a global footprint across six continents and more than 50 countries. It ranks among the leading global line-pipe manufacturers and has manufacturing/marketing presence in India, the United States and Saudi Arabia.",
            styles["Body"],
        )
    )
    story.append(
        p(
            "The company has shifted from being primarily a large-diameter line-pipe manufacturer toward a broader infrastructure and building-materials platform. This matters because line pipes are project-cycle driven, while DI pipes, TMT bars, stainless products and Sintex-branded products can diversify end-markets and margin pools.",
            styles["Body"],
        )
    )
    story.append(table(
        [
            ["Business area", "Products", "End markets / demand drivers"],
            ["Line pipes", "LSAW, HSAW/spiral, ERW/HFW/HFIW pipes; coating, bending and double-jointing", "Oil & gas transmission, LNG, water pipelines, hydrogen/CCUS, cross-country pipelines, export projects"],
            ["Ductile iron pipes", "DI pipes for potable water and sewage systems", "Jal Jeevan Mission, AMRUT 2.0, irrigation, river linking, KSA water networks"],
            ["Stainless steel", "SS pipes, tubes and bars", "Energy, defence, aerospace, nuclear, boiler tubes, oil & gas, petrochemicals, engineering"],
            ["Building materials", "Sintex water tanks, plastic pipes, OPVC pipes, interiors", "Residential, commercial and rural/urban water-storage markets"],
            ["Steel products", "TMT rebars, steel billets, pig iron/hot metal", "Construction and infrastructure value chain"],
        ],
        [2.8 * cm, 5.4 * cm, 9.8 * cm],
    ))

    story.append(p("Business Model", styles["H1"]))
    story.append(
        bullets(
            [
                "<b>Order-led manufacturing:</b> Large line-pipe projects are won through prequalification, tendering, technical approvals and execution credentials. Revenue recognition can be lumpy because project dispatches depend on customer schedules.",
                "<b>Steel-price pass-through:</b> Management notes that revenue is a function of input steel prices, which are largely pass-through in the line-pipe model. This reduces but does not eliminate margin risk, because timing, inventory and bid discipline still matter.",
                "<b>Geography-led localization:</b> Plants in India and the US, plus Saudi participation, let the company supply regional energy/water projects with lower logistics friction and better eligibility for local procurement.",
                "<b>Value-added mix:</b> DI pipes, stainless products and coated/critical-grade line pipes can improve margin stability versus plain commodity steel products.",
                "<b>B2C/B2B extension:</b> Sintex adds a branded consumer/building-materials channel, while line pipes and DI pipes remain institutional/project businesses.",
            ],
            styles["Body"],
        )
    )

    story.append(p("Markets Catered", styles["H1"]))
    story.append(
        bullets(
            [
                "<b>India:</b> gas grid expansion, city gas distribution, LPG/PNG pipelines, LNG infrastructure, irrigation, river-linking, JJM and AMRUT water spending.",
                "<b>United States:</b> LNG-linked pipelines, energy-security spending, power demand from data centers and renewed oil-pipeline investment. The US spiral mill is booked through FY28, according to the FY26 investor presentation.",
                "<b>Middle East / Saudi Arabia:</b> Aramco oil & gas projects, water and sewage networks, Vision 2030 infrastructure and import substitution. Welspun expects US and KSA capacity expansions and a KSA greenfield DI plant to be commissioned in FY27.",
                "<b>Exports:</b> project opportunities cited by management include Indonesia, Australia, Latin America, Europe, the Middle East and Africa.",
            ],
            styles["Body"],
        )
    )

    story.append(PageBreak())
    story.append(p("Financial Performance Analysis", styles["H1"]))
    story.append(p("Consolidated results are in Rs. crore unless stated otherwise.", styles["Small"]))
    story.append(table(
        [
            ["Metric", "FY24", "FY25", "FY26", "FY26 YoY view"],
            ["Revenue from operations", "17,340", "13,978", "16,770", f"+{pct(16770, 13978)} vs FY25"],
            ["EBITDA", "1,804", "1,858", "2,371", f"+{pct(2371, 1858)} vs FY25"],
            ["EBITDA margin", "10.3%", "13.1%", "14.0%", "Margin expanded 90 bps"],
            ["Reported PAT", "1,136", "1,908", "1,613", "-15% due to FY25 one-offs"],
            ["PAT ex exceptional items", "n.a.", "1,133", "1,613", "+42% on adjusted base"],
            ["EPS (Rs.)", "42.44", "72.80", "61.23", "Reported EPS down on one-offs"],
            ["Operating cash flow", "1,306", "1,504", "3,204", "Strong cash conversion"],
            ["Free cash flow", "1,007", "651", "672", "Positive despite capex"],
            ["ROCE", "20.0%", "21.0%", "22.3%", "Above management guardrail"],
            ["Net debt / (cash)", "387", "(1,049)", "(1,627)", "Net cash strengthened"],
        ],
        [4.8 * cm, 2.2 * cm, 2.2 * cm, 2.2 * cm, 6.2 * cm],
    ))
    story.append(Spacer(1, 8))
    story.append(table(
        [
            ["Q4 metric", "Q4 FY25", "Q3 FY26", "Q4 FY26", "Interpretation"],
            ["Revenue", "3,925", "4,532", "4,313", "Sequential moderation; YoY growth"],
            ["EBITDA", "503", "616", "539", "Still strong versus historical run-rate"],
            ["Finance cost", "88", "51", "49", "Deleveraging benefit visible"],
            ["PAT reported", "698", "456", "370", "Down YoY because Q4 FY25 had exceptional gains"],
            ["PAT ex exceptional", "290", "456", "370", "Adjusted YoY growth of about 28%"],
        ],
        [3.5 * cm, 2.5 * cm, 2.5 * cm, 2.5 * cm, 7.0 * cm],
    ))

    story.append(p("Segment Analysis", styles["H2"]))
    story.append(table(
        [
            ["Segment", "FY26 revenue", "Revenue share", "FY26 segment result", "Comment"],
            ["Steel products", "16,134", "96.2%", "2,027", "Core profit engine; includes line pipes, DI, TMT, SS and related steel products"],
            ["Others incl. plastic", "636", "3.8%", "(102)", "Sintex and related products are still in investment/ramp-up phase"],
            ["Total", "16,770", "100.0%", "1,925 before unallocated/finance/JV", "Steel remains dominant"],
        ],
        [3.2 * cm, 2.5 * cm, 2.2 * cm, 3.2 * cm, 6.9 * cm],
    ))
    story.append(
        p(
            "The segment mix explains both the opportunity and the risk. The core steel-products platform is profitable and has order visibility. The plastic/building-materials portfolio gives Welspun a larger addressable market, but it needs scale, brand investment and distribution execution before it becomes a meaningful consolidated profit contributor.",
            styles["Body"],
        )
    )

    story.append(p("Operating Metrics", styles["H2"]))
    story.append(table(
        [
            ["Volume metric", "FY25", "FY26", "YoY"],
            ["Line pipe sales volume", "852 KMT", "954 KMT", "+12%"],
            ["DI pipe sales volume", "272 KMT", "342 KMT", "+26%"],
            ["Stainless steel bars", "18.9 KMT", "27.2 KMT", "+44%"],
            ["Stainless steel pipes", "4.8 KMT", "5.2 KMT", "+9%"],
            ["TMT rebars", "211 KMT", "185 KMT", "-12%"],
        ],
        [5.0 * cm, 3.0 * cm, 3.0 * cm, 3.0 * cm],
    ))

    story.append(p("Balance Sheet And Cash Flow", styles["H2"]))
    story.append(
        bullets(
            [
                "FY26 net cash of Rs. 1,627 cr gives Welspun strategic flexibility for US/KSA/DI/Sintex capex and reduces downside from interest-rate or refinancing shocks.",
                "Operating cash flow of Rs. 3,204 cr was supported by negative net working capital, aided by customer advances. This is useful but should not be treated as permanently recurring in every cycle.",
                "Capex was Rs. 2,532 cr in FY26, meaning the company is investing heavily while still generating positive FCF.",
                "CARE/CRISIL reaffirmed short-term A1+ ratings, while CARE's long-term bank/NCD rating was AA+; Stable in the December 2025 rating update.",
            ],
            styles["Body"],
        )
    )

    story.append(p("Valuation", styles["H1"]))
    story.append(table(
        [
            ["Valuation input", "Value"],
            ["Share price snapshot", "Rs. 1,392 at 11 Jun 2026, 2:11 p.m. IST"],
            ["Market capitalization", "Rs. 36,733 cr"],
            ["FY26 net cash", "Rs. 1,627 cr"],
            ["Approx enterprise value", "Rs. 35,106 cr"],
            ["FY26 EV/EBITDA", "14.8x"],
            ["FY27 guided EV/EBITDA", "12.3x on Rs. 2,850 cr guided EBITDA"],
            ["Trailing P/E", "22.8x"],
            ["Price/book", "About 4.0x using book value of Rs. 347/share"],
            ["Dividend yield", "0.36%"],
        ],
        [6.0 * cm, 10.5 * cm],
    ))
    story.append(
        p(
            "A fair-value range can be framed by applying 12x-13x EV/EBITDA to FY27 guided EBITDA of Rs. 2,850 cr, then adding FY26 net cash. That gives an equity value of roughly Rs. 35,800-38,700 cr, or about Rs. 1,360-1,470 per share using about 26.38 cr shares. A more bullish 14x multiple takes fair value toward Rs. 1,575, but that requires confidence that FY27 commissioning, order conversion and margins will remain ahead of guidance. At the current price, upside exists but the risk-reward is not compelling enough for an unconditional buy.",
            styles["Body"],
        )
    )

    story.append(p("Moat Assessment", styles["H1"]))
    story.append(
        p(
            "Welspun has a moderate but real moat in line pipes and related infrastructure products. The moat is not based on patents or consumer lock-in; it is based on technical approvals, project references, global manufacturing reach, procurement capability, execution reliability and balance-sheet capacity.",
            styles["Body"],
        )
    )
    story.append(
        bullets(
            [
                "<b>Customer approvals:</b> More than 50 approvals from oil & gas majors create prequalification barriers for critical projects.",
                "<b>Project track record:</b> Complex onshore/offshore projects for customers such as Saudi Aramco, TC Energy, Sonatrach and others strengthen credibility in future bids.",
                "<b>Scale and geography:</b> India, US and Saudi exposure helps the company participate in regional procurement cycles and reduces single-market dependence.",
                "<b>Balance sheet:</b> Net cash and strong OCF let the company pursue capex while many competitors may be constrained.",
                "<b>Brand extension:</b> Sintex provides a known consumer-facing brand, but this moat is still being integrated into Welspun's consolidated economics.",
            ],
            styles["Body"],
        )
    )

    story.append(p("SWOT Analysis", styles["H1"]))
    story.append(table(
        [
            ["Strengths", "Weaknesses"],
            [
                "Global line-pipe scale; strong order book; technical approvals; net-cash balance sheet; improving ROCE; strong operating cash flow; diversified geography; value-added DI/SS products; Sintex brand option.",
                "Project-cycle lumpiness; high dependence on steel-products segment; FY25/FY26 earnings affected by one-offs; plastics/Sintex segment currently loss-making; large capex execution risk; dependence on customer advances for negative working capital.",
            ],
            ["Opportunities", "Threats"],
            [
                "FY27 US/KSA expansions; KSA DI plant; LNG and energy-security spending; India water and gas infrastructure; AMRUT/JJM and irrigation; Sintex premium/economy growth; high-value stainless products for critical applications.",
                "Steel/raw-material volatility; oil/gas capex slowdown; tariffs and geopolitics; DI overcapacity and government funding delays; FX swings; environmental/carbon compliance; project delays; valuation de-rating if growth disappoints.",
            ],
        ],
        [9.2 * cm, 9.2 * cm],
    ))

    story.append(PageBreak())
    story.append(p("Future Plans And Growth Drivers", styles["H1"]))
    story.append(
        bullets(
            [
                "<b>FY27 guidance:</b> revenue of Rs. 20,000 cr and EBITDA of Rs. 2,850 cr, implying about 19% revenue growth and 20% EBITDA growth over FY26 actuals.",
                "<b>Order book:</b> global consolidated order book of about Rs. 25,350 cr, including India/US line pipes, DI pipes and stainless steel bars/pipes. The US spiral mill is booked through FY28.",
                "<b>Capacity expansion:</b> US and KSA capacity expansion projects are expected to be commissioned in FY27.",
                "<b>KSA DI pipes:</b> greenfield DI plant in Saudi Arabia is expected to be commissioned in FY27, targeting Vision 2030 water/sewage network demand and import substitution.",
                "<b>India enhancements completed:</b> the board noted completion/operationalisation of Anjar hybrid Spiral/LSAW capability and an additional Bhopal coating facility of 3 million sq. m. per annum.",
                "<b>Sintex:</b> premiumization through Eterno 50-year warranty tanks, economy segment expansion, contractor engagement and plastic pipe rollout across 10 states.",
                "<b>ESG:</b> long-term goals include carbon neutrality, water neutrality and zero waste to landfill by 2040.",
            ],
            styles["Body"],
        )
    )

    story.append(p("Investment Thesis", styles["H1"]))
    story.append(p("Why not sell?", styles["H2"]))
    story.append(
        bullets(
            [
                "FY26 operating momentum is healthy after adjusting for FY25 exceptional gains.",
                "Net cash and strong OCF materially reduce financial risk.",
                "Order book and FY27 guidance provide visible growth.",
                "US/KSA positioning puts Welspun in markets where energy and water infrastructure capex remain structurally important.",
                "ROCE above 20% and reduced finance cost show improved capital discipline.",
            ],
            styles["Body"],
        )
    )
    story.append(p("Why not a fresh aggressive buy at current price?", styles["H2"]))
    story.append(
        bullets(
            [
                "At 22.8x trailing P/E and about 12.3x FY27 guided EV/EBITDA, valuation already reflects a good part of the FY27 plan.",
                "Reported FY26 PAT was lower YoY because FY25 had exceptional gains, so headline EPS growth may remain optically uneven.",
                "Large capex in US/KSA/DI/Sintex must commission on time and ramp profitably to justify a higher multiple.",
                "DI pipes face overcapacity and JJM funding timing risk, as highlighted in management's business environment commentary.",
                "The stock has already delivered strong price CAGR, so future returns depend more on execution than re-rating.",
            ],
            styles["Body"],
        )
    )
    story.append(
        p(
            "<b>Base case:</b> FY27 EBITDA of Rs. 2,850 cr is achieved, net cash remains healthy and the market assigns 12x-13x EV/EBITDA. Fair value: Rs. 1,360-1,470.<br/>"
            "<b>Bull case:</b> FY27/FY28 order conversion beats guidance, KSA/US capacity ramps smoothly and Sintex losses narrow. Fair value can move toward Rs. 1,550-1,650.<br/>"
            "<b>Bear case:</b> capex delays, steel price volatility, DI overcapacity or weak O&G orders compress margin and multiple. Downside risk can move the stock toward Rs. 1,100-1,200.",
            styles["Body"],
        )
    )

    story.append(p("Key Monitorables", styles["H1"]))
    story.append(
        bullets(
            [
                "Quarterly order inflow and order-book mix across India, US, KSA and export markets.",
                "Progress and commissioning dates for US expansion, KSA expansion and KSA DI plant.",
                "DI pipe pricing and capacity-utilization trend, especially after AMRUT/JJM funding flows.",
                "Sintex/plastic segment revenue growth and path to EBITDA/PAT breakeven.",
                "Working-capital days and customer advances; negative NWC should be monitored for reversals.",
                "Steel-price pass-through, FX hedging effectiveness and any tariff/regulatory changes.",
                "Maintenance of net debt/EBITDA below management's guardrail and ROCE above 20%.",
            ],
            styles["Body"],
        )
    )

    story.append(p("Source Appendix", styles["H1"]))
    story.append(
        p(
            "Primary source hierarchy: company audited filings and investor presentations were used for FY26 financials, order book, management guidance and expansion plans. Screener was used only for the 11 June 2026 market-price/valuation snapshot and long-format tabular cross-checks.",
            styles["Body"],
        )
    )
    source_rows = [["Source", "URL"]]
    for name, url in SOURCE_URLS.items():
        source_rows.append([name, url])
    story.append(table(source_rows, [5.0 * cm, 13.2 * cm]))
    story.append(Spacer(1, 8))
    story.append(
        p(
            f"Generated locally on {datetime.now().strftime('%d %B %Y, %H:%M')} IST. All figures are rounded; Rs. cr means Indian rupees crore.",
            styles["Small"],
        )
    )

    doc.build(story, onFirstPage=draw_page, onLaterPages=draw_page)


if __name__ == "__main__":
    build_report()
    print(OUTPUT)
