"""
Shared CSS for all Streamlit pages.
Inject via: st.markdown(get_css(), unsafe_allow_html=True)

NOTE: Base light theme, brand colors, and default text color are set in
.streamlit/config.toml — this CSS only handles sidebar dark panel +
custom component styling on top of the light theme.
"""

SIDEBAR_BG  = "#0D1B2A"
INPUT_DARK  = "#1a2e42"
TEXT_LIGHT  = "#D6E4EC"
ACCENT      = "#1A6B8A"
ACCENT2     = "#14556E"


def get_css(extra: str = "") -> str:
    return f"""
<style>
/* ── SIDEBAR DARK PANEL ───────────────────────────────────────────────────── */
[data-testid="stSidebar"]                   {{ background-color: {SIDEBAR_BG}; }}
[data-testid="stSidebar"] *                 {{ color: {TEXT_LIGHT} !important; }}
[data-testid="stSidebar"] .stMarkdown *     {{ color: {TEXT_LIGHT} !important; }}

/* Sidebar text inputs */
[data-testid="stSidebar"] input,
[data-testid="stSidebar"] textarea          {{
    background-color: {INPUT_DARK} !important;
    color: white !important;
    border: 1px solid #2d4a63 !important;
}}

/* Sidebar selectbox trigger box */
[data-testid="stSidebar"] [data-baseweb="select"] > div:first-child {{
    background-color: {INPUT_DARK} !important;
    border: 1px solid #2d4a63 !important;
}}
/* Sidebar selectbox text */
[data-testid="stSidebar"] [data-baseweb="select"] span,
[data-testid="stSidebar"] [data-baseweb="select"] div,
[data-testid="stSidebar"] [data-baseweb="select"] input  {{
    color: {TEXT_LIGHT} !important;
    background-color: transparent !important;
}}

/* ── DROPDOWN POPUP (BaseWeb portal — rendered at <body> level) ───────────── */
/* These are shared for both sidebar and main — always light bg + dark text   */
[data-baseweb="popover"]    {{ background-color: white !important; }}
[data-baseweb="menu"]       {{ background-color: white !important; }}
ul[role="listbox"]          {{ background-color: white !important; }}
[data-baseweb="option"],
[role="option"]             {{
    background-color: white !important;
    color: #1C1C1C !important;
}}
[data-baseweb="option"]:hover,
[role="option"]:hover       {{
    background-color: #EAF4F8 !important;
    color: #1C1C1C !important;
}}

/* ── MULTISELECT TAGS ─────────────────────────────────────────────────────── */
[data-baseweb="tag"]        {{ background-color: {ACCENT} !important; }}
[data-baseweb="tag"] span,
[data-baseweb="tag"] button {{ color: white !important; }}

/* ── TABS ─────────────────────────────────────────────────────────────────── */
[data-baseweb="tab-highlight"] {{ background-color: {ACCENT} !important; }}
[aria-selected="true"][data-baseweb="tab"] {{ color: {ACCENT} !important; }}

/* ── BUTTONS ──────────────────────────────────────────────────────────────── */
div[data-testid="stButton"] > button[kind="primary"] {{
    background-color: {ACCENT} !important;
    border: none !important;
    color: white !important;
    font-weight: 700 !important;
    border-radius: 8px !important;
}}
div[data-testid="stButton"] > button[kind="primary"]:hover {{
    background-color: {ACCENT2} !important;
}}
div[data-testid="stDownloadButton"] > button {{
    background-color: {SIDEBAR_BG} !important;
    color: white !important;
    border: none !important;
    font-weight: 700 !important;
    border-radius: 8px !important;
}}

/* ── FILE UPLOADER ────────────────────────────────────────────────────────── */
[data-testid="stFileUploaderDropzone"] {{
    border: 2px dashed {ACCENT} !important;
    border-radius: 10px !important;
    background: #EAF4F8 !important;
}}

/* ── CUSTOM CARDS & BADGES ────────────────────────────────────────────────── */
.result-card {{
    background: white;
    border-radius: 10px;
    padding: 1.5rem;
    box-shadow: 0 2px 8px rgba(0,0,0,0.07);
    margin-bottom: 1rem;
}}
.metric-card {{
    background: white;
    border-radius: 10px;
    padding: 1.2rem 1rem;
    box-shadow: 0 2px 8px rgba(0,0,0,0.07);
    text-align: center;
    margin-bottom: 0.5rem;
}}
.metric-label  {{ font-size: 0.78rem; color: #6B7C93 !important; font-weight: 600; margin-bottom: 4px; }}
.metric-value  {{ font-size: 1.45rem; font-weight: 800; color: #1C1C1C !important; }}
.metric-value.positive {{ color: #2ECC71 !important; }}
.metric-value.negative {{ color: #E74C3C !important; }}

.step-badge {{
    display: inline-block;
    background: {ACCENT};
    color: white !important;
    font-size: 0.75rem;
    font-weight: 700;
    padding: 2px 10px;
    border-radius: 20px;
    margin-bottom: 8px;
}}
.strategy-tag {{
    display: inline-block;
    padding: 3px 12px;
    border-radius: 20px;
    font-size: 0.78rem;
    font-weight: 700;
    color: white !important;
    margin-right: 6px;
}}
.section-header {{
    font-size: 1rem;
    font-weight: 700;
    color: {ACCENT} !important;
    margin-bottom: 0.3rem;
    margin-top: 0.6rem;
}}
.main-title   {{ font-size: 2.1rem; font-weight: 800; color: {ACCENT} !important; margin-bottom: 0; }}
.main-caption {{ font-size: 0.95rem; color: #94A3B8 !important; margin-top: 0; margin-bottom: 1.2rem; }}

textarea {{ font-size: 0.9rem !important; }}

{extra}
</style>
"""
