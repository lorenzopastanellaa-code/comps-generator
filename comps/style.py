"""One colour palette for the Excel output and the web app (hex, no '#').

Colour is used only where it carries meaning:
    INPUT_BLUE   hardcoded input (Excel)               NAVY        table headers
    POSITIVE     target cheaper than peer median /      NEGATIVE    target dearer than peer median /
                 positive growth or margin (font)                   negative growth or margin (font)
    OUTLIER      multiple above its cap or below zero, excluded from statistics (fill)
    NM_GREY      "NM" / "n/a" (grey italic)             STATS_FILL  peer summary rows
    TARGET_FILL  target company row                     GRID        thin row borders
"""

NAVY = "1F3864"
WHITE = "FFFFFF"
BLACK = "000000"
INPUT_BLUE = "0000FF"
POSITIVE = "007A33"
NEGATIVE = "C00000"
OUTLIER = "FFE08A"
NM_GREY = "808080"
NOTE_GREY = "595959"
STATS_FILL = "F2F2F2"
TARGET_FILL = "DDEBF7"
LEVER_FILL = "FFF2CC"
GRID = "D9D9D9"
RULE = "808080"          # top border of the summary block
POSITIVE_FILL = "E2EFDA"   # light green behind a discount to the peer median
NEGATIVE_FILL = "FCE4D6"   # light red behind a premium to the peer median


def css(hex_colour: str) -> str:
    return f"#{hex_colour}"
