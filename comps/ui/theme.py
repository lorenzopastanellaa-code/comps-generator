"""Design system for Global Trading Comps: tokens, CSS and small HTML helpers.

Look: dark, slightly blue near-black base; one three-stop gradient as the brand accent; translucent
"glass" chrome (sidebar, cards, controls, banners) with a 1px specular edge; solid, high-contrast
surfaces under every number. Inspired by the layered-glass look of recent OS releases; no third-party
assets are used.

Usage in app.py (once, right after st.set_page_config):

    from comps.ui import theme
    st.set_page_config(**theme.page_config(), layout="wide")
    theme.inject_theme()
    st.html(theme.hero("Global Trading Comps", accent="Comps", subtitle="..."))

Everything derives from the constants below. To change the accent swap `ACTIVE_PALETTE`
(a key of PALETTES). Streamlit's own solid colours live in .streamlit/config.toml and must match
the BG / SURFACE / TEXT tokens here (tests/test_theme.py checks that they do).

Selectors target Streamlit's `data-testid` hooks (checked against Streamlit 1.68). The fragile ones
(emotion class names, baseweb attributes) are marked FRAGILE; if a Streamlit upgrade breaks one, the
worst case is that one widget falls back to Streamlit's own dark styling.
"""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Iterable, Sequence

# ============================================================================================ tokens
ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"

# --- accent: three-stop gradient presets. Every stop must carry DARK text (INK) at AA contrast
#     (the primary button is gradient + dark text) and also read as text on BG (hero word).
PALETTES: dict[str, tuple[str, str, str]] = {
    "aurora": ("#4D7CFF", "#9B6BFA", "#22D3EE"),   # blue -> violet -> cyan (default)
    "ember": ("#7C83FF", "#E866B8", "#FBBF24"),    # indigo -> magenta -> amber
    "lagoon": ("#5AA9FF", "#2DD4BF", "#9BE564"),   # sky -> teal -> green
}
PALETTE_LABELS = {"aurora": "Aurora", "ember": "Ember", "lagoon": "Lagoon"}
ACTIVE_PALETTE = "aurora"

# --- neutrals (dark-first)
BG = "#070B14"            # page
BG_ALT = "#0B1120"        # deeper band under glass
SURFACE = "#101728"       # solid card / widget fill
SURFACE_2 = "#151D32"     # raised solid (table header, hover)
BORDER = "#25304A"        # solid hairline
TEXT = "#E8ECF5"          # primary text
TEXT_MUTED = "#9AA7C0"    # secondary text (AA on BG, SURFACE, SURFACE_2)
TEXT_FAINT = "#8591AB"    # tertiary text: captions, NM (AA on SURFACE_2 and below)
INK = "#050A18"           # dark text placed ON the gradient

# --- semantic (text colours; each has a solid tint for fills)
OK, OK_BG = "#4ADE80", "#0F2A1E"
CAUTION, CAUTION_BG = "#FBBF24", "#2E2410"
POOR, POOR_BG = "#FB7185", "#321621"
INFO, INFO_BG = "#7FD6F5", "#0F2433"

# --- data-table surfaces (solid, never translucent)
TABLE_BG = "#0D1322"
TABLE_HEAD_BG = "#16203A"
TABLE_STATS_BG = "#121A2E"
TABLE_TARGET_BG = "#1B2650"
TABLE_GRID = "#202B45"
TABLE_OUTLIER_BG = "#4A3A10"
TABLE_POS_BG = "#123A25"
TABLE_NEG_BG = "#4A1B2A"

# --- shape, spacing, type, motion
RADIUS_SM, RADIUS_MD, RADIUS_LG, RADIUS_XL = "10px", "14px", "20px", "28px"
SPACE = {"1": "4px", "2": "8px", "3": "12px", "4": "16px", "5": "24px", "6": "32px", "7": "48px"}
FONT_SANS = ("Inter, -apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Segoe UI', Roboto, "
             "'Helvetica Neue', Arial, sans-serif")
FONT_MONO = ("'JetBrains Mono', ui-monospace, 'SF Mono', SFMono-Regular, Menlo, Consolas, "
             "'Liberation Mono', monospace")
FONT_IMPORT = ("https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800"
               "&family=JetBrains+Mono:wght@400;500;600&display=swap")
EASE = "cubic-bezier(0.22, 1, 0.36, 1)"      # decelerating, "spring-like" without overshoot
DUR_FAST, DUR, DUR_SLOW = "150ms", "200ms", "260ms"
GLASS_BLUR = "22px"

# ============================================================================================ colour maths


def palette(name: str | None = None) -> tuple[str, str, str]:
    return PALETTES[name or ACTIVE_PALETTE]


def gradient(angle: int = 90, name: str | None = None) -> str:
    a, b, c = palette(name)
    return f"linear-gradient({angle}deg, {a} 0%, {b} 52%, {c} 100%)"


