"""Offline checks for the design system (comps/ui/theme.py): tokens, contrast, escaping, assets."""

import re
from pathlib import Path

import pytest

from comps.ui import theme

ROOT = Path(__file__).resolve().parents[1]
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
XSS = '<script>alert("x")</script>'


def _colour_tokens() -> dict[str, str]:
    return {k: v for k, v in vars(theme).items() if k.isupper() and isinstance(v, str) and v.startswith("#")}


def test_tokens_are_hex():
    tokens = _colour_tokens()
    assert len(tokens) > 20
    assert all(HEX.match(v) for v in tokens.values()), tokens


def test_palettes_have_three_valid_stops():
    assert theme.ACTIVE_PALETTE in theme.PALETTES and list(theme.PALETTES)[0] == theme.ACTIVE_PALETTE
    for name, stops in theme.PALETTES.items():
        assert len(stops) == 3 and len(set(stops)) == 3, name
        assert all(HEX.match(c) for c in stops), name


def test_contrast_helper_known_values():
    assert theme.contrast("#000000", "#FFFFFF") == pytest.approx(21.0, abs=0.01)
    assert theme.contrast("#777777", "#777777") == pytest.approx(1.0)


# (foreground, background, minimum ratio): WCAG AA is 4.5 for body text
TEXT_ON_SURFACE = [
    ("TEXT", "BG"), ("TEXT", "SURFACE"), ("TEXT", "SURFACE_2"), ("TEXT", "TABLE_BG"), ("TEXT", "TABLE_HEAD_BG"),
    ("TEXT", "TABLE_STATS_BG"), ("TEXT", "TABLE_TARGET_BG"), ("TEXT", "TABLE_OUTLIER_BG"),
    ("TEXT_MUTED", "BG"), ("TEXT_MUTED", "SURFACE"), ("TEXT_MUTED", "SURFACE_2"), ("TEXT_MUTED", "TABLE_BG"),
    ("TEXT_MUTED", "TABLE_STATS_BG"),
    ("TEXT_FAINT", "BG"), ("TEXT_FAINT", "SURFACE"), ("TEXT_FAINT", "TABLE_BG"), ("TEXT_FAINT", "TABLE_STATS_BG"),
    ("OK", "BG"), ("OK", "OK_BG"), ("OK", "TABLE_BG"), ("OK", "TABLE_TARGET_BG"), ("OK", "TABLE_POS_BG"),
    ("CAUTION", "BG"), ("CAUTION", "CAUTION_BG"), ("POOR", "BG"), ("POOR", "POOR_BG"), ("POOR", "TABLE_BG"),
    ("POOR", "TABLE_NEG_BG"), ("INFO", "BG"), ("INFO", "INFO_BG"),
    ("TEXT", "OK_BG"), ("TEXT", "CAUTION_BG"), ("TEXT", "POOR_BG"), ("TEXT", "INFO_BG"),
]


@pytest.mark.parametrize("fg,bg", TEXT_ON_SURFACE)
def test_text_pairs_meet_aa(fg, bg):
    ratio = theme.contrast(getattr(theme, fg), getattr(theme, bg))
    assert ratio >= 4.5, f"{fg} on {bg}: {ratio:.2f}"


@pytest.mark.parametrize("name", list(theme.PALETTES))
def test_gradient_stops_work_with_ink_and_as_text(name):
    for stop in theme.PALETTES[name]:
        assert theme.contrast(theme.INK, stop) >= 4.5, (name, stop, "dark ink on the primary button")
        assert theme.contrast(stop, theme.BG) >= 4.5, (name, stop, "gradient hero word on the page")


def test_streamlit_config_matches_tokens():
    cfg = (ROOT / ".streamlit" / "config.toml").read_text()

    def value(key):
        return re.search(rf'^{key}\s*=\s*"([^"]+)"', cfg, re.M).group(1).upper()

    assert value("backgroundColor") == theme.BG
    assert value("secondaryBackgroundColor") == theme.SURFACE
    assert value("textColor") == theme.TEXT
    assert value("primaryColor") in [c.upper() for c in theme.PALETTES["aurora"]]


def test_helpers_escape_user_text():
    outputs = [
        theme.hero(XSS, accent=XSS, subtitle=XSS, eyebrow=XSS),
        theme.kpi_row([(XSS, XSS, XSS)]),
        theme.banner("poor", XSS, XSS),
        theme.steps(2, [XSS, XSS, XSS]),
        theme.pill(XSS, "accent"),
        theme.pills([XSS, (XSS, "ok")]),
        theme.gradient_text(XSS),
    ]
    for html in outputs:
        assert "<script>" not in html and "&lt;script&gt;" in html


def test_helpers_structure():
    assert theme.banner("ok", "a").count("is-ok") == 1
    with pytest.raises(ValueError):
        theme.banner("nope", "a")
    html = theme.steps(2)
    assert html.count('class="cmp-step ') == 3 and 'aria-current="step"' in html
    assert theme.kpi_row([("L", "1.0x")]).count("cmp-kpi-l") == 1
    assert theme.pill("x", "caution").endswith("</span>") and "is-caution" in theme.pill("x", "caution")
    assert "</style>" not in theme.css() and "<" not in theme.css()   # st.html's style-only path needs this


def test_banner_body_keeps_line_breaks():
    assert "white-space:pre-line" in theme.css().split(".cmp-banner-b{")[1].split("}")[0]


def test_restyle_maps_light_palette_to_dark():
    out = theme.restyle("background-color: #FFE08A")
    assert theme.TABLE_OUTLIER_BG in out and "#FFE08A" not in out
    assert theme.restyle("color: #808080; font-style: italic").startswith(f"color: {theme.TEXT_FAINT}")


def test_bank_table_html():
    import pandas as pd

    df = pd.DataFrame({"Company": [XSS, ""], "EV/EBITDA": ["NM", "5.0x"]}, index=["A", "Median"])
    html = theme.bank_table_html(df, stats_rows=["Median"])
    assert 'class="bank"' in html and "&lt;script&gt;" in html and "<script>" not in html


@pytest.mark.parametrize("name", ["icon.svg", "icon-mark.svg", "wordmark.svg", "favicon-32.png",
                                  "apple-icon-180.png", "icon-512.png"])
def test_assets_exist(name):
    path = ROOT / "assets" / name
    assert path.is_file() and path.stat().st_size > 200


def test_png_sizes():
    import struct

    def size(name):
        with open(ROOT / "assets" / name, "rb") as f:
            head = f.read(24)
        return struct.unpack(">II", head[16:24])

    assert size("favicon-32.png") == (32, 32)
    assert size("apple-icon-180.png") == (180, 180)
    assert size("icon-512.png") == (512, 512)
