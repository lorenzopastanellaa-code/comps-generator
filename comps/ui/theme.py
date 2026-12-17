"""Design system for Global Trading Comps: CSS and small HTML helpers, built on comps/ui/tokens.py.

Look: a calm, ink dark interface for reading numbers. ONE accent colour (champagne) for the
primary action, the current step and the target company; green and red only for discount / premium and
up / down; amber only for a value that is shown but left out of the statistics; neutral greys for the
rest. Cards and tables have a 12px radius and a 1px border, never a glow. Type is Inter with tabular
figures, numbers are right-aligned, every gap is a multiple of 8px.

Motion (all 300ms or less, ease-out): the demo ranges move between peer sets, the step strip
fills as the user advances, buttons give press feedback, and
a skeleton with a one-line status stands in while data loads. ``prefers-reduced-motion`` switches all
of it off.

Usage in app.py (once, right after st.set_page_config):

    from comps.ui import theme
    st.set_page_config(**theme.page_config(), layout="wide")
    theme.inject_theme()

Streamlit's own solid colours live in .streamlit/config.toml and must match the tokens
(tests/test_theme.py checks that they do). Selectors target Streamlit's ``data-testid`` hooks (checked
against Streamlit 1.68); the fragile ones are marked FRAGILE: if a Streamlit upgrade breaks one, the
worst case is that one widget falls back to Streamlit's own dark styling.
"""

from __future__ import annotations

import base64
import math
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Iterable, Mapping, Sequence
from urllib.parse import quote

from comps.ui import tokens as T

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"

FONT_IMPORT = ("https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700"
               "&family=JetBrains+Mono:wght@400;500&display=swap")

# Solid tints for banners (a token colour mixed into the page background, so text contrast is known).
OK_BG, CAUTION_BG, POOR_BG = "#14211C", "#241E12", "#261716"


# ============================================================================================ colour maths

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


# ============================================================================================ icons
# st.html removes inline <svg>, so icons are CSS masks: the shape comes from a data URI and the colour
# from `currentColor`, which keeps them in step with the text they sit next to.

def _icon(path: str) -> str:
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" '
           f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{path}</svg>')
    return f'url("data:image/svg+xml,{quote(svg)}")'


ICONS = {
    "search": _icon('<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>'),
    "table": _icon('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M3 15h18M9 4v16"/>'),
    "range": _icon('<path d="M4 7h10M8 12h12M4 17h8"/><path d="M12 3v18" stroke-dasharray="2 3"/>'),
    "check": _icon('<path d="M5 12.5l4.5 4.5L19 7.5"/>'),
    "alert": _icon('<path d="M12 8v5M12 16.5v.5"/><path d="M10.3 3.9L2.6 17.2A2 2 0 0 0 4.3 20h15.4a2 2 0 0 0 1.7-2.8L13.7 3.9a2 2 0 0 0-3.4 0z"/>'),
    "cross": _icon('<path d="M6 6l12 12M18 6L6 18"/>'),
}


# ============================================================================================ CSS

def _variables() -> str:
    v = {
        "bg": T.BG, "surface": T.SURFACE, "surface-2": T.SURFACE_2, "surface-3": T.SURFACE_3,
        "border": T.BORDER, "border-strong": T.BORDER_STRONG,
        "text": T.TEXT, "muted": T.TEXT_MUTED, "faint": T.TEXT_FAINT, "ink": T.INK,
        "accent": T.ACCENT, "accent-hover": T.ACCENT_HOVER, "accent-pressed": T.ACCENT_PRESSED,
        "accent-text": T.ACCENT_TEXT, "accent-soft": T.ACCENT_SOFT, "accent-line": T.ACCENT_LINE,
        "pos": T.POSITIVE, "neg": T.NEGATIVE, "amber": T.AMBER,
        "pos-soft": T.POSITIVE_SOFT, "neg-soft": T.NEGATIVE_SOFT, "amber-soft": T.AMBER_SOFT,
        "ok-bg": OK_BG, "caution-bg": CAUTION_BG, "poor-bg": POOR_BG,
        "shadow": "rgba(0,0,0,.4)", "peer": T.PEER, "peer-soft": T.PEER_SOFT,
        "font": T.FONT, "mono": T.FONT_MONO,
        "r": f"{T.RADIUS}px", "r-sm": f"{T.RADIUS_SM}px",
        "d": f"{T.MOTION_MS}ms", "d-fast": "120ms", "d-slow": "300ms", "ease": T.EASE,
        **{f"ic-{name}": uri for name, uri in ICONS.items()},
    }
    return ":root{" + ";".join(f"--c-{k}:{val}" for k, val in v.items()) + "}"


_BTN = ('.stButton > button,.stDownloadButton > button,[data-testid="stFormSubmitButton"] > button,'
        '[data-testid="stPopover"] > div > button')
_PRIMARY = ('.stApp button[data-testid="stBaseButton-primary"],'
            '.stApp button[data-testid="stBaseButton-primaryFormSubmit"]')
# Streamlit 1.68 builds its inputs on react-aria (no baseweb any more): these are the bordered boxes.
_FIELD = ('[data-testid="stTextInputRootElement"],[data-testid="stNumberInputContainer"],'
          '[data-testid="stSelectbox"] .react-aria-ComboBox > [role="group"]')