def _lin(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(fg: str, bg: str) -> float:
    """WCAG 2.x contrast ratio between two #rrggbb colours."""
    lf, lb = luminance(fg), luminance(bg)
    hi, lo = max(lf, lb), min(lf, lb)
    return (hi + 0.05) / (lo + 0.05)


def _rgba(hex_colour: str, alpha: float) -> str:
    h = hex_colour.lstrip("#")
    return f"rgba({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}, {alpha})"


# ============================================================================================ CSS


def _variables() -> str:
    a, b, c = palette()
    v = {
        "g1": a, "g2": b, "g3": c, "grad": gradient(90), "grad-diag": gradient(135),
        "bg": BG, "bg-alt": BG_ALT, "surface": SURFACE, "surface-2": SURFACE_2, "border": BORDER,
        "text": TEXT, "muted": TEXT_MUTED, "faint": TEXT_FAINT, "ink": INK,
        "ok": OK, "ok-bg": OK_BG, "caution": CAUTION, "caution-bg": CAUTION_BG, "poor": POOR,
        "poor-bg": POOR_BG, "info": INFO, "info-bg": INFO_BG,
        "t-bg": TABLE_BG, "t-head": TABLE_HEAD_BG, "t-stats": TABLE_STATS_BG, "t-target": TABLE_TARGET_BG,
        "t-grid": TABLE_GRID, "t-outlier": TABLE_OUTLIER_BG, "t-pos-bg": TABLE_POS_BG, "t-neg-bg": TABLE_NEG_BG,
        "r-sm": RADIUS_SM, "r-md": RADIUS_MD, "r-lg": RADIUS_LG, "r-xl": RADIUS_XL,
        "font": FONT_SANS, "mono": FONT_MONO, "ease": EASE, "d-fast": DUR_FAST, "d": DUR, "d-slow": DUR_SLOW,
        "glass": "rgba(22, 31, 54, 0.58)", "glass-strong": "rgba(24, 33, 58, 0.78)",
        "glass-hover": "rgba(34, 46, 78, 0.66)",
        "edge": "rgba(255, 255, 255, 0.09)", "edge-hi": "rgba(255, 255, 255, 0.20)",
        "blur": GLASS_BLUR,
        "focus": _rgba(b, 0.55),
    }
    return ":root{" + ";".join(f"--cmp-{k}:{val}" for k, val in v.items()) + "}"


# Static CSS: every colour / size comes from the variables above.
_CSS = r"""
/* ---------- base ---------- */
html,body{background:var(--cmp-bg);color-scheme:dark}
.stApp,[data-testid="stAppViewContainer"]{
  background:
    radial-gradient(900px 520px at 12% -8%, color-mix(in srgb, var(--cmp-g1) 20%, transparent), transparent 70%),
    radial-gradient(760px 480px at 96% 4%, color-mix(in srgb, var(--cmp-g2) 15%, transparent), transparent 70%),
    radial-gradient(900px 600px at 70% 108%, color-mix(in srgb, var(--cmp-g3) 10%, transparent), transparent 70%),
    var(--cmp-bg);
  background-attachment:fixed;
  color:var(--cmp-text);
}
.stApp{font-family:var(--cmp-font);-webkit-font-smoothing:antialiased}
[data-testid="stMainBlockContainer"]{max-width:1280px;padding-top:4.6rem;padding-bottom:5rem}
@media (max-width:640px){[data-testid="stMainBlockContainer"]{padding:4.4rem 1rem 4rem}}
h1,h2,h3,h4{font-family:var(--cmp-font);letter-spacing:-0.02em;color:var(--cmp-text)}
h2,h3{font-weight:650}
[data-testid="stMarkdownContainer"] p,[data-testid="stMarkdownContainer"] li{line-height:1.6}
[data-testid="stCaptionContainer"],[data-testid="stCaptionContainer"] *{color:var(--cmp-muted)}
a{color:var(--cmp-info);text-decoration-color:color-mix(in srgb,var(--cmp-info) 40%,transparent);
  text-underline-offset:3px;transition:color var(--cmp-d) var(--cmp-ease)}
a:hover{color:#fff}
hr{border:0;height:1px;background:linear-gradient(90deg,transparent,var(--cmp-border),transparent);margin:2rem 0}
::selection{background:color-mix(in srgb,var(--cmp-g2) 45%,transparent)}
/* focus ring: gradient-tinted, never removed */
:focus-visible{outline:2px solid var(--cmp-g1);outline-offset:2px}
/* thin scrollbars */
*{scrollbar-width:thin;scrollbar-color:var(--cmp-border) transparent}

/* ---------- top toolbar / header ---------- */
[data-testid="stHeader"]{background:color-mix(in srgb,var(--cmp-bg) 55%,transparent);
  backdrop-filter:blur(var(--cmp-blur)) saturate(160%);-webkit-backdrop-filter:blur(var(--cmp-blur)) saturate(160%);
  box-shadow:inset 0 -1px 0 var(--cmp-edge)}
[data-testid="stToolbar"],[data-testid="stToolbar"] *{color:var(--cmp-muted)}
[data-testid="stStatusWidget"]{color:var(--cmp-muted)}
[data-testid="stDecoration"]{background:var(--cmp-grad);height:2px}

/* ---------- sidebar (glass) ---------- */
[data-testid="stSidebar"]{background:linear-gradient(180deg,rgba(18,26,48,.72),rgba(10,15,30,.82));
  backdrop-filter:blur(calc(var(--cmp-blur) + 6px)) saturate(170%);-webkit-backdrop-filter:blur(calc(var(--cmp-blur) + 6px)) saturate(170%);
  border-right:1px solid var(--cmp-edge);box-shadow:inset -1px 0 0 rgba(255,255,255,.03)}
[data-testid="stSidebar"] > div:first-child{background:transparent}
[data-testid="stSidebarUserContent"]{padding:0.6rem 1.1rem 2rem}
[data-testid="stSidebarHeader"]{background:transparent}
[data-testid="stSidebar"] h1,[data-testid="stSidebar"] h2,[data-testid="stSidebar"] h3{
  font-size:.72rem;font-weight:650;letter-spacing:.12em;text-transform:uppercase;color:var(--cmp-muted);margin:1.1rem 0 .4rem}
/* collapse / expand buttons: FRAGILE test ids, names changed across 1.3x releases */
[data-testid="stSidebarCollapseButton"] button,[data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapsedControl"] button{
  border-radius:999px;background:var(--cmp-glass);color:var(--cmp-muted);
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge);
  transition:transform var(--cmp-d) var(--cmp-ease),background var(--cmp-d) var(--cmp-ease),color var(--cmp-d) var(--cmp-ease)}
[data-testid="stSidebarCollapseButton"] button:hover,[data-testid="stExpandSidebarButton"]:hover{
  background:var(--cmp-glass-hover);color:var(--cmp-text);transform:scale(1.06)}
@media (max-width:640px){[data-testid="stSidebar"]{background:rgba(10,15,30,.94)}}

/* ---------- forms and cards (glass) ---------- */
[data-testid="stForm"]{background:var(--cmp-glass);border:0;border-radius:var(--cmp-r-lg);padding:1.1rem 1.1rem .9rem;
  backdrop-filter:blur(var(--cmp-blur)) saturate(150%);-webkit-backdrop-filter:blur(var(--cmp-blur)) saturate(150%);
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge),0 18px 40px -24px rgba(0,0,0,.7)}
[data-testid="stExpander"]{border:0;background:var(--cmp-glass);border-radius:var(--cmp-r-lg);overflow:hidden;
  backdrop-filter:blur(var(--cmp-blur)) saturate(150%);-webkit-backdrop-filter:blur(var(--cmp-blur)) saturate(150%);
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge);
  transition:background var(--cmp-d) var(--cmp-ease)}
[data-testid="stExpander"] details{border:0;background:transparent}
[data-testid="stExpander"] summary{padding:.7rem 1rem;font-weight:550;color:var(--cmp-text);
  transition:background var(--cmp-d) var(--cmp-ease)}
[data-testid="stExpander"] summary:hover{background:rgba(255,255,255,.035);color:var(--cmp-text)}
[data-testid="stExpander"] summary svg{transition:transform var(--cmp-d-slow) var(--cmp-ease)}
[data-testid="stExpander"] details[open] > summary{box-shadow:inset 0 -1px 0 var(--cmp-edge)}
[data-testid="stExpander"] details[open] > div{animation:cmp-rise var(--cmp-d-slow) var(--cmp-ease) both}
[data-testid="stVerticalBlockBorderWrapper"]:has(> [data-testid="stVerticalBlock"]):not(:has([data-testid="stForm"])){
  border-radius:var(--cmp-r-lg)}

/* ---------- buttons ---------- */
.stButton > button,.stDownloadButton > button,[data-testid="stFormSubmitButton"] > button,
[data-testid="stBaseButton-secondary"],[data-testid="stBaseButton-primary"],
[data-testid="stBaseButton-secondaryFormSubmit"],[data-testid="stBaseButton-primaryFormSubmit"]{
  border-radius:999px;font-weight:600;letter-spacing:-0.005em;min-height:2.6rem;padding:.45rem 1.25rem;
  color:var(--cmp-text);background:var(--cmp-glass);border:0;
  backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge);
  transition:transform var(--cmp-d) var(--cmp-ease),background var(--cmp-d) var(--cmp-ease),
             box-shadow var(--cmp-d) var(--cmp-ease),color var(--cmp-d) var(--cmp-ease),filter var(--cmp-d) var(--cmp-ease)}
.stButton > button:hover,.stDownloadButton > button:hover,[data-testid="stFormSubmitButton"] > button:hover{
  background:var(--cmp-glass-hover);color:#fff;transform:translateY(-1px);
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px rgba(255,255,255,.16),0 10px 24px -14px rgba(0,0,0,.8)}
.stButton > button:active,.stDownloadButton > button:active,[data-testid="stFormSubmitButton"] > button:active{
  transform:scale(.97);transition-duration:var(--cmp-d-fast)}
.stButton > button:disabled,.stDownloadButton > button:disabled{opacity:.45;transform:none;cursor:not-allowed}
/* primary: the gradient, with dark ink (AA on every stop) */
.stApp button[data-testid="stBaseButton-primary"],.stApp button[data-testid="stBaseButton-primaryFormSubmit"]{
  background:var(--cmp-grad);color:var(--cmp-ink);border:0;font-weight:700;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.55),inset 0 -1px 0 rgba(0,0,0,.12),0 10px 28px -12px var(--cmp-g2)}
.stApp button[data-testid="stBaseButton-primary"]:hover,.stApp button[data-testid="stBaseButton-primaryFormSubmit"]:hover{
  background:var(--cmp-grad);color:var(--cmp-ink);filter:brightness(1.08) saturate(1.05);transform:translateY(-1px);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.65),inset 0 -1px 0 rgba(0,0,0,.12),0 14px 32px -12px var(--cmp-g2)}
.stApp button[data-testid="stBaseButton-primary"] p,.stApp button[data-testid="stBaseButton-primaryFormSubmit"] p{color:var(--cmp-ink)}
.stApp button[data-testid="stBaseButton-primary"]:disabled{filter:grayscale(.6) brightness(.7)}
[data-testid="stBaseButton-secondary"] p,[data-testid="stBaseButton-secondaryFormSubmit"] p{color:inherit}

/* ---------- inputs ---------- */
[data-testid="stWidgetLabel"] p,[data-testid="stWidgetLabel"] label,label{color:var(--cmp-muted);font-size:.82rem;font-weight:550}
[data-testid="stTextInput"] [data-baseweb="input"],[data-testid="stNumberInput"] [data-baseweb="input"],
[data-testid="stSelectbox"] [data-baseweb="select"] > div,[data-testid="stTextArea"] [data-baseweb="textarea"]{
  background:rgba(8,12,24,.62);border:0;border-radius:var(--cmp-r-md);
  box-shadow:inset 0 0 0 1px var(--cmp-edge),inset 0 1px 2px rgba(0,0,0,.35);
  transition:box-shadow var(--cmp-d) var(--cmp-ease),background var(--cmp-d) var(--cmp-ease)}
[data-testid="stTextInput"] [data-baseweb="input"]:hover,[data-testid="stNumberInput"] [data-baseweb="input"]:hover,
[data-testid="stSelectbox"] [data-baseweb="select"] > div:hover{box-shadow:inset 0 0 0 1px rgba(255,255,255,.18),inset 0 1px 2px rgba(0,0,0,.35)}
[data-testid="stTextInput"] [data-baseweb="input"]:focus-within,[data-testid="stNumberInput"] [data-baseweb="input"]:focus-within,
[data-testid="stSelectbox"] [data-baseweb="select"]:focus-within > div{
  box-shadow:inset 0 0 0 1.5px var(--cmp-g1),0 0 0 4px var(--cmp-focus);background:rgba(8,12,24,.8)}
[data-testid="stTextInput"] input,[data-testid="stNumberInput"] input{color:var(--cmp-text);font-weight:500}
[data-testid="stNumberInput"] input{font-family:var(--cmp-mono);font-variant-numeric:tabular-nums;font-size:.9rem}
[data-testid="stNumberInput"] button{background:transparent;color:var(--cmp-muted);transition:color var(--cmp-d) var(--cmp-ease),background var(--cmp-d) var(--cmp-ease)}
[data-testid="stNumberInput"] button:hover{background:rgba(255,255,255,.06);color:var(--cmp-text)}
[data-testid="stSelectbox"] [data-baseweb="select"] > div > div{border-color:transparent !important}
input::placeholder{color:var(--cmp-faint);opacity:1}
[data-testid="stCheckbox"] label span[data-baseweb="checkbox"] > div:first-child{border-radius:6px}
/* dropdown menus and popovers: FRAGILE (baseweb portals render outside the app tree) */
[data-baseweb="popover"] > div,[data-baseweb="menu"],[data-baseweb="select"] ul{
  background:var(--cmp-glass-strong) !important;border-radius:var(--cmp-r-md) !important;
  backdrop-filter:blur(var(--cmp-blur)) saturate(160%);-webkit-backdrop-filter:blur(var(--cmp-blur)) saturate(160%);
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge),0 24px 48px -16px rgba(0,0,0,.8) !important}
[data-baseweb="menu"] li{transition:background var(--cmp-d-fast) var(--cmp-ease)}
[data-baseweb="menu"] li:hover,[data-baseweb="menu"] li[aria-selected="true"]{background:rgba(255,255,255,.08) !important}
/* tooltips */
[data-testid="stTooltipContent"],[data-baseweb="tooltip"] > div,[role="tooltip"] > div{
  background:var(--cmp-glass-strong) !important;color:var(--cmp-text) !important;border-radius:var(--cmp-r-md) !important;
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge),0 12px 32px -12px rgba(0,0,0,.8);
  backdrop-filter:blur(var(--cmp-blur));-webkit-backdrop-filter:blur(var(--cmp-blur));font-size:.8rem;line-height:1.45}

/* ---------- slider (react-aria in Streamlit 1.68: FRAGILE structure, only the thumb value / tick bar have test ids) ---------- */
[data-testid="stSlider"] [role="group"] > div[data-orientation="horizontal"] > div:first-child{height:6px !important;border-radius:99px !important;
  background:linear-gradient(90deg,var(--cmp-g1),var(--cmp-g2),var(--cmp-g3)) !important}
[data-testid="stSlider"] input[type="range"]{accent-color:var(--cmp-g1)}
[data-testid="stSliderThumbValue"]{font-family:var(--cmp-mono);font-size:.78rem;font-weight:600;color:var(--cmp-text) !important}
[data-testid="stSliderThumbValue"] p{color:var(--cmp-text) !important}
[data-testid="stSliderTickBar"] p{font-family:var(--cmp-mono);font-size:.7rem;color:var(--cmp-faint)}

/* ---------- segmented control (radiogroup of buttons; FRAGILE data-variant / aria-checked hooks) ---------- */
[data-testid="stButtonGroup"] [role="radiogroup"]{background:rgba(8,12,24,.55);border-radius:999px;padding:3px;gap:2px;flex-wrap:wrap;
  box-shadow:inset 0 0 0 1px var(--cmp-edge),inset 0 1px 2px rgba(0,0,0,.35)}
[data-testid="stButtonGroup"] button[data-variant="segmented_control"]{border:0 !important;border-radius:999px !important;background:transparent;
  color:var(--cmp-muted);font-weight:550;box-shadow:none;padding:.4rem 1rem;
  transition:background var(--cmp-d) var(--cmp-ease),color var(--cmp-d) var(--cmp-ease),transform var(--cmp-d) var(--cmp-ease)}
[data-testid="stButtonGroup"] button[data-variant="segmented_control"] p{color:inherit}
[data-testid="stButtonGroup"] button[data-variant="segmented_control"]:hover{color:var(--cmp-text);background:rgba(255,255,255,.07);transform:none}
[data-testid="stButtonGroup"] button[data-variant="segmented_control"]:active{transform:scale(.97)}
[data-testid="stButtonGroup"] button[data-variant="segmented_control"][aria-checked="true"]{
  color:var(--cmp-ink);background:var(--cmp-grad);font-weight:700;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.5),0 6px 18px -8px var(--cmp-g2)}
[data-testid="stButtonGroup"] button[data-variant="segmented_control"][aria-checked="true"] p{color:var(--cmp-ink)}

/* ---------- tabs (react-aria: role=tablist / stTab; the underline is drawn here, FRAGILE) ---------- */
[data-testid="stTabs"] [role="tablist"]{gap:.25rem;background:transparent;box-shadow:inset 0 -1px 0 var(--cmp-border);border-bottom:0}
[data-testid="stTab"]{position:relative;color:var(--cmp-muted);font-weight:550;padding:.6rem 1rem;border-radius:var(--cmp-r-sm) var(--cmp-r-sm) 0 0;
  background:transparent;border:0;box-shadow:none;transition:color var(--cmp-d) var(--cmp-ease),background var(--cmp-d) var(--cmp-ease)}
[data-testid="stTab"]:hover{color:var(--cmp-text);background:rgba(255,255,255,.04)}
[data-testid="stTab"] p{color:inherit}
[data-testid="stTab"][aria-selected="true"]{color:var(--cmp-text);font-weight:650}
[data-testid="stTab"] > div[data-rac]{background:var(--cmp-grad) !important;height:3px !important;border-radius:3px 3px 0 0;border:0 !important}
[data-testid="stTabPanel"]{padding-top:1.1rem;animation:cmp-rise var(--cmp-d-slow) var(--cmp-ease) both}

/* ---------- native dataframe / editor (canvas grid: colours come from config.toml) ---------- */
[data-testid="stDataFrame"],[data-testid="stDataFrameResizable"]{border-radius:var(--cmp-r-md);overflow:hidden;
  box-shadow:inset 0 0 0 1px var(--cmp-border);background:var(--cmp-t-bg)}
[data-testid="stElementToolbar"]{background:var(--cmp-glass-strong);border-radius:999px;
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge);backdrop-filter:blur(14px)}
[data-testid="stElementToolbar"] button{color:var(--cmp-muted);border-radius:999px;transition:background var(--cmp-d) var(--cmp-ease),color var(--cmp-d) var(--cmp-ease)}
[data-testid="stElementToolbar"] button:hover{color:var(--cmp-text);background:rgba(255,255,255,.08)}

/* ---------- alerts (st.info / warning / error / success) ---------- */
[data-testid="stAlert"]{border:0;border-radius:var(--cmp-r-md);background:var(--cmp-glass);
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge);
  backdrop-filter:blur(var(--cmp-blur));-webkit-backdrop-filter:blur(var(--cmp-blur));animation:cmp-rise var(--cmp-d-slow) var(--cmp-ease) both}
[data-testid="stAlert"] *{color:var(--cmp-text)}
[data-testid="stAlertContainer"]{border-radius:var(--cmp-r-md)}
/* level tint: FRAGILE (Streamlit marks the level only through the content test id) */
[data-testid="stAlertContainer"]{background:transparent !important;border-radius:var(--cmp-r-md)}
[data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]){background:var(--cmp-info-bg);box-shadow:inset 3px 0 0 var(--cmp-info),inset 0 0 0 1px var(--cmp-edge)}
[data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]){background:var(--cmp-caution-bg);box-shadow:inset 3px 0 0 var(--cmp-caution),inset 0 0 0 1px var(--cmp-edge)}
[data-testid="stAlert"]:has([data-testid="stAlertContentError"]){background:var(--cmp-poor-bg);box-shadow:inset 3px 0 0 var(--cmp-poor),inset 0 0 0 1px var(--cmp-edge)}
[data-testid="stAlert"]:has([data-testid="stAlertContentSuccess"]){background:var(--cmp-ok-bg);box-shadow:inset 3px 0 0 var(--cmp-ok),inset 0 0 0 1px var(--cmp-edge)}
[data-testid="stSpinner"],[data-testid="stSpinner"] *{color:var(--cmp-muted)}
[data-testid="stSpinner"] svg{color:var(--cmp-g1)}
[data-testid="stCode"],pre,code{font-family:var(--cmp-mono)}
code{background:rgba(255,255,255,.07);color:var(--cmp-info);border-radius:6px;padding:.1em .35em;font-size:.88em}

/* ---------- entrance motion: elements fade and rise once when first rendered ---------- */
@keyframes cmp-rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stElementContainer"]{
  animation:cmp-rise var(--cmp-d-slow) var(--cmp-ease) both}

/* ============================ components (HTML helpers) ============================ */
.cmp-hero{display:flex;align-items:center;gap:1.1rem;margin:0 0 .4rem}
.cmp-hero-mark{flex:none;width:64px;height:64px;border-radius:18px;display:grid;place-items:center;
  background:linear-gradient(180deg,rgba(24,34,64,.9),rgba(9,14,28,.95));
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge),0 14px 34px -14px var(--cmp-g2)}
.cmp-hero-mark img{width:34px;height:40px;display:block}
.cmp-eyebrow{font-size:.72rem;font-weight:650;letter-spacing:.14em;text-transform:uppercase;color:var(--cmp-muted);margin:0 0 .25rem}
.cmp-title{font-size:clamp(1.9rem,3.6vw,2.8rem);line-height:1.05;font-weight:750;letter-spacing:-0.035em;margin:0;color:var(--cmp-text)}
.cmp-grad-text{background:var(--cmp-grad);-webkit-background-clip:text;background-clip:text;
  -webkit-text-fill-color:transparent;color:var(--cmp-g3)}
.cmp-sub{margin:.55rem 0 0;color:var(--cmp-muted);font-size:1rem;line-height:1.5;max-width:60ch}
@media (max-width:640px){.cmp-kpi-v{font-size:1.4rem}.cmp-hero{gap:.8rem}.cmp-hero-mark{width:52px;height:52px;border-radius:15px}.cmp-hero-mark img{width:28px;height:33px}}

ol.cmp-steps{list-style:none;display:flex;gap:.5rem;margin:0 0 .6rem !important;padding:0 !important;flex-wrap:wrap}
.cmp-step{display:flex;align-items:center;gap:.6rem;padding:.5rem .95rem .5rem .55rem;border-radius:999px;font-size:.88rem;font-weight:550;
  color:var(--cmp-muted);background:var(--cmp-glass);box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge);
  backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);transition:transform var(--cmp-d) var(--cmp-ease),background var(--cmp-d) var(--cmp-ease)}
.cmp-step:hover{transform:translateY(-1px);background:var(--cmp-glass-hover)}
.cmp-step-n{display:grid;place-items:center;width:1.6rem;height:1.6rem;border-radius:50%;font-size:.78rem;font-weight:700;
  font-family:var(--cmp-mono);background:rgba(255,255,255,.08);color:var(--cmp-text)}
.cmp-step.is-done{color:var(--cmp-text)}
.cmp-step.is-done .cmp-step-n{background:color-mix(in srgb,var(--cmp-ok) 22%,transparent);color:var(--cmp-ok)}
.cmp-step.is-active{color:var(--cmp-text);font-weight:650;box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1.5px var(--cmp-g1),0 8px 24px -14px var(--cmp-g2)}
.cmp-step.is-active .cmp-step-n{background:var(--cmp-grad);color:var(--cmp-ink)}
.cmp-step-sep{align-self:center;width:18px;height:1px;background:var(--cmp-border)}
@media (max-width:640px){.cmp-step{flex:1 1 100%}.cmp-step-sep{display:none}}

.cmp-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:.8rem;margin:0}
.cmp-kpi{position:relative;padding:1rem 1.15rem 1.05rem;border-radius:var(--cmp-r-lg);background:var(--cmp-glass);overflow:hidden;
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge),0 18px 40px -26px rgba(0,0,0,.8);
  backdrop-filter:blur(var(--cmp-blur));-webkit-backdrop-filter:blur(var(--cmp-blur));
  transition:transform var(--cmp-d) var(--cmp-ease),background var(--cmp-d) var(--cmp-ease)}
.cmp-kpi:hover{transform:translateY(-2px);background:var(--cmp-glass-hover)}
.cmp-kpi::after{content:"";position:absolute;left:1.15rem;right:1.15rem;top:0;height:2px;border-radius:0 0 2px 2px;background:var(--cmp-grad);opacity:.85}
.cmp-kpi-l{font-size:.72rem;font-weight:650;letter-spacing:.1em;text-transform:uppercase;color:var(--cmp-muted)}
.cmp-kpi-v{margin-top:.35rem;font-family:var(--cmp-mono);font-variant-numeric:tabular-nums;font-size:1.85rem;font-weight:600;
  letter-spacing:-0.03em;color:var(--cmp-text);line-height:1.1}
.cmp-kpi-s{margin-top:.35rem;font-size:.8rem;color:var(--cmp-muted)}

.cmp-banner{display:flex;gap:.85rem;align-items:flex-start;padding:.9rem 1.1rem;border-radius:var(--cmp-r-md);margin:0;
  background:var(--cmp-glass);backdrop-filter:blur(var(--cmp-blur));-webkit-backdrop-filter:blur(var(--cmp-blur));
  box-shadow:inset 0 1px 0 var(--cmp-edge-hi),inset 0 0 0 1px var(--cmp-edge)}
.cmp-banner-ic{flex:none;width:1.7rem;height:1.7rem;border-radius:50%;display:grid;place-items:center;font-weight:800;font-size:.9rem;line-height:1}
.cmp-banner-t{font-weight:650;color:var(--cmp-text);font-size:.95rem}
.cmp-banner-b{color:var(--cmp-muted);font-size:.87rem;line-height:1.5;margin-top:.15rem;white-space:pre-line}
.cmp-banner.is-ok{background:linear-gradient(0deg,var(--cmp-ok-bg),var(--cmp-ok-bg)),var(--cmp-glass);box-shadow:inset 3px 0 0 var(--cmp-ok),inset 0 0 0 1px var(--cmp-edge)}
.cmp-banner.is-ok .cmp-banner-ic{background:color-mix(in srgb,var(--cmp-ok) 20%,transparent);color:var(--cmp-ok)}
.cmp-banner.is-caution{background:linear-gradient(0deg,var(--cmp-caution-bg),var(--cmp-caution-bg)),var(--cmp-glass);box-shadow:inset 3px 0 0 var(--cmp-caution),inset 0 0 0 1px var(--cmp-edge)}
.cmp-banner.is-caution .cmp-banner-ic{background:color-mix(in srgb,var(--cmp-caution) 20%,transparent);color:var(--cmp-caution)}
.cmp-banner.is-poor{background:linear-gradient(0deg,var(--cmp-poor-bg),var(--cmp-poor-bg)),var(--cmp-glass);box-shadow:inset 3px 0 0 var(--cmp-poor),inset 0 0 0 1px var(--cmp-edge)}
.cmp-banner.is-poor .cmp-banner-ic{background:color-mix(in srgb,var(--cmp-poor) 20%,transparent);color:var(--cmp-poor)}

.cmp-pills{display:flex;flex-wrap:wrap;gap:.4rem;margin:0}
.cmp-pill{display:inline-flex;align-items:center;gap:.35rem;padding:.2rem .65rem;border-radius:999px;font-size:.76rem;font-weight:600;
  color:var(--cmp-muted);background:rgba(255,255,255,.06);box-shadow:inset 0 0 0 1px var(--cmp-edge);white-space:nowrap}
.cmp-pill.is-accent{color:var(--cmp-text);background:linear-gradient(0deg,rgba(8,12,24,.55),rgba(8,12,24,.55)) padding-box,var(--cmp-grad) border-box;border:1px solid transparent;box-shadow:none}
.cmp-pill.is-ok{color:var(--cmp-ok);background:var(--cmp-ok-bg)}
.cmp-pill.is-caution{color:var(--cmp-caution);background:var(--cmp-caution-bg)}
.cmp-pill.is-poor{color:var(--cmp-poor);background:var(--cmp-poor-bg)}

/* ---------- multiples table (class "bank", emitted by pandas Styler) on SOLID surfaces ---------- */
.cmp-table-wrap,.wrap{overflow-x:auto;border-radius:var(--cmp-r-md);background:var(--cmp-t-bg);
  box-shadow:inset 0 0 0 1px var(--cmp-border);margin:.2rem 0 .8rem}
table.bank{border-collapse:separate;border-spacing:0;width:100%;font-family:var(--cmp-mono);font-size:.78rem;
  font-variant-numeric:tabular-nums;color:var(--cmp-text);background:var(--cmp-t-bg)}
table.bank th,table.bank td{padding:.5rem .8rem;border-bottom:1px solid var(--cmp-t-grid);white-space:nowrap;
  text-align:right;background:var(--cmp-t-bg);color:var(--cmp-text)}
table.bank thead th{position:sticky;top:0;background:var(--cmp-t-head);color:var(--cmp-text);font-family:var(--cmp-font);
  font-weight:650;font-size:.72rem;letter-spacing:.04em;text-transform:uppercase;vertical-align:bottom;border-bottom:1px solid var(--cmp-border)}
table.bank thead th.txt,table.bank td.txt,table.bank tbody th{text-align:left}
table.bank td.txt,table.bank tbody th{font-family:var(--cmp-font);font-size:.82rem}
table.bank tbody th{font-weight:500;color:var(--cmp-muted)}
table.bank tbody tr{transition:background var(--cmp-d-fast) var(--cmp-ease)}
table.bank tbody tr:hover td,table.bank tbody tr:hover th{background:var(--cmp-surface-2)}
table.bank tbody tr:last-child td,table.bank tbody tr:last-child th{border-bottom:0}
/* the app's Styler sets row fills (stats / target) and cell fills inline-by-id: remap them with restyle() */
table.bank .cmp-nm,table.bank td.nm{color:var(--cmp-faint);font-style:italic}
table.bank td.pos{color:var(--cmp-ok)} table.bank td.neg{color:var(--cmp-poor)}
table.bank tr.cmp-stats td,table.bank tr.cmp-stats th{background:var(--cmp-t-stats)}
table.bank tr.cmp-target td,table.bank tr.cmp-target th{background:var(--cmp-t-target);font-weight:650}
table.bank tr.cmp-target td:first-child,table.bank tr.cmp-target th:first-child{box-shadow:inset 3px 0 0 var(--cmp-g1)}
table.bank tbody th,table.bank thead th:first-child{position:sticky;left:0;z-index:1}
table.bank thead th:first-child{z-index:2}

.cmp-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}

/* ---------- motion safety ---------- */
@media (prefers-reduced-motion:reduce){
  *,*::before,*::after{animation-duration:.01ms !important;animation-iteration-count:1 !important;
    transition-duration:.01ms !important;scroll-behavior:auto !important}
  .cmp-kpi:hover,.cmp-step:hover,.stButton > button:hover{transform:none}
}
"""


def css() -> str:
    """The full stylesheet (font import, variables, rules)."""
    return f"@import url('{FONT_IMPORT}');\n{_variables()}\n{_CSS}"


def inject_theme() -> None:
    """Inject the stylesheet. Call once, near the top of the script (cheap: it is one `st.html`)."""
    import streamlit as st

    st.html(f"<style>{css()}</style>")


def page_config() -> dict:
    """Keyword arguments for st.set_page_config (title and favicon); add layout / sidebar state yourself."""
    return {"page_title": "Global Trading Comps", "page_icon": str(ASSETS / "favicon-32.png")}


# ============================================================================================ HTML helpers


def _e(text: object) -> str:
    return escape("" if text is None else str(text), quote=True)


def mark_svg() -> str:
    """Brand mark as SVG source in the active palette's colours (st.html strips inline <svg>, see mark_img)."""
    a, b, c = palette()
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="100 72 312 368">'
        '<defs><linearGradient id="g" gradientUnits="userSpaceOnUse" x1="112" y1="0" x2="400" y2="0">'
        f'<stop offset="0" stop-color="{a}"/><stop offset="0.5" stop-color="{b}"/><stop offset="1" stop-color="{c}"/>'
        '</linearGradient></defs>'
        '<rect x="112" y="124" width="232" height="64" rx="32" fill="url(#g)"/>'
        '<rect x="196" y="224" width="204" height="64" rx="32" fill="url(#g)"/>'
        '<rect x="144" y="324" width="160" height="64" rx="32" fill="url(#g)"/>'
        '<rect x="242" y="88" width="28" height="336" rx="14" fill="#F2F5FF"/></svg>'
    )


