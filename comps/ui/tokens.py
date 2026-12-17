"""Design tokens: the one place where the app's colours, type and spacing are defined.

Used by the CSS (comps/ui/theme.py), the charts (comps/ui/charts.py) and checked against
.streamlit/config.toml by the tests, so the three can never drift apart.

Look: a calm, warm-neutral dark interface with ONE accent colour. Colour carries meaning only:
    ACCENT              the target company, the primary action, the current step, links
    POSITIVE / NEGATIVE cheaper / dearer than the peer median, up / down (never decoration)
    AMBER               a value shown but left out of the statistics
    greys               everything else (peers, axes, borders, secondary text)
"""

from __future__ import annotations

# --- surfaces (dark, slightly warm, low saturation) ------------------------------------------------
BG = "#101215"              # page
SURFACE = "#191D22"         # cards, tables, sidebar
SURFACE_2 = "#21262D"       # raised / hover / table header
SURFACE_3 = "#2B323B"       # pressed, zebra accent
BORDER = "#353C44"          # 1px hairlines
BORDER_STRONG = "#627489"   # control borders, hover borders

# --- text ------------------------------------------------------------------------------------------
TEXT = "#F2F1EC"            # warm off-white (13.9:1 on BG)
TEXT_MUTED = "#B8C2CE"      # secondary text (7.4:1 on BG)
TEXT_FAINT = "#A0ADBD"      # captions, axis ticks (4.4:1 on BG; never for body text)
INK = "#101215"             # text on an accent fill

# --- the one accent: champagne ---------------------------------------------------------------------
ACCENT = "#DDBE90"          # fills: primary button, current step, target marker (dark text)
ACCENT_HOVER = "#F1D4AA"
ACCENT_PRESSED = "#C2A16A"
ACCENT_TEXT = "#F1D4AA"     # the accent as TEXT or thin lines on dark surfaces (7.9:1 on BG)
ACCENT_SOFT = "rgba(221,190,144,0.16)"     # tinted fills (selected chip, range bars)
ACCENT_LINE = "rgba(221,190,144,0.85)"    # focus rings, bar outlines

# --- meaning-only colours ----------------------------------------------------------------------------
POSITIVE = "#4FB286"        # discount to the peer median / up
NEGATIVE = "#F58A80"        # premium to the peer median / down
AMBER = "#D8A548"           # excluded from the statistics
POSITIVE_SOFT = "rgba(79,178,134,0.14)"
NEGATIVE_SOFT = "rgba(224,104,94,0.14)"
AMBER_SOFT = "rgba(216,165,72,0.16)"
NM = "#A0ADBD"              # "NM" / "n/a"

# --- charts ------------------------------------------------------------------------------------------
PEER = "#8E939B"            # a peer's marker
PEER_SOFT = "rgba(142,147,155,0.30)"
GRIDLINE = "#22262A"
AXIS = "#627489"

# --- type, spacing, shape ------------------------------------------------------------------------------
FONT = "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
FONT_MONO = "'JetBrains Mono', ui-monospace, 'SF Mono', Menlo, Consolas, monospace"
SPACE = 8                   # px grid: every gap and padding is a multiple of this
RADIUS = 12                 # px, cards and tables
RADIUS_SM = 8               # px, controls and chips
MOTION_MS = 220             # default transition; nothing in the interface runs longer than 300ms
EASE = "cubic-bezier(0.22, 1, 0.36, 1)"   # ease-out