_CSS = r"""
/* Hallmark · shape: app screen · genre: finance · theme: brand
 * nav: exchange shortcuts and company search · signature: linked Ferrari ranges
 * states: recorded, exchange close, stale, unavailable, model estimate · v2.0.0 */
/* Hallmark · pre-emit critique: dense price labels competed with the blend. The blend now owns the accent. */
.stApp :focus-visible{outline:3px solid var(--c-accent-text)!important;outline-offset:3px}
.st-key-ferrari{padding:24px 0;border-block:1px solid var(--c-border)}
.source-date{font-size:14px;color:var(--c-muted)}
.marque{font:normal clamp(38px,4vw,60px)/1.08 Georgia,serif;letter-spacing:-.04em}
.marque small{font:500 14px var(--c-font);letter-spacing:.04em;color:var(--c-muted)}
.quote{font-size:15px;color:var(--c-muted);font-variant-numeric:tabular-nums}
.quote strong{display:block;color:var(--c-accent-text);font-size:clamp(36px,4vw,54px);line-height:1.2;letter-spacing:-.04em}

.price-line{display:flex;align-items:center;gap:12px;margin:4px 0}
.quote .change{font-size:14px;color:var(--c-text);font-weight:500;white-space:nowrap}
.peer-story{max-width:44ch;font-size:15px;line-height:1.55;min-height:3.1em}
.st-key-ferrari .barlayer path{transform-box:fill-box;transform-origin:left center;
  transition:fill 140ms ease-out,fill-opacity 140ms ease-out;vector-effect:non-scaling-stroke}
.st-key-ferrari .barlayer path.inspected{fill:var(--c-accent)!important;fill-opacity:.88!important}
.st-key-ferrari .scatterlayer .point.inspected{stroke:var(--c-ink)!important}
.compare{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
  padding:8px 12px;border-block:1px solid var(--c-border);font-size:14px;font-variant-numeric:tabular-nums}
.compare select{background:var(--c-bg);border:none;color:var(--c-text);font:inherit;cursor:pointer;min-height:32px}
.compare .pair{display:none;gap:16px;color:var(--c-muted)}
.compare .pair.active,.compare:not(:has(.active)) .pair:first-of-type{display:flex}
.compare b{margin-left:4px;color:var(--c-text);font-weight:550}
.compare.auto span:first-child b,.compare.curated span:nth-child(2) b{color:var(--c-accent-text)}
@media(max-width:640px){.compare{font-size:15px}.compare select,.compare .pair{width:100%;justify-content:space-between}}
.st-key-ferrari [role=radiogroup]{position:relative;display:grid;grid-template-columns:1fr 1fr;
  padding:4px;gap:0;border-radius:12px;background:var(--c-surface);isolation:isolate;width:min(100%,328px)}
.st-key-ferrari [role=radiogroup]::before{content:"";position:absolute;inset:4px auto 4px 4px;
  width:calc(50% - 4px);border-radius:8px;box-shadow:inset 0 0 0 1px var(--c-accent);
  background:var(--c-accent-soft);transition:transform 240ms var(--c-ease);z-index:-1}
.st-key-ferrari [role=radiogroup]:has(button:last-child[aria-checked=true])::before{transform:translateX(100%)}
.st-key-ferrari [data-testid=stButtonGroup] [role=radiogroup] button[role=radio]{
  background:transparent;border-color:transparent!important;min-height:40px;margin:0;width:100%;font-weight:500}
.st-key-ferrari [role=radiogroup] button[aria-checked=true] p{color:var(--c-accent-text)}
@media(prefers-reduced-motion:no-preference){
  @keyframes repriced{from{transform:translateY(var(--shift));opacity:.54}to{transform:none;opacity:1}}
  .quote.auto{--shift:-6px}
  .quote.curated{--shift:6px}
  .price-line{animation:repriced 240ms var(--c-ease)}
}
@media(hover:hover){
  .st-key-ferrari [role=radio]:hover p{color:var(--c-text)}
  [data-testid="stDownloadButton"] button:hover [data-testid="stIconMaterial"]{transform:translateY(2px)}
  [data-testid="stDownloadButton"] [data-testid="stIconMaterial"]{transition:transform 160ms ease-out}
}
@media(max-width:640px){
 .st-key-ferrari{padding:12px 0}
 .st-key-ferrari [data-testid="stVerticalBlock"]{gap:8px}
 .st-key-ferrari button p,.st-key-ferrari [data-testid="stMarkdownContainer"] p{font-size:14px}
 .st-key-ferrari [data-testid="stHorizontalBlock"]{gap:10px}
 .st-key-searchbox [data-testid="stHorizontalBlock"]{flex-wrap:nowrap;gap:6px}
 .st-key-searchbox [data-testid="stColumn"]:first-child{width:calc(100% - 104px)!important;min-width:0!important;flex:1}
 .st-key-searchbox [data-testid="stColumn"]:last-child{width:98px!important;min-width:98px!important;flex:none}
 .st-key-searchbox button[data-testid="stBaseButton-primary"]{padding:4px;min-height:52px}
 .st-key-searchbox button p{font-size:14px}
 .quote,.peer-story{font-size:14px}
 .peer-story{min-height:4.65em}
 .quote .change{font-size:13px}
}
/* ---------- base ---------- */
html,body{background:var(--c-bg);color-scheme:dark}
.stApp,[data-testid="stAppViewContainer"]{background:var(--c-bg);color:var(--c-text)}
.stApp{font-family:var(--c-font);-webkit-font-smoothing:antialiased;font-feature-settings:"tnum" 1,"cv11" 1;
  font-variant-numeric:tabular-nums}
[data-testid="stMainBlockContainer"]{max-width:1200px;padding:72px 32px 96px}
@media (max-width:640px){[data-testid="stMainBlockContainer"]{padding:64px 16px 72px}}
[data-testid="stMain"]{scroll-behavior:smooth;scroll-padding-top:136px}
h1,h2,h3,h4{font-family:var(--c-font);letter-spacing:-0.015em;color:var(--c-text);font-weight:600}
[data-testid="stHeadingWithActionElements"] h3{font-size:1.25rem;padding:8px 0 0}
[data-testid="stMarkdownContainer"] p,[data-testid="stMarkdownContainer"] li{line-height:1.6}
[data-testid="stCaptionContainer"],[data-testid="stCaptionContainer"] p,.stApp [data-testid="stCaptionContainer"] *{color:var(--c-muted)!important}
a{color:var(--c-accent-text);text-underline-offset:3px;transition:color var(--c-d) var(--c-ease)}
a:hover{color:var(--c-text)}
hr{border:0;height:1px;background:var(--c-border);margin:32px 0}
::selection{background:var(--c-accent-soft)}
:focus-visible{outline:2px solid var(--c-accent-text);outline-offset:2px}
*{scrollbar-width:thin;scrollbar-color:var(--c-border-strong) transparent}

/* ---------- chrome ---------- */
[data-testid="stHeader"]{background:var(--c-bg);border-bottom:1px solid var(--c-border)}
[data-testid="stToolbar"],[data-testid="stToolbar"] *,[data-testid="stStatusWidget"]{color:var(--c-muted)}
[data-testid="stDecoration"]{display:none}
[data-testid="stSidebar"]{background:var(--c-surface);border-right:1px solid var(--c-border)}
[data-testid="stSidebar"] > div:first-child{background:transparent}
[data-testid="stSidebarUserContent"]{padding:8px 16px 32px}
[data-testid="stSidebar"] h1,[data-testid="stSidebar"] h2,[data-testid="stSidebar"] h3{
  font-size:.72rem;font-weight:600;color:var(--c-muted);margin:16px 0 8px}

/* ---------- buttons: solid, 8px radius, visible hover and press ---------- */
__BTN__{border-radius:var(--c-r-sm);font-weight:550;min-height:40px;padding:8px 16px;color:var(--c-text);
  background:var(--c-surface-2);border:1px solid var(--c-border-strong);box-shadow:none;
  transition:background var(--c-d) var(--c-ease),border-color var(--c-d) var(--c-ease),
             color var(--c-d) var(--c-ease),transform var(--c-d-fast) var(--c-ease)}
__BTN__:hover{background:var(--c-surface-3);border-color:var(--c-faint);color:var(--c-text)}
__BTN__:active{transform:scale(.98);background:var(--c-surface-3)}
__BTN__:disabled{opacity:.45;transform:none;cursor:not-allowed}
__BTN__ p{color:inherit}
__PRIMARY__{background:var(--c-accent);border-color:var(--c-accent);color:var(--c-ink);font-weight:600}
__PRIMARY__:hover{background:var(--c-accent-hover);border-color:var(--c-accent-hover);color:var(--c-ink)}
__PRIMARY__:active{background:var(--c-accent-pressed);border-color:var(--c-accent-pressed);transform:scale(.98)}
__PRIMARY__ p{color:var(--c-ink)}
.stApp button[data-testid="stBaseButton-tertiary"]{background:transparent;border:0;color:var(--c-accent-text);min-height:32px;padding:4px 0}
.stApp button[data-testid="stBaseButton-tertiary"]:hover{color:var(--c-text);background:transparent}
@media (max-width:640px){__BTN__{min-height:44px}
  [data-testid="stButtonGroup"] button{min-height:44px}}

/* ---------- inputs ---------- */
[data-testid="stWidgetLabel"] p,[data-testid="stWidgetLabel"] label{color:var(--c-muted);font-size:.82rem;font-weight:500}
__FIELD__{background:var(--c-surface);border:1px solid var(--c-border-strong);border-radius:var(--c-r-sm);box-shadow:none;
  transition:border-color var(--c-d) var(--c-ease),box-shadow var(--c-d) var(--c-ease)}
[data-testid="stTextInputRootElement"]:hover,[data-testid="stNumberInputContainer"]:hover,
[data-testid="stSelectbox"] .react-aria-ComboBox > [role="group"]:hover{border-color:var(--c-faint)}
[data-testid="stTextInputRootElement"]:focus-within,[data-testid="stNumberInputContainer"]:focus-within,
[data-testid="stSelectbox"] .react-aria-ComboBox > [role="group"]:focus-within{border-color:var(--c-accent-text);box-shadow:0 0 0 3px var(--c-accent-soft)}
[data-testid="stTextInput"] input,[data-testid="stNumberInput"] input{color:var(--c-text)}
[data-testid="stNumberInput"] input{font-variant-numeric:tabular-nums;text-align:right}
[data-testid="stSelectbox"] input[role="combobox"]{color:var(--c-text);background:transparent}
input::placeholder{color:var(--c-faint);opacity:1}
/* the company search: the largest control on the page */
.st-key-searchbox .react-aria-ComboBox > [role="group"]{min-height:56px;border-radius:var(--c-r);padding-left:8px}
.st-key-searchbox .react-aria-ComboBox input[role="combobox"]{font-size:1.05rem;min-height:54px}
.st-key-searchbox [data-testid="stBaseButton-primary"]{min-height:56px;border-radius:var(--c-r)}
@media (max-width:640px){.st-key-searchbox .react-aria-ComboBox > [role="group"]{min-height:52px}
  .st-key-searchbox .react-aria-ComboBox input[role="combobox"]{min-height:50px;font-size:1rem}
  .st-key-searchbox [data-testid="stBaseButton-primary"]{min-height:48px}}
/* suggestion list and tooltips: FRAGILE (they render in a portal outside the app tree) */
[data-testid="stSelectboxVirtualDropdown"]{
  background:var(--c-surface-2) !important;border:1px solid var(--c-border-strong) !important;border-radius:var(--c-r-sm) !important;
  box-shadow:0 8px 24px var(--c-shadow) !important}
[data-testid="stSelectboxVirtualDropdown"] [role="option"]{transition:background var(--c-d-fast) var(--c-ease);color:var(--c-text)}
[data-testid="stSelectboxVirtualDropdown"] [role="option"]:hover,
[data-testid="stSelectboxVirtualDropdown"] [role="option"][data-focused],
[data-testid="stSelectboxVirtualDropdown"] [role="option"][aria-selected="true"]{background:var(--c-surface-3) !important}
[data-testid="stTooltipContent"],[role="tooltip"] > div{
  background:var(--c-surface-2) !important;color:var(--c-text) !important;border-radius:var(--c-r-sm) !important;
  border:1px solid var(--c-border-strong);font-size:.8rem;line-height:1.45}
[data-testid="stSlider"] input[type="range"]{accent-color:var(--c-accent)}
[data-testid="stSliderThumbValue"],[data-testid="stSliderThumbValue"] p{font-variant-numeric:tabular-nums;font-size:.8rem;color:var(--c-text) !important}

/* ---------- segmented control and chips (FRAGILE aria-checked / data-selected hooks) ---------- */
[data-testid="stButtonGroup"] button{border-radius:var(--c-r-sm) !important;border:1px solid var(--c-border-strong) !important;
  background:var(--c-surface);color:var(--c-muted);font-weight:500;box-shadow:none;
  transition:background var(--c-d) var(--c-ease),color var(--c-d) var(--c-ease),border-color var(--c-d) var(--c-ease),transform var(--c-d-fast) var(--c-ease)}
[data-testid="stButtonGroup"] button p{color:inherit}
[data-testid="stButtonGroup"] button:hover{color:var(--c-text);background:var(--c-surface-2);border-color:var(--c-faint) !important}
[data-testid="stButtonGroup"] button:active{transform:scale(.98)}
[data-testid="stButtonGroup"] button[aria-checked="true"],[data-testid="stButtonGroup"] button[data-selected="true"]{color:var(--c-text);background:var(--c-accent-soft);
  border-color:var(--c-accent-line) !important;font-weight:600}

/* ---------- tabs: one accent underline (FRAGILE) ---------- */
[data-testid="stTabs"] [role="tablist"]{gap:8px;background:transparent;box-shadow:inset 0 -1px 0 var(--c-border);border-bottom:0}
[data-testid="stTab"]{color:var(--c-muted);font-weight:500;padding:8px 16px;background:transparent;border:0;box-shadow:none;
  transition:color var(--c-d) var(--c-ease)}
[data-testid="stTab"]:hover{color:var(--c-text)}
[data-testid="stTab"] p{color:inherit}
[data-testid="stTab"][aria-selected="true"]{color:var(--c-text);font-weight:600}
[data-testid="stTab"] > div[data-rac]{background:var(--c-accent) !important;height:2px !important;border:0 !important}
[data-testid="stTabPanel"]{padding-top:16px;animation:none}

/* ---------- cards, expanders, alerts, native tables ---------- */
[class*="st-key-card_"]{background:var(--c-surface);border:1px solid var(--c-border);border-radius:var(--c-r);padding:16px 16px 8px;
  animation:none}
@media (max-width:640px){[class*="st-key-card_"]{padding:8px 8px 0}}
[data-testid="stExpander"]{border:1px solid var(--c-border);background:var(--c-surface);border-radius:var(--c-r);overflow:hidden}
[data-testid="stExpander"] details{border:0;background:transparent}
[data-testid="stExpander"] summary{padding:12px 16px;font-weight:500;color:var(--c-text);transition:background var(--c-d) var(--c-ease)}
[data-testid="stExpander"] summary:hover{background:var(--c-surface-2);color:var(--c-text)}
[data-testid="stExpander"] details[open] > summary{border-bottom:1px solid var(--c-border)}
[data-testid="stExpander"] details[open] > div{animation:none}
[data-testid="stDataFrame"],[data-testid="stDataFrameResizable"]{border-radius:var(--c-r);overflow:hidden;border:1px solid var(--c-border)}
[data-testid="stAlert"]{border:1px solid var(--c-border);border-radius:var(--c-r-sm);background:var(--c-surface)}
[data-testid="stAlertContainer"]{background:transparent !important}
[data-testid="stAlert"] *{color:var(--c-text)}
[data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]){border-left:3px solid var(--c-amber);background:var(--c-caution-bg)}
[data-testid="stAlert"]:has([data-testid="stAlertContentError"]){border-left:3px solid var(--c-neg);background:var(--c-poor-bg)}
[data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]){border-left:3px solid var(--c-accent-text)}
[data-testid="stSpinner"],[data-testid="stSpinner"] *{color:var(--c-muted)}
code{background:var(--c-surface-2);color:var(--c-text);border-radius:4px;padding:.1em .35em;font-size:.88em;font-family:var(--c-mono)}

/* ---------- motion: things fade and rise once, when they first appear ---------- */
@keyframes c-in{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
@keyframes c-fill{from{transform:scaleX(0)}to{transform:scaleX(1)}}
@keyframes c-shimmer{from{background-position:200% 0}to{background-position:-200% 0}}
@keyframes c-slide{from{transform:translateX(-100%)}to{transform:translateX(350%)}}
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] > [data-testid="stElementContainer"]{
  animation:none}
[data-testid="stPlotlyChart"]{animation:none}

/* ============================ components ============================ */
.c-ic{display:inline-block;flex:none;width:18px;height:18px;background:currentColor;
  -webkit-mask:var(--ic) center/contain no-repeat;mask:var(--ic) center/contain no-repeat}
.c-ic.search{--ic:var(--c-ic-search)} .c-ic.table{--ic:var(--c-ic-table)} .c-ic.range{--ic:var(--c-ic-range)}
.c-ic.check{--ic:var(--c-ic-check)} .c-ic.alert{--ic:var(--c-ic-alert)} .c-ic.cross{--ic:var(--c-ic-cross)}
.c-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.c-num{font-variant-numeric:tabular-nums;font-feature-settings:"tnum" 1}
.c-label{font-size:.72rem;font-weight:600;color:var(--c-muted)}

/* page header */
.c-head{display:flex;align-items:center;gap:16px;margin:0 0 8px}
.c-head-mark{flex:none;width:40px;height:40px;border-radius:var(--c-r-sm);display:grid;place-items:center;
  background:var(--c-surface);border:1px solid var(--c-border)}
.c-head-mark img{width:22px;height:26px;display:block}
.c-title{font-size:clamp(1.5rem,2.6vw,1.9rem);line-height:1.15;font-weight:650;letter-spacing:-0.02em;margin:0;padding:0;color:var(--c-text)}
.c-sub{margin:4px 0 0;color:var(--c-muted);font-size:.95rem;line-height:1.5;max-width:64ch}
@media (max-width:640px){.c-sub{font-size:.88rem}}

/* step strip: Screen -> Build -> Value */
.st-key-stepbar{position:sticky;top:60px;z-index:40;background:var(--c-bg);padding:8px 0;margin:0 0 -8px}
ol.c-steps{list-style:none;display:flex;align-items:center;gap:8px;margin:0 !important;padding:0 !important}
.c-steps li{margin:0 !important;padding:0 !important}
.c-step{display:flex;align-items:center;gap:8px;padding:8px 16px 8px 8px;border-radius:var(--c-r-sm);font-size:.88rem;font-weight:500;
  color:var(--c-faint);background:transparent;border:1px solid transparent;text-decoration:none !important;white-space:nowrap;
  transition:background var(--c-d) var(--c-ease),color var(--c-d) var(--c-ease),border-color var(--c-d) var(--c-ease),transform var(--c-d-fast) var(--c-ease)}
a.c-step{cursor:pointer}
a.c-step:hover{background:var(--c-surface-2);color:var(--c-text)}
a.c-step:active{transform:scale(.98)}
.c-step-ic{display:grid;place-items:center;width:28px;height:28px;border-radius:50%;background:var(--c-surface-2);
  border:1px solid var(--c-border-strong);color:var(--c-faint);transition:background var(--c-d-slow) var(--c-ease),color var(--c-d-slow) var(--c-ease)}
.c-step-ic .c-ic{width:14px;height:14px}
.c-step.is-done{color:var(--c-text)}
.c-step.is-done .c-step-ic{background:var(--c-accent-soft);border-color:var(--c-accent-line);color:var(--c-accent-text)}
.c-step.is-active{color:var(--c-text);font-weight:600;background:var(--c-surface);border-color:var(--c-border)}
.c-step.is-active .c-step-ic{background:var(--c-accent);border-color:var(--c-accent);color:var(--c-ink)}
.c-step-sep{flex:1 1 24px;max-width:72px;height:2px;border-radius:2px;background:var(--c-border);overflow:hidden}
.c-step-sep i{display:block;height:100%;background:var(--c-accent);transform-origin:left;transform:scaleX(0)}
.c-step-sep.is-done i{transform:scaleX(1);animation:c-fill var(--c-d-slow) var(--c-ease) both}
@media (max-width:640px){.c-step{padding:8px;font-size:.8rem;gap:6px;min-height:44px}.c-step-sep{flex-basis:8px}
  .st-key-stepbar{top:56px}}

/* how it works (landing) */
.c-how{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin:0}
.c-how-i{display:flex;gap:12px;align-items:flex-start;padding:16px;border:1px solid var(--c-border);border-radius:var(--c-r);background:var(--c-surface)}
.c-how-ic{flex:none;display:grid;place-items:center;width:32px;height:32px;border-radius:var(--c-r-sm);background:var(--c-accent-soft);color:var(--c-accent-text)}
.c-how-t{font-weight:600;font-size:.92rem;color:var(--c-text)}
.c-how-d{color:var(--c-muted);font-size:.85rem;line-height:1.5;margin-top:2px}
@media (max-width:760px){.c-how{grid-template-columns:1fr;gap:8px}}

/* KPI tiles */
.c-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(176px,1fr));gap:16px;margin:0}
.c-kpi{padding:16px;border-radius:var(--c-r);background:var(--c-surface);border:1px solid var(--c-border);
  transition:border-color var(--c-d) var(--c-ease),background var(--c-d) var(--c-ease)}
.c-kpi:hover{border-color:var(--c-border-strong);background:var(--c-surface-2)}
.c-kpi-v{margin-top:8px;font-size:1.6rem;font-weight:600;letter-spacing:-0.02em;color:var(--c-text);line-height:1.15;
  font-variant-numeric:tabular-nums}
.c-kpi-s{margin-top:4px;font-size:.8rem;color:var(--c-muted)}
.c-kpi.is-pos .c-kpi-v,.is-pos > .c-tone{color:var(--c-pos)} .c-kpi.is-neg .c-kpi-v,.is-neg > .c-tone{color:var(--c-neg)}
@media (max-width:640px){.c-kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.c-kpi{padding:10px}.c-kpi-v{font-size:1.1rem;overflow-wrap:anywhere}}

/* banners: icon + text carry the meaning, colour only supports it */
.c-banner{display:flex;gap:12px;align-items:flex-start;padding:12px 16px;border-radius:var(--c-r-sm);margin:0;
  background:var(--c-surface);border:1px solid var(--c-border);border-left-width:3px}
.c-banner-ic{flex:none;margin-top:2px}
.c-banner-t{font-weight:600;color:var(--c-text);font-size:.92rem;line-height:1.45}
.c-banner-b{color:var(--c-muted);font-size:.85rem;line-height:1.55;margin-top:4px;white-space:pre-line}
.c-banner.is-ok{border-left-color:var(--c-pos);background:var(--c-ok-bg)} .c-banner.is-ok .c-banner-ic{color:var(--c-pos)}
.c-banner.is-caution{border-left-color:var(--c-amber);background:var(--c-caution-bg)} .c-banner.is-caution .c-banner-ic{color:var(--c-amber)}
.c-banner.is-poor{border-left-color:var(--c-neg);background:var(--c-poor-bg)} .c-banner.is-poor .c-banner-ic{color:var(--c-neg)}

.c-pills{display:flex;flex-wrap:wrap;gap:8px;margin:0}
.c-pill{display:inline-flex;align-items:center;padding:2px 8px;border-radius:999px;font-size:.76rem;font-weight:500;
  color:var(--c-muted);background:var(--c-surface-2);border:1px solid var(--c-border);white-space:nowrap}
.c-pill.is-accent{color:var(--c-accent-text);border-color:var(--c-accent-line);background:var(--c-accent-soft)}
.c-pill.is-ok{color:var(--c-pos)} .c-pill.is-caution{color:var(--c-amber)} .c-pill.is-poor{color:var(--c-neg)}

/* peer-implied target price: the headline card of the Value step */
.c-tp{margin-top:8px;display:grid;grid-template-columns:minmax(240px,1fr) minmax(280px,1.4fr);gap:24px;padding:24px;border-radius:var(--c-r);
  background:var(--c-surface);border:1px solid var(--c-border);animation:none}
.c-tp-v{margin-top:8px;font-size:2.5rem;font-weight:650;letter-spacing:-0.03em;line-height:1.05;color:var(--c-text);font-variant-numeric:tabular-nums}
.c-tp-ccy{font-size:1rem;font-weight:500;color:var(--c-muted);letter-spacing:0;margin-left:4px}
.c-tp-up{margin-top:8px;font-size:.95rem;font-weight:600;font-variant-numeric:tabular-nums}
.c-tp-up.is-pos{color:var(--c-pos)} .c-tp-up.is-neg{color:var(--c-neg)} .c-tp-up small{font-weight:400;color:var(--c-muted);font-size:.85rem}
.c-tp-range{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.c-tp-cell{padding:8px 12px;border-radius:var(--c-r-sm);background:var(--c-surface-2);border:1px solid var(--c-border)}
.c-tp-cell b{display:block;margin-top:4px;font-size:1.1rem;font-weight:600;color:var(--c-text);font-variant-numeric:tabular-nums}
.c-tp-cell.is-mid{border-color:var(--c-accent-line);background:var(--c-accent-soft)}
.c-tp-cell small{display:block;color:var(--c-faint);font-size:.72rem;margin-top:2px}
.c-tp-bar{position:relative;height:40px;margin-top:16px}
.c-tp-track{position:absolute;left:0;right:0;top:19px;height:2px;background:var(--c-border);border-radius:2px}
.c-tp-span{position:absolute;top:14px;height:12px;border-radius:3px;background:var(--c-accent-soft);border:1px solid var(--c-accent-line);
  transform-origin:left;animation:c-fill var(--c-d-slow) var(--c-ease) both}
.c-tp-mid{position:absolute;top:8px;width:3px;height:24px;margin-left:-1px;border-radius:2px;background:var(--c-accent-text)}
.c-tp-cur{position:absolute;top:4px;width:0;height:32px;border-left:1px dashed var(--c-text)}
.c-tp-cur span{position:absolute;top:30px;left:0;transform:translateX(-50%);font-size:.7rem;color:var(--c-muted);white-space:nowrap}
.c-tp-warn{grid-column:1/-1;display:flex;gap:8px;align-items:flex-start;padding:8px 12px;border-radius:var(--c-r-sm);font-size:.85rem;line-height:1.5;
  border:1px solid var(--c-border);border-left-width:3px;color:var(--c-text)}
.c-tp-warn.is-caution{border-left-color:var(--c-amber);background:var(--c-caution-bg)} .c-tp-warn.is-caution .c-ic{color:var(--c-amber)}
.c-tp-warn.is-poor{border-left-color:var(--c-neg);background:var(--c-poor-bg)} .c-tp-warn.is-poor .c-ic{color:var(--c-neg)}
.c-tp-note{grid-column:1/-1;margin:0;color:var(--c-muted);font-size:.8rem;line-height:1.5}
@media (max-width:760px){.c-tp{grid-template-columns:1fr;gap:16px;padding:16px}.c-tp-v{font-size:2rem}.c-tp-bar{margin-bottom:8px}}

/* landing preview card */
.c-prev{padding:24px;border-radius:var(--c-r);background:var(--c-surface);border:1px solid var(--c-border)}
.c-prev-h{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline;justify-content:space-between;margin-bottom:16px}
.c-prev-n{font-weight:600;color:var(--c-text);font-size:1rem}
.c-prev-g{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
.c-prev-v{margin-top:4px;font-size:1.5rem;font-weight:600;letter-spacing:-0.02em;color:var(--c-text);font-variant-numeric:tabular-nums}
.c-prev-s{font-size:.8rem;color:var(--c-muted);margin-top:2px}
.c-prev-s.is-pos{color:var(--c-pos)} .c-prev-s.is-neg{color:var(--c-neg)}
.c-strip{position:relative;height:56px;margin-top:24px}
.c-strip-axis{position:absolute;left:0;right:0;top:20px;height:1px;background:var(--c-border-strong)}
.c-strip-band{position:absolute;top:10px;height:20px;background:var(--c-peer-soft);border-radius:3px}
.c-strip-dot{position:absolute;top:16px;width:9px;height:9px;margin-left:-4px;border-radius:50%;background:var(--c-peer);
  animation:none}
.c-strip-dot.is-out{background:transparent;border:2px solid var(--c-amber)}
.c-strip-med{position:absolute;top:6px;width:2px;height:28px;margin-left:-1px;background:var(--c-text);border-radius:2px}
.c-strip-tgt{position:absolute;top:13px;width:14px;height:14px;margin-left:-7px;background:var(--c-accent);border:2px solid var(--c-accent-text);
  transform:rotate(45deg);border-radius:2px}
.c-strip-lab{position:absolute;top:38px;transform:translateX(-50%);font-size:.7rem;color:var(--c-muted);white-space:nowrap}
.c-strip-lab.is-tgt{color:var(--c-accent-text);top:-8px}
.c-prev-f{margin:16px 0 0;font-size:.8rem;color:var(--c-faint)}
@media (max-width:640px){.c-prev{padding:16px}.c-prev-g{grid-template-columns:1fr 1fr;gap:12px}.c-prev-v{font-size:1.2rem}}

/* skeleton loader with a one-line status */
.c-skel{padding:16px;border-radius:var(--c-r);background:var(--c-surface);border:1px solid var(--c-border)}
.c-skel-msg{display:flex;align-items:center;gap:8px;color:var(--c-muted);font-size:.88rem;font-variant-numeric:tabular-nums}
.c-skel-bar{position:relative;height:2px;margin:12px 0 16px;background:var(--c-border);border-radius:2px;overflow:hidden}
.c-skel-bar i{position:absolute;inset:0 auto 0 0;width:30%;background:var(--c-accent);border-radius:2px;animation:c-slide 1.1s ease-in-out infinite}
.c-skel-row{height:14px;margin:12px 0;border-radius:4px;
  background:linear-gradient(90deg,var(--c-surface-2) 25%,var(--c-surface-3) 50%,var(--c-surface-2) 75%);background-size:200% 100%;
  animation:c-shimmer 1.4s linear infinite}

/* ---------- data tables: sticky header and first column, zebra rows, separate statistics and target blocks ---------- */
.c-table-wrap{overflow:auto;max-height:720px;border-radius:var(--c-r);background:var(--c-surface);border:1px solid var(--c-border);margin:0 0 8px;
  animation:none}
table.bank{border-collapse:separate;border-spacing:0;width:100%;font-family:var(--c-font);font-size:.82rem;
  font-variant-numeric:tabular-nums;font-feature-settings:"tnum" 1;color:var(--c-text)}
table.bank th,table.bank td{padding:8px 12px;border-bottom:1px solid var(--c-border);white-space:nowrap;text-align:right;
  background:var(--c-surface);color:var(--c-text);font-weight:400}
table.bank thead th{position:sticky;top:0;z-index:2;background:var(--c-surface-2);color:var(--c-muted);font-weight:600;font-size:.72rem;
  vertical-align:bottom;border-bottom:1px solid var(--c-border-strong)}
table.bank .txt,table.bank tbody th{text-align:left}
table.bank tbody th{position:sticky;left:0;z-index:1;font-weight:500;color:var(--c-muted);border-right:1px solid var(--c-border)}
table.bank thead th:first-child{left:0;z-index:3;border-right:1px solid var(--c-border)}
table.bank tbody tr.peer:nth-child(even) td,table.bank tbody tr.peer:nth-child(even) th{background:var(--c-surface)}
table.bank tbody tr :is(td,th){transition:background var(--c-d-fast) var(--c-ease)}
table.bank tbody tr:hover td,table.bank tbody tr:hover th{background:var(--c-surface-2)}
table.bank tbody tr:last-child td,table.bank tbody tr:last-child th{border-bottom:0}
table.bank td.nm{color:var(--c-faint)}
table.bank td.pos{color:var(--c-pos)} table.bank td.neg{color:var(--c-neg)}
table.bank td.pos.fill{background:var(--c-ok-bg);font-weight:600} table.bank td.neg.fill{background:var(--c-poor-bg);font-weight:600}
table.bank td.out{color:var(--c-amber);background:var(--c-caution-bg)}
table.bank td[title]{cursor:help;text-decoration:underline dotted var(--c-amber);text-underline-offset:3px}
table.bank tr.stats td,table.bank tr.stats th{background:var(--c-surface-2);color:var(--c-muted);border-bottom-color:var(--c-border)}
table.bank tr.stats.first td,table.bank tr.stats.first th{border-top:1px solid var(--c-border-strong)}
table.bank tr.stats.median td,table.bank tr.stats.median th{color:var(--c-text);font-weight:600}
table.bank tr.target td,table.bank tr.target th{background:var(--c-surface);font-weight:600;color:var(--c-text);
  border-top:2px solid var(--c-accent)}
table.bank tr.target th{box-shadow:inset 3px 0 0 var(--c-accent);color:var(--c-accent-text)}
table.bank tr.after td,table.bank tr.after th{color:var(--c-muted)}

.c-foot{margin:32px 0 0;padding-top:16px;border-top:1px solid var(--c-border);color:var(--c-faint);font-size:.8rem;line-height:1.6}

/* The masthead doubles as a route to the two exchange feeds. */
.st-key-masthead{border-bottom:1px solid var(--c-border);padding-bottom:12px}
.st-key-masthead .c-head{gap:12px;margin:0}
.st-key-masthead .c-title{font-size:22px;font-weight:600;white-space:nowrap}
.st-key-masthead .c-head-mark{background:none;border:0;width:24px}
.st-key-venues{gap:12px;flex-shrink:0}
.st-key-venues button p,.venue-label{font-size:14px}
.venue-label{color:var(--c-muted)}
.st-key-venues button p{color:var(--c-accent-text)}
.st-key-venues button:hover p{text-decoration:underline;text-underline-offset:4px}
.st-key-ferrari{padding:16px 0;margin-top:-12px}
.st-key-ferrari [data-testid=stColumn] [data-testid=stVerticalBlock]{gap:12px}
.st-key-ferrari [data-testid=stColumn] [data-testid=stDownloadButton] button{width:100%}
.st-key-ferrari .source-date span{border-inline:1px solid var(--c-border-strong);padding-inline:8px;margin-inline:4px}
.st-key-ferrari [role=radiogroup]{width:100%;border-radius:var(--c-r-sm)}
.st-key-ferrari .marque{font-size:clamp(44px,5vw,68px)}
.marque small{vertical-align:middle;letter-spacing:0}
.quote strong{font-size:clamp(44px,4vw,60px);font-weight:500;line-height:1.12}
.ledger,.ledger dt,.ledger dd{margin:0}

.ledger>div{display:flex;justify-content:space-between;align-items:baseline;border-top:1px solid var(--c-border);padding:4px 0}
.ledger dd{color:var(--c-text);font-weight:500}
.range-title{display:flex;align-items:baseline;justify-content:space-between;font-size:20px;font-weight:500}
.range-title span{font-size:14px;font-weight:400;color:var(--c-muted)}
.compare{background:var(--c-surface);padding:8px 12px}
.compare select{background:var(--c-surface)}
.compare .pair{gap:12px}
.st-key-ferrari .peer-story{min-height:0;max-width:none}
@media(min-width:850px){
 .st-key-ferrari [data-testid=stColumn]:first-child{border-right:1px solid var(--c-border);padding-right:28px}
}
@media(max-width:850px){
 .st-key-masthead{gap:0;flex-wrap:wrap}
 .st-key-venues{gap:8px}
 .st-key-ferrari .source-date{font-size:13px}
 .st-key-ferrari .source-date span{padding-inline:4px;margin-inline:0}
 .price-line{flex-wrap:wrap;gap:8px}
 .st-key-ferrari .compare .pair{flex-wrap:wrap;font-size:13px;gap:4px}
 .compare b{margin:0}
}
@media(max-width:640px){
 .st-key-ferrari{padding-top:12px}
 .st-key-ferrari [data-testid=stColumn] [data-testid=stVerticalBlock]{gap:8px}
 .st-key-ferrari .marque{font-size:40px}
 .st-key-ferrari .range-title{font-size:17px}
 .st-key-ferrari .peer-story{line-height:1.4}
 .st-key-ferrari .compare .pair span{display:grid;gap:4px}
}

.st-key-ferrari .has-guide::after{
  content:"";position:absolute;inset:0 0 auto;pointer-events:none;height:1px;
  background:var(--c-accent-line);transform:translateY(var(--guide-y));opacity:.6;
  transition:transform 150ms var(--c-ease)}
/* Let the price carry the accent. Excel stays in the same place in both scenarios. */
.stApp .st-key-searchbox button[data-testid=stBaseButton-primary]{
  background:var(--c-text);border-color:var(--c-text);color:var(--c-ink)}
.stApp .st-key-searchbox button[data-testid=stBaseButton-primary]:hover{
  background:var(--c-accent-hover);border-color:var(--c-accent-hover)}
.stApp .st-key-ferrari [data-testid=stDownloadButton] button{
  background:transparent;border-color:var(--c-accent-line);color:var(--c-accent-text)}
.stApp .st-key-ferrari [data-testid=stDownloadButton] button p{color:inherit}
.stApp .st-key-ferrari [data-testid=stDownloadButton] button:hover{
  background:var(--c-accent);color:var(--c-ink)}
/* The unchanging scale survives a Streamlit fragment update. Only the range moves. */
.price-scale{position:relative;overflow:clip;height:44px;color:var(--c-muted);font-size:13px;
  --start:var(--auto-start);--span:var(--auto-span);--mid:var(--auto-mid);--other:var(--lux-mid)}
.st-key-ferrari:has(.quote.curated) .price-scale{
  --start:var(--lux-start);--span:var(--lux-span);--mid:var(--lux-mid);--other:var(--auto-mid)}
.graduations{height:24px;display:flex;justify-content:space-between;align-items:center}
.graduations i{height:7px;width:1px;background:var(--c-border-strong)}
.graduations i:nth-child(5n+1){height:14px}
.price-scale .band,.price-scale .needle,.price-scale .alternative{
  position:absolute;inset:0 0 auto;pointer-events:none;transition:transform 280ms var(--c-ease)}
.price-scale .band{top:7px;height:10px;background:var(--c-accent);
  transform-origin:left;transform:translateX(var(--start)) scaleX(var(--span))}
.price-scale .needle{transform:translateX(var(--mid))}
.price-scale .needle::before,.price-scale .alternative::before{
  content:"";display:block;width:3px;height:24px;background:var(--c-accent-text);
  margin-left:-1px;box-shadow:0 0 0 1px var(--c-bg)}
.price-scale .scale-market{position:absolute;top:0;border-left:2px solid var(--c-text);height:22px;margin-left:-2px}
.price-scale .scale-market span{position:absolute;right:0;top:24px;white-space:nowrap;color:var(--c-text)}
.price-scale .alternative{width:100%;opacity:0;transform:translateX(var(--other)) scaleY(.5);
  transform-origin:left 12px;transition:opacity 160ms ease,transform 220ms var(--c-ease)}
.price-scale .alternative::before{background:var(--c-text)}
.price-scale .alternative span{position:absolute;top:24px;white-space:nowrap;transform:translateX(-50%)}
.st-key-ferrari:has(.quote.auto) .alternative span:first-child,
.st-key-ferrari:has(.quote.curated) .alternative span:last-child{display:none}
.st-key-ferrari:has([role=radio][aria-checked=false]:focus-visible) .alternative{
  opacity:1;transform:translateX(var(--other))}
@media(hover:hover){
  .st-key-ferrari:has([role=radio][aria-checked=false]:hover) .alternative,
  .price-scale:hover .alternative{opacity:1;transform:translateX(var(--other))}
}
.st-key-ferrari .ledger{padding:0;margin:0;color:var(--c-muted);font-size:15px}
@media(max-width:640px){.st-key-ferrari .ledger{font-size:14px}.price-scale{font-size:12px}}
.st-key-searchbox [role=group]{position:relative}
.st-key-searchbox [role=group]::after,.st-key-venues button::after{
  content:"";position:absolute;inset:auto 12px 0;height:2px;pointer-events:none;
  background:var(--c-accent);transform:scaleX(0);transform-origin:left;transition:transform 240ms var(--c-ease)}
.st-key-venues button{position:relative}
.st-key-venues button::after{inset:auto 0 0}
.st-key-searchbox [role=group]:focus-within::after,.st-key-venues button:is(:hover,:focus-visible)::after{
  transform:scaleX(1)}
@media(prefers-reduced-motion:no-preference){
  @keyframes desk-rise{from{opacity:.12;transform:translateY(12px)}to{opacity:1;transform:none}}
  @keyframes desk-mark{from{opacity:0;transform:scaleY(.05)}to{opacity:1;transform:scaleY(1)}}
  .graduations i{animation:desk-mark 240ms var(--c-ease) backwards}
  .graduations i:nth-child(2n){animation-delay:60ms}
  .graduations i:nth-child(5n+1){animation-delay:120ms}
  .compare .pair.active b{display:inline-block;animation:desk-rise 180ms var(--c-ease)}
  .st-key-ferrari .ledger dd{animation:desk-rise 260ms var(--c-ease) 40ms backwards}
  .st-key-ferrari .peer-story{animation:desk-rise 240ms var(--c-ease) 80ms backwards}
  .st-key-ferrari .marque{animation:desk-rise 300ms var(--c-ease) backwards}
  .st-key-ferrari .marque small{display:inline-block;animation:desk-rise 260ms var(--c-ease) 100ms backwards}
  .st-key-ferrari .range-title{animation:desk-rise 260ms var(--c-ease) 120ms backwards}
  .st-key-masthead .c-head-mark{animation:desk-mark 260ms var(--c-ease)}
  .st-key-searchbox{animation:desk-rise 240ms var(--c-ease) 40ms backwards}
}

/* ---------- motion safety ---------- */
@media (prefers-reduced-motion:reduce){
  *,*::before,*::after{animation-duration:.01ms !important;animation-iteration-count:1 !important;
    transition-duration:.01ms !important;scroll-behavior:auto !important}
  .c-skel-bar i{animation:none;width:100%;opacity:.4}
  __BTN__:active,a.c-step:active{transform:none}
}
"""