def mark_img() -> str:
    """The mark as a data-URI <img> (st.html's sanitiser removes inline <svg> but keeps images)."""
    import base64

    data = base64.b64encode(mark_svg().encode()).decode()
    return f'<img src="data:image/svg+xml;base64,{data}" alt="" width="34" height="40">'


def gradient_text(text: str) -> str:
    return f'<span class="cmp-grad-text">{_e(text)}</span>'


def hero(title: str, accent: str | None = None, subtitle: str = "", eyebrow: str = "") -> str:
    """Header block: brand mark tile, optional eyebrow, title (the `accent` word gets the gradient), subtitle."""
    t = _e(title)
    if accent and accent in title:
        t = t.replace(_e(accent), gradient_text(accent), 1)
    return (
        '<header class="cmp-hero"><div class="cmp-hero-mark">' + mark_img() + "</div><div>"
        + (f'<p class="cmp-eyebrow">{_e(eyebrow)}</p>' if eyebrow else "")
        + f'<h1 class="cmp-title">{t}</h1>'
        + (f'<p class="cmp-sub">{_e(subtitle)}</p>' if subtitle else "")
        + "</div></header>"
    )


def kpi_row(items: Iterable[Sequence[str]]) -> str:
    """Tiles from (label, value, sub_label) tuples; sub_label optional."""
    tiles = []
    for it in items:
        label, value, *rest = list(it) + [""]
        sub = rest[0] if rest else ""
        tiles.append(
            f'<div class="cmp-kpi"><div class="cmp-kpi-l">{_e(label)}</div><div class="cmp-kpi-v">{_e(value)}</div>'
            + (f'<div class="cmp-kpi-s">{_e(sub)}</div>' if sub else "") + "</div>")
    return '<div class="cmp-kpis">' + "".join(tiles) + "</div>"


_LEVELS = {"ok": ("&#10003;", "OK"), "caution": ("!", "Caution"), "poor": ("&#215;", "Poor")}


def banner(level: str, title: str, body: str = "") -> str:
    """Status banner. level: 'ok' | 'caution' | 'poor'. Meaning is carried by icon and text, not colour alone."""
    if level not in _LEVELS:
        raise ValueError(f"level must be one of {sorted(_LEVELS)}")
    glyph, word = _LEVELS[level]
    return (
        f'<div class="cmp-banner is-{level}" role="status"><div class="cmp-banner-ic" aria-hidden="true">{glyph}</div>'
        f'<div><div class="cmp-banner-t">{_e(title)}<span class="cmp-sr"> ({word})</span></div>'
        + (f'<div class="cmp-banner-b">{_e(body)}</div>' if body else "") + "</div></div>"
    )


DEFAULT_STEPS = ("Screen peers", "Build comps", "Value")


def steps(current: int = 1, labels: Sequence[str] = DEFAULT_STEPS) -> str:
    """Step indicator. `current` is 1-based; earlier steps show as done, later ones as pending."""
    out = []
    for i, label in enumerate(labels, 1):
        state = "is-done" if i < current else "is-active" if i == current else ""
        n = "&#10003;" if i < current else str(i)
        aria = ' aria-current="step"' if i == current else ""
        out.append(f'<li class="cmp-step {state}"{aria}><span class="cmp-step-n">{n}</span>{_e(label)}</li>')
        if i < len(labels):
            out.append('<li class="cmp-step-sep" aria-hidden="true"></li>')
    return '<ol class="cmp-steps">' + "".join(out) + "</ol>"