# Smooth scrolling for the step strip. Runs once per page; elements
# carry their final text already, so without JavaScript (or with reduced motion) nothing is lost.
_JS = r"""
(function(){
  // Community Cloud serves the app in a same-origin frame under /~/+/.
  // Leave unrelated embedding pages alone and resolve assets inside the app.
  var w = window;
  try {
    if (window.location.pathname.startsWith('/~/+/') && window.parent.location.origin === location.origin) {
      w = window.parent;
    }
  } catch (_) { /* A cross-origin embed owns its own shortcuts. */ }
  if (w.__cmpMotion) return; w.__cmpMotion = true;
  var d = w.document, still = w.matchMedia('(prefers-reduced-motion: reduce)');
  // The first manifest wins. Replace the wrapper defaults before registering ours.
  d.head.querySelectorAll('link[rel="manifest"],link[rel="apple-touch-icon"]').forEach(el => el.remove());
  for (const [rel, file, sizes] of [
    ['manifest', 'desk.webmanifest', ''],
    ['apple-touch-icon', 'apple-icon-180.png', '180x180'],
    ['icon', 'icon-192.png', '192x192'],
    ['icon', 'icon-512.png', '512x512']
  ]) {
    const link = d.createElement('link');
    link.rel = rel;
    link.href = new URL('app/static/' + file, window.location.href).href;
    if (sizes) { link.sizes = sizes; link.type = 'image/png'; }
    d.head.appendChild(link);
  }
  document.addEventListener('click', function(ev){
    var a = ev.target.closest ? ev.target.closest('a[data-goto]') : null; if (!a) return;
    var el = document.getElementById(a.getAttribute('data-goto')); if (!el) return;
    ev.preventDefault(); el.scrollIntoView({behavior: still.matches ? 'auto' : 'smooth', block: 'start'});
  });
})();
"""