def pill(text: str, tone: str = "neutral") -> str:
    """Small tag. tone: neutral | accent | ok | caution | poor."""
    cls = "" if tone == "neutral" else f" is-{_e(tone)}"
    return f'<span class="cmp-pill{cls}">{_e(text)}</span>'


def pills(items: Iterable[str | tuple[str, str]]) -> str:
    """A row of pills; items are text or (text, tone)."""
    return '<div class="cmp-pills">' + "".join(pill(*it) if isinstance(it, tuple) else pill(it) for it in items) + "</div>"


TEXT_COLS = ("Company", "Country", "Orig. ccy", "Data date", "FYE")


def bank_table_html(df, css=None, stats_rows: Iterable[str] = (), target_suffix: str = "(target)",
                    text_cols: Iterable[str] = TEXT_COLS) -> str:
    """Styled multiples table: the dark replacement for app.bank_table (returns HTML for st.html).

    df: the display frame (index = row labels, shown as the first, sticky column). css: optional frame of
    meaning-only cell CSS in the LIGHT palette (view.multiples_css / implied_css); it is remapped here.
    stats_rows: index labels of the summary block; rows whose label ends with `target_suffix` are the target.
    """
    import pandas as pd

    stats, texts = set(stats_rows), set(text_cols)

    def fill(label) -> str:
        if label in stats:
            return f"background-color: {TABLE_STATS_BG}"
        if str(label).endswith(target_suffix):
            return f"background-color: {TABLE_TARGET_BG}; font-weight: 650"
        return ""

    sty = df.style.hide(axis="index", names=True).format(escape="html").format_index(escape="html")   # company names come from the web
    sty = sty.apply(lambda row: [fill(row.name)] * len(row), axis=1)
    sty = sty.apply_index(lambda idx: [fill(i) for i in idx], axis=0)   # row-label cells get the same fill
    if css is not None:
        sty = sty.apply(lambda _: restyle_frame(css), axis=None)
    sty = sty.set_table_attributes('class="bank"').set_td_classes(
        pd.DataFrame([["txt" if c in texts else "" for c in df.columns]] * len(df), index=df.index, columns=df.columns))
    sty = sty.set_table_styles({c: [{"selector": "th", "props": "text-align: left;"}] for c in texts if c in df.columns},
                               overwrite=False)
    return table_wrap(sty.to_html())


def table_wrap(table_html: str) -> str:
    """Scrollable solid container for an HTML table (use around Styler.to_html())."""
    return f'<div class="cmp-table-wrap">{table_html}</div>'


# ============================================================================================ table colours
# comps/style.py holds the LIGHT palette (shared with the Excel). To show the same meaning-only colours on
# the dark table, run every cell-CSS string through `restyle()` (or a whole DataFrame via `restyle_frame`).
_REMAP = {
    "#FFE08A": TABLE_OUTLIER_BG,                   # OUTLIER fill
    "#808080": TEXT_FAINT,                         # NM grey
    "#007A33": OK, "#C00000": POOR,                # positive / negative font
    "#E2EFDA": TABLE_POS_BG, "#FCE4D6": TABLE_NEG_BG,
    "#F2F2F2": TABLE_STATS_BG, "#DDEBF7": TABLE_TARGET_BG,
}


def restyle(css_text: str) -> str:
    """Translate a light-palette CSS declaration string into the dark table palette."""
    out = css_text
    for src, dst in _REMAP.items():
        out = out.replace(src, dst).replace(src.lower(), dst)
    if "background-color" in out and "color:" not in out.replace("background-color", ""):
        out += f"; color: {TEXT}"
    return out


def restyle_frame(css_frame):
    """Apply `restyle` to a DataFrame of CSS strings (e.g. the output of view.multiples_css)."""
    return css_frame.map(restyle)


def chart_colors() -> list[str]:
    """Series colours for native charts: the three gradient stops, then neutral tints."""
    return [*palette(), "#6B7A99", "#B8C2D9"]