def css() -> str:
    """The full stylesheet (font import, variables, rules)."""
    rules = _CSS.replace("__BTN__:hover", ",".join(f"{s}:hover" for s in _BTN.split(",")))
    rules = rules.replace("__BTN__:active", ",".join(f"{s}:active" for s in _BTN.split(",")))
    rules = rules.replace("__BTN__:disabled", ",".join(f"{s}:disabled" for s in _BTN.split(",")))
    rules = rules.replace("__BTN__ p", ",".join(f"{s} p" for s in _BTN.split(",")))
    rules = rules.replace("__BTN__", _BTN)
    for suffix in (":hover", ":active", " p"):
        rules = rules.replace(f"__PRIMARY__{suffix}", ",".join(f"{s}{suffix}" for s in _PRIMARY.split(",")))
    rules = rules.replace("__PRIMARY__", _PRIMARY).replace("__FIELD__", _FIELD)
    return f"@import url('{FONT_IMPORT}');\n{_variables()}\n{rules}"


def script() -> str:
    return _JS + Path(__file__).with_name("field_motion.js").read_text()


def inject_theme() -> None:
    """Inject the stylesheet and the small motion script. Call once, near the top of the script."""
    import streamlit as st

    st.html(f"<style>{css()}</style>")
    st.html(f"<script>{script()}</script>", unsafe_allow_javascript=True)


def page_config() -> dict:
    """Keyword arguments for st.set_page_config (title and favicon); add layout / sidebar state yourself."""
    return {"page_title": "Global Trading Comps", "page_icon": str(ASSETS / "favicon-32.png")}


# ============================================================================================ HTML helpers

def _e(text: object) -> str:
    return escape("" if text is None else str(text), quote=True)


def icon(name: str) -> str:
    if name not in ICONS:
        raise ValueError(f"icon must be one of {sorted(ICONS)}")
    return f'<span class="c-ic {name}" aria-hidden="true"></span>'


@dataclass(frozen=True)
class Num:
    """A formatted headline number with its underlying value.

    ``text`` is the final, formatted text (always what is shown at rest and to screen readers);
    ``value`` is the same number as a float, with the decimals, prefix and suffix recorded alongside the rendered text.
    """
    value: float
    text: str
    decimals: int = 1
    prefix: str = ""
    suffix: str = ""

    def html(self) -> str:
        if self.value is None or not math.isfinite(self.value):
            return _e(self.text)
        return (f'<span class="c-num" data-count="{self.value:.6g}" data-dec="{int(self.decimals)}" '
                f'data-pre="{_e(self.prefix)}" data-suf="{_e(self.suffix)}">{_e(self.text)}</span>')


def _val(v) -> str:
    return v.html() if isinstance(v, Num) else _e(v)


def mark_svg() -> str:
    """Brand mark: three range bars and a vertical line through them (a comps "football field"),
    in the single accent colour. Source for the icon files in assets/ too."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="100 72 312 368">'
        f'<rect x="112" y="124" width="232" height="64" rx="16" fill="{T.ACCENT}"/>'
        f'<rect x="196" y="224" width="204" height="64" rx="16" fill="{T.ACCENT}" fill-opacity="0.72"/>'
        f'<rect x="144" y="324" width="160" height="64" rx="16" fill="{T.ACCENT}" fill-opacity="0.46"/>'
        f'<rect x="242" y="88" width="28" height="336" rx="14" fill="{T.TEXT}"/></svg>'
    )


def mark_img() -> str:
    """The mark as a data-URI <img> (st.html's sanitiser removes inline <svg> but keeps images)."""
    data = base64.b64encode(mark_svg().encode()).decode()
    return f'<img src="data:image/svg+xml;base64,{data}" alt="" width="22" height="26">'


def header(title: str, subtitle: str = "") -> str:
    """Page header: brand mark, title (the page's h1) and one line of what the product does."""
    return ('<header class="c-head"><div class="c-head-mark">' + mark_img() + "</div><div>"
            f'<h1 class="c-title">{_e(title)}</h1>'
            + (f'<p class="c-sub">{_e(subtitle)}</p>' if subtitle else "") + "</div></header>")


STEPS = (("Screen", "search", "screen"), ("Build", "table", "build"), ("Value", "range", "value"))


def steps(current: int = 1, reached: int | None = None, labels: Sequence[tuple[str, str, str]] = STEPS) -> str:
    """Step strip. ``current`` (1-based) is highlighted; steps up to ``reached`` (default: current) are
    links that scroll to their section (anchor ids "screen", "build", "value"); later steps are not
    clickable yet. The connector before a reached step is filled with the accent."""
    reached = current if reached is None else max(reached, current)
    out = []
    for i, (label, ic, anchor) in enumerate(labels, 1):
        state = "is-active" if i == current else "is-done" if i <= reached else ""
        inner = (f'<span class="c-step-ic">{icon("check" if i < current else ic)}</span>'
                 f'<span><span class="c-sr">Step {i}: </span>{_e(label)}</span>')
        if i <= reached:
            aria = ' aria-current="step"' if i == current else ""
            out.append(f'<li><a class="c-step {state}" href="#{anchor}" data-goto="{anchor}"{aria}>{inner}</a></li>')
        else:
            out.append(f'<li><span class="c-step" aria-disabled="true">{inner}</span></li>')
        if i < len(labels):
            done = " is-done" if i < reached else ""
            out.append(f'<li class="c-step-sep{done}" aria-hidden="true"><i></i></li>')
    return '<nav aria-label="Steps"><ol class="c-steps">' + "".join(out) + "</ol></nav>"


HOW_IT_WORKS = (
    ("search", "1 · Screen", "Candidates are found by business description, industry and size, then ranked "
                              "with a transparent 0–100 score."),
    ("table", "2 · Build", "Financials are converted to one currency at one date; enterprise value and "
                            "eight multiples are computed for every peer."),
    ("range", "3 · Value", "The peers' multiples give a peer-implied price range for the target, with a "
                            "live Excel model to download."),
)


def how_it_works(items: Sequence[tuple[str, str, str]] = HOW_IT_WORKS) -> str:
    cells = "".join(
        f'<div class="c-how-i"><div class="c-how-ic">{icon(ic)}</div><div><div class="c-how-t">{_e(title)}</div>'
        f'<div class="c-how-d">{_e(text)}</div></div></div>' for ic, title, text in items)
    return f'<div class="c-how">{cells}</div>'


def kpi_row(items: Iterable[Sequence]) -> str:
    """Tiles from (label, value, sub_label[, tone]) tuples. ``value`` is text or a ``Num`` (counts up);
    tone is "" | "pos" | "neg" and colours the value (discount / premium, up / down only)."""
    tiles = []
    for it in items:
        label, value, *rest = it
        sub = rest[0] if rest else ""
        tone = rest[1] if len(rest) > 1 else ""
        cls = f" is-{tone}" if tone in ("pos", "neg") else ""
        tiles.append(f'<div class="c-kpi{cls}"><div class="c-label">{_e(label)}</div>'
                     f'<div class="c-kpi-v">{_val(value)}</div>'
                     + (f'<div class="c-kpi-s">{_e(sub)}</div>' if sub else "") + "</div>")
    return '<div class="c-kpis">' + "".join(tiles) + "</div>"


_LEVELS = {"ok": ("check", "OK"), "caution": ("alert", "Caution"), "poor": ("cross", "Poor")}


def banner(level: str, title: str, body: str = "") -> str:
    """Status banner. level: 'ok' | 'caution' | 'poor'. Meaning is carried by icon and text, not colour alone."""
    if level not in _LEVELS:
        raise ValueError(f"level must be one of {sorted(_LEVELS)}")
    ic, word = _LEVELS[level]
    return (f'<div class="c-banner cmp-banner is-{level}" role="status"><div class="c-banner-ic">{icon(ic)}</div>'
            f'<div><div class="c-banner-t">{_e(title)}<span class="c-sr"> ({word})</span></div>'
            + (f'<div class="c-banner-b">{_e(body)}</div>' if body else "") + "</div></div>")


def pill(text: str, tone: str = "neutral") -> str:
    """Small tag. tone: neutral | accent | ok | caution | poor."""
    cls = "" if tone == "neutral" else f" is-{_e(tone)}"
    return f'<span class="c-pill{cls}">{_e(text)}</span>'


def pills(items: Iterable[str | tuple[str, str]]) -> str:
    """A row of pills; items are text or (text, tone)."""
    return '<div class="c-pills">' + "".join(pill(*it) if isinstance(it, tuple) else pill(it) for it in items) + "</div>"


def skeleton(message: str, rows: int = 5) -> str:
    """Placeholder shown while data loads: a one-line status, a thin progress line and grey rows."""
    widths = (92, 78, 86, 64, 72, 58, 80)
    lines = "".join(f'<div class="c-skel-row" style="width:{widths[i % len(widths)]}%"></div>' for i in range(rows))
    return (f'<div class="c-skel" role="status" aria-live="polite"><div class="c-skel-msg">{_e(message)}</div>'
            f'<div class="c-skel-bar"><i></i></div>{lines}</div>')


def footer(text: str) -> str:
    return f'<p class="c-foot">{_e(text)}</p>'


# ----------------------------------------------------------------------------------- target price card

TARGET_PRICE_NOTE = ("Peer-implied: the price at which the target would trade on its peers' multiples. "
                     "Not a forecast or a recommendation. Educational, not investment advice.")


def _pct_pos(v: float, lo: float, hi: float) -> float:
    return 0.0 if hi <= lo else max(0.0, min(100.0, (v - lo) / (hi - lo) * 100.0))


def _money(v: float | None) -> str:
    return "n/a" if v is None else f"{v:,.2f}"


def _signed(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:+.1f}%"


def target_card(tp, warning: tuple[str, str] | None = None) -> str:
    """Headline card of the Value step, from a ``comps.calc.target_price.TargetPrice``.

    Shows the blended peer-implied price, the upside or downside against the current price, the
    low / mid / high range and a small range bar with the current price marked. ``warning`` =
    (level, text) puts the comparability verdict INSIDE the card when it is "caution" or "poor",
    so the number is never read without it. Nothing is calculated here.
    """
    warn = ""
    if warning and warning[0] in ("caution", "poor"):
        level, text = warning
        warn = (f'<div class="c-tp-warn is-{level}" role="status">{icon(_LEVELS[level][0])}'
                f'<div><b>Comparability: {_LEVELS[level][1].lower()}.</b> {_e(text)}</div></div>')
    note = f'<p class="c-tp-note">{_e(TARGET_PRICE_NOTE)}</p>'
    if not tp.valid:
        return ('<section class="c-tp" aria-label="Peer-implied price"><div><div class="c-label">Peer-implied price</div>'
                '<div class="c-tp-v">NM</div><div class="c-tp-up"><small>No multiple gives a valid price for this '
                'company (see the list of multiples left out).</small></div></div><div></div>' + warn + note + "</section>")
    up = tp.upside
    tone = "" if up is None else ("is-pos" if up >= 0 else "is-neg")
    word = "upside" if up is None or up >= 0 else "downside"
    cur = tp.current
    lo = min(tp.low, cur) if cur else tp.low
    hi = max(tp.high, cur) if cur else tp.high
    pad = (hi - lo) * 0.08 or abs(hi) * 0.1 or 1.0
    lo, hi = lo - pad, hi + pad
    left, right = _pct_pos(tp.low, lo, hi), _pct_pos(tp.high, lo, hi)
    bar = (f'<div class="c-tp-bar" aria-hidden="true"><div class="c-tp-track"></div>'
           f'<div class="c-tp-span" style="left:{left:.2f}%;width:{max(right - left, 0.5):.2f}%"></div>'
           f'<div class="c-tp-mid" style="left:{_pct_pos(tp.mid, lo, hi):.2f}%"></div>'
           + (f'<div class="c-tp-cur" style="left:{_pct_pos(cur, lo, hi):.2f}%"><span>current {_money(cur)}</span></div>'
              if cur else "") + "</div>")
    cells = "".join(
        f'<div class="c-tp-cell{cls}"><span class="c-label">{label}</span><b>{_money(v)}</b><small>{sub}</small></div>'
        for label, v, sub, cls in (("Low", tp.low, "peers' 25th percentile", ""),
                                   ("Mid", tp.mid, "peers' median", " is-mid"),
                                   ("High", tp.high, "peers' 75th percentile", "")))
    main = (f'<div><div class="c-label">Peer-implied price</div>'
            f'<div class="c-tp-v">{Num(tp.mid, _money(tp.mid), 2).html()}<span class="c-tp-ccy">{_e(tp.currency)}</span></div>'
            f'<div class="c-tp-up {tone}">{_signed(up)} {word} <small>vs current price {_money(cur)} {_e(tp.currency)}</small></div></div>')
    return ('<section class="c-tp" aria-label="Peer-implied price">' + main
            + f'<div><div class="c-tp-range">{cells}</div>{bar}</div>' + warn + note + "</section>")


# ----------------------------------------------------------------------------------- landing preview

def preview_card(s: Mapping) -> str:
    """Landing-page preview from a stored summary (``comps.ui.view.summary_dict``): peer median
    EV/EBITDA, the target's premium or discount, the peer-implied price, and a small strip of the
    peers' EV/EBITDA with the target marked. Every number comes from the summary; nothing is computed."""
    def x(v):
        return "NM" if v is None else f"{v:.1f}x"

    med, tgt, prem = s.get("median_ev_ebitda"), s.get("target_ev_ebitda"), s.get("premium")
    tp = s.get("target_price") or {}
    prem_cls = "" if prem is None else (" is-pos" if prem < 0 else " is-neg")
    prem_txt = ("" if prem is None else
                f"{abs(prem) * 100:.1f}% {'discount to' if prem < 0 else 'premium to'} the peer median")
    up = tp.get("upside")
    up_cls = "" if up is None else (" is-pos" if up >= 0 else " is-neg")
    cells = (
        f'<div><div class="c-label">Peer median EV/EBITDA</div><div class="c-prev-v">{x(med)}</div>'
        f'<div class="c-prev-s">LTM, {int(s.get("n_peers") or 0)} peers in statistics</div></div>'
        f'<div><div class="c-label">{_e(s.get("short_name") or s.get("ticker"))} EV/EBITDA</div>'
        f'<div class="c-prev-v">{x(tgt)}</div><div class="c-prev-s{prem_cls}">{_e(prem_txt)}</div></div>'
    )
    if tp.get("mid") is not None:
        cells += (f'<div><div class="c-label">Peer-implied price</div>'
                  f'<div class="c-prev-v">{_money(tp["mid"])} <span class="c-tp-ccy">{_e(tp.get("currency"))}</span></div>'
                  f'<div class="c-prev-s{up_cls}">{_signed(up)} vs current {_money(tp.get("current"))}</div></div>')
    pts = [p for p in s.get("peers", []) if p.get("ev_ebitda") is not None]
    strip = ""
    values = [p["ev_ebitda"] for p in pts if p.get("in_stats", True)] + [v for v in (med, tgt) if v is not None]
    if values:
        hi = max(values) * 1.15
        pos = lambda v: _pct_pos(min(v, hi), 0.0, hi)                       # noqa: E731
        parts = ['<div class="c-strip-axis"></div>']
        p25, p75 = s.get("p25_ev_ebitda"), s.get("p75_ev_ebitda")
        if p25 is not None and p75 is not None:
            parts.append(f'<div class="c-strip-band" style="left:{pos(p25):.2f}%;width:{pos(p75) - pos(p25):.2f}%"></div>')
        for p in pts:
            out = "" if p.get("in_stats", True) else " is-out"
            parts.append(f'<div class="c-strip-dot{out}" style="left:{pos(p["ev_ebitda"]):.2f}%" '
                         f'title="{_e(p.get("ticker"))} {x(p["ev_ebitda"])}"></div>')
        if med is not None:
            parts.append(f'<div class="c-strip-med" style="left:{pos(med):.2f}%"></div>'
                         f'<div class="c-strip-lab" style="left:{pos(med):.2f}%">median {x(med)}</div>')
        if tgt is not None:
            parts.append(f'<div class="c-strip-tgt" style="left:{pos(tgt):.2f}%"></div>'
                         f'<div class="c-strip-lab is-tgt" style="left:{pos(tgt):.2f}%">{_e(s.get("ticker"))} {x(tgt)}</div>')
        strip = ('<div class="c-strip" role="img" aria-label="Peers\' EV/EBITDA with the peer median and the target">'
                 + "".join(parts) + "</div>")
    return ('<section class="c-prev" aria-label="Preview"><div class="c-prev-h">'
            f'<span class="c-prev-n">{_e(s.get("name"))} <span class="c-tp-ccy">{_e(s.get("ticker"))}</span></span>'
            f'<span class="c-label">Preview · as of {_e(s.get("as_of"))}</span></div>'
            f'<div class="c-prev-g">{cells}</div>{strip}'
            '<p class="c-prev-f">From the latest daily refresh. Pick a company above to run it live. '
            'Educational, not investment advice.</p></section>')


# ----------------------------------------------------------------------------------- data tables

TEXT_COLS = ("Company", "Country", "Orig. ccy", "Data date", "FYE", "Status", "Multiple")

# view.multiples_css / implied_css describe meaning with the Excel's light palette (comps/style.py).
# On screen the same meaning is carried by a class, so the colours come from the tokens.
_MEANING = (
    ("font-style: italic", "nm"),
    ("#FFE08A", "out"),
    ("#007A33", "pos"),
    ("#C00000", "neg"),
)


def cell_class(css_text: str) -> str:
    """Translate a meaning-only CSS string from comps.ui.view into table classes:
    nm (not meaningful), out (left out of the statistics), pos / neg (discount / premium), fill."""
    if not css_text:
        return ""
    upper = css_text.upper()
    out = [cls for needle, cls in _MEANING if needle.upper() in upper]
    if "BACKGROUND-COLOR" in upper and ("pos" in out or "neg" in out):
        out.append("fill")
    return " ".join(out)


def bank_table_html(df, css=None, stats_rows: Iterable[str] = (), target_suffix: str = "(target)",
                    text_cols: Iterable[str] = TEXT_COLS, notes: Mapping[tuple[str, str], str] | None = None,
                    index_label: str | None = None) -> str:
    """A display frame as an HTML table (for st.html).

    df: index = row labels (first, sticky column). css: optional frame of meaning-only cell CSS
    (view.multiples_css / implied_css), turned into classes by ``cell_class``. stats_rows: labels of
    the statistics block (drawn as a separate block; the "Median" row is emphasised). A row whose label
    ends with ``target_suffix`` is the target (separated by an accent rule); rows after it (premium /
    discount) belong to it. notes: {(row label, column): text} shown as a tooltip on that cell, for
    values left out of the statistics. Every text is HTML-escaped (company names come from the web).
    """
    stats, texts, notes = set(stats_rows), set(text_cols), notes or {}
    head = [f'<th class="txt" scope="col">{_e(index_label if index_label is not None else (df.index.name or ""))}</th>']
    head += [f'<th scope="col"{" class=txt" if c in texts else ""}>{_e(c)}</th>' for c in df.columns]
    body, seen_stats, after_target = [], False, False
    for label, row in zip(df.index, df.itertuples(index=False, name=None)):
        is_target = str(label).endswith(target_suffix)
        if label in stats:
            cls = "stats" + ("" if seen_stats else " first") + (" median" if str(label) == "Median" else "")
            seen_stats = True
        elif is_target:
            cls, after_target = "target", True
        elif after_target:
            cls = "after"
        else:
            cls = "peer"
        cells = [f'<th scope="row">{_e(label)}</th>']
        for col, value in zip(df.columns, row):
            classes = ["txt"] if col in texts else []
            meaning = cell_class(str(css.at[label, col])) if css is not None else ""
            if meaning:
                classes.append(meaning)
            tip = notes.get((label, col))
            attrs = (f' class="{" ".join(classes)}"' if classes else "") + (f' title="{_e(tip)}"' if tip else "")
            cells.append(f"<td{attrs}>{_e(value)}</td>")
        body.append(f'<tr class="{cls}">' + "".join(cells) + "</tr>")
    return table_wrap('<table class="bank"><thead><tr>' + "".join(head) + "</tr></thead><tbody>"
                      + "".join(body) + "</tbody></table>")


def table_wrap(table_html: str) -> str:
    """Scrollable container: the table scrolls sideways inside it with its first column pinned."""
    return f'<div class="c-table-wrap" tabindex="0" role="region" aria-label="Table">{table_html}</div>'


def chart_colors() -> list[str]:
    """Series colours for native charts: the accent for the target, greys for the rest."""
    return [T.ACCENT, T.PEER, T.TEXT_FAINT, T.AMBER]
