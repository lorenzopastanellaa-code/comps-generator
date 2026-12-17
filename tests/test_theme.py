"""Offline checks for the design system (comps/ui/theme.py, comps/ui/tokens.py): tokens, contrast, motion,
escaping, HTML builders, Streamlit config and assets."""

import re
import struct
from pathlib import Path

import pandas as pd
import pytest

from comps.calc.target_price import BlendLine, LeftOut, TargetPrice
from comps.ui import theme
from comps.ui import tokens as T
from comps.ui.view import summary_dict  # noqa: F401  (the preview card takes this shape)

ROOT = Path(__file__).resolve().parents[1]
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
XSS = '<script>alert("x")</script>'


def _tokens() -> dict[str, str]:
    return {k: v for k, v in vars(T).items() if k.isupper() and isinstance(v, str)}


def _hex_tokens() -> dict[str, str]:
    return {k: v for k, v in _tokens().items() if v.startswith("#")}


def make_tp(valid=True, upside_down=False, weights_custom=False) -> TargetPrice:
    if not valid:
        return TargetPrice("USD", 20.0, None, None, None, (), (LeftOut("pe_ntm", "P/E NTM", "not meaningful"),))
    cur = 30.0 if upside_down else 20.0
    used = (BlendLine("ev_ebitda_ltm", "EV / LTM EBITDA", 0.5, 18.0, 24.0, 30.0, 6),
            BlendLine("pe_ntm", "P/E NTM", 0.5, 20.0, 26.0, 32.0, 5))
    return TargetPrice("USD", cur, 19.0, 25.0, 31.0, used,
                       (LeftOut("ev_revenue_ltm", "EV / LTM Revenue", "only 2 peers in the statistics"),),
                       False, weights_custom)


# ------------------------------------------------------------------------------------------ tokens

def test_colour_tokens_are_hex():
    tokens = _hex_tokens()
    assert len(tokens) >= 20
    assert all(HEX.match(v) for v in tokens.values()), tokens


def test_soft_tokens_are_rgba_tints_of_the_palette():
    for name in ("ACCENT_SOFT", "ACCENT_LINE", "POSITIVE_SOFT", "NEGATIVE_SOFT", "AMBER_SOFT", "PEER_SOFT"):
        assert re.fullmatch(r"rgba\(\d+,\d+,\d+,0?\.\d+\)", getattr(T, name)), name


def test_banner_backgrounds_are_hex_and_dark():
    for c in (theme.OK_BG, theme.CAUTION_BG, theme.POOR_BG):
        assert HEX.match(c)
        assert theme.luminance(c) < theme.luminance(T.SURFACE_3)


def test_surfaces_get_lighter_step_by_step():
    lum = [theme.luminance(c) for c in (T.BG, T.SURFACE, T.SURFACE_2, T.SURFACE_3)]
    assert lum == sorted(lum) and len(set(lum)) == 4


def test_one_accent_family_the_accent_is_champagne_and_status_colours_are_distinct():
    def hue_dominant(c):
        h = c.lstrip("#")
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        return max(("r", r), ("g", g), ("b", b), key=lambda x: x[1])[0]

    for c in (T.ACCENT, T.ACCENT_HOVER, T.ACCENT_PRESSED, T.ACCENT_TEXT):
        assert hue_dominant(c) == "r", c                     # all four are the same champagne family
    assert hue_dominant(T.POSITIVE) == "g" and hue_dominant(T.NEGATIVE) == "r"
    assert len({T.ACCENT, T.POSITIVE, T.NEGATIVE, T.AMBER}) == 4
    # the brand colour is one value: the accent is the only champagne fill in the stylesheet variables
    assert theme._variables().count(f"--c-accent:{T.ACCENT};") == 1


def test_no_gradient_for_brand_colouring():
    """The interface has no gradient: the only linear-gradient is the skeleton shimmer, made of the
    neutral surface tokens (never of the accent or a status colour)."""
    css = theme.css()
    gradients = re.findall(r"linear-gradient\([^;]*;", css)       # up to the end of the declaration
    assert len(gradients) == 1
    assert "--c-surface-2" in gradients[0] and "--c-surface-3" in gradients[0]
    for needle in ("accent", "pos", "neg", "amber"):
        assert f"--c-{needle}" not in gradients[0]
    assert "radial-gradient" not in css and "conic-gradient" not in css
    assert "linear-gradient" not in theme.header("A", "b") and "gradient" not in theme.target_card(make_tp())


def test_css_variables_carry_the_tokens():
    css = theme.css()
    for name, value in (("bg", T.BG), ("surface", T.SURFACE), ("text", T.TEXT), ("accent", T.ACCENT),
                        ("accent-text", T.ACCENT_TEXT), ("pos", T.POSITIVE), ("neg", T.NEGATIVE),
                        ("amber", T.AMBER)):
        assert f"--c-{name}:{value}" in css


def test_every_css_variable_used_is_defined():
    css = theme.css()
    defined = set(re.findall(r"--c-([a-z0-9-]+):", css))
    used = set(re.findall(r"var\(--c-([a-z0-9-]+)\)", css))
    assert used and not (used - defined), used - defined


def test_css_is_one_style_block_safe_for_st_html():
    css = theme.css()
    assert "</style>" not in css and "<" not in css
    assert "__BTN__" not in css and "__PRIMARY__" not in css and "__FIELD__" not in css   # all placeholders filled
    assert css.count("{") == css.count("}")


# ------------------------------------------------------------------------------------------ contrast

def test_contrast_helper_known_values():
    assert theme.contrast("#000000", "#FFFFFF") == pytest.approx(21.0, abs=0.01)
    assert theme.contrast("#777777", "#777777") == pytest.approx(1.0)
    assert theme.contrast("#FFFFFF", "#000000") == theme.contrast("#000000", "#FFFFFF")


# (foreground, background) pairs that the stylesheet really uses; WCAG AA for body text is 4.5
USED_PAIRS = [
    ("TEXT", "BG"), ("TEXT", "SURFACE"), ("TEXT", "SURFACE_2"), ("TEXT", "SURFACE_3"),
    ("TEXT_MUTED", "BG"), ("TEXT_MUTED", "SURFACE"), ("TEXT_MUTED", "SURFACE_2"),
    ("ACCENT_TEXT", "BG"), ("ACCENT_TEXT", "SURFACE"), ("ACCENT_TEXT", "SURFACE_2"),
    ("POSITIVE", "BG"), ("POSITIVE", "SURFACE"), ("POSITIVE", "SURFACE_2"),
    ("NEGATIVE", "BG"), ("NEGATIVE", "SURFACE"), ("NEGATIVE", "SURFACE_2"),
    ("AMBER", "BG"), ("AMBER", "SURFACE"), ("AMBER", "SURFACE_2"),
    ("INK", "TEXT"),                       # ivory search action
    ("INK", "ACCENT"),                      # primary button text and the active step number
]


@pytest.mark.parametrize("fg,bg", USED_PAIRS)
def test_text_pairs_meet_aa(fg, bg):
    ratio = theme.contrast(getattr(T, fg), getattr(T, bg))
    assert ratio >= 4.5, f"{fg} on {bg}: {ratio:.2f}"


@pytest.mark.parametrize("fg", ["TEXT", "TEXT_MUTED"])
@pytest.mark.parametrize("bg", ["OK_BG", "CAUTION_BG", "POOR_BG"])
def test_banner_text_meets_aa(fg, bg):
    assert theme.contrast(getattr(T, fg), getattr(theme, bg)) >= 4.5


@pytest.mark.parametrize("fg,bg", [("POSITIVE", "OK_BG"), ("AMBER", "CAUTION_BG"), ("NEGATIVE", "POOR_BG")])
def test_status_colour_on_its_own_tint_meets_aa(fg, bg):
    assert theme.contrast(getattr(T, fg), getattr(theme, bg)) >= 4.5


def test_accent_text_is_lighter_than_the_accent_fill():
    assert theme.luminance(T.ACCENT_TEXT) > theme.luminance(T.ACCENT)


def test_faint_text_is_for_secondary_use_only_and_still_readable_large():
    # TEXT_FAINT is documented as "never for body text": it must clear the 3:1 bar for large text
    assert theme.contrast(T.TEXT_FAINT, T.BG) >= 3.0
    assert theme.contrast(T.TEXT_FAINT, T.BG) < theme.contrast(T.TEXT_MUTED, T.BG)


# ------------------------------------------------------------------------------------------ motion

def test_reduced_motion_block_switches_animation_and_transition_off():
    css = theme.css()
    assert "@media (prefers-reduced-motion:reduce)" in css
    block = css.split("@media (prefers-reduced-motion:reduce)")[1]
    assert "animation-duration:.01ms !important" in block
    assert "transition-duration:.01ms !important" in block
    assert "scroll-behavior:auto" in block
    assert "animation-iteration-count:1 !important" in block


def test_motion_durations_are_300ms_or_less():
    css = theme.css()
    ms = [int(m) for m in re.findall(r"(?<![\w.])(\d+)ms\b", css) if m != "01"]
    assert ms and max(ms) <= 300, ms
    assert T.MOTION_MS <= 300
    # every duration given in seconds belongs to an endless loading animation, never to a transition
    for decl in re.findall(r"(?:animation|transition)\s*:[^;}]*", css):
        for sec in re.findall(r"(?<![\w.-])(\d+(?:\.\d+)?)s\b", decl):
            assert float(sec) * 1000 <= 300 or "infinite" in decl, decl


def test_script_avoids_counting_and_respects_reduced_motion():
    js = theme.script()
    assert "requestAnimationFrame" not in js and "prefers-reduced-motion: reduce" in js
    assert "data-count" not in js and "data-goto" in js


# ------------------------------------------------------------------------------------------ escaping

def test_every_builder_escapes_user_and_company_text():
    summary = {"ticker": XSS, "name": XSS, "short_name": XSS, "as_of": XSS, "n_peers": 3,
               "median_ev_ebitda": 10.0, "target_ev_ebitda": 12.0, "p25_ev_ebitda": 8.0, "p75_ev_ebitda": 14.0,
               "premium": 0.2, "peers": [{"ticker": XSS, "ev_ebitda": 9.0, "in_stats": True}],
               "target_price": {"currency": XSS, "current": 10.0, "low": 9.0, "mid": 11.0, "high": 13.0,
                                "upside": 0.1}}
    tp = make_tp()
    tp_xss = TargetPrice(XSS, 20.0, 19.0, 25.0, 31.0,
                         (BlendLine("pe_ntm", XSS, 1.0, 19.0, 25.0, 31.0, 5),), (), False, False)
    df = pd.DataFrame({XSS: [XSS, XSS]}, index=[XSS, "Median"])
    outputs = {
        "header": theme.header(XSS, XSS),
        "banner": theme.banner("poor", XSS, XSS),
        "pill": theme.pill(XSS, "accent"),
        "pills": theme.pills([XSS, (XSS, "ok")]),
        "kpi_row": theme.kpi_row([(XSS, XSS, XSS, "pos"), (XSS, theme.Num(1.0, XSS, 1, XSS, XSS), XSS)]),
        "target_card": theme.target_card(tp_xss, ("caution", XSS)),
        "preview_card": theme.preview_card(summary),
        "bank_table_html": theme.bank_table_html(df, stats_rows=["Median"], notes={(XSS, XSS): XSS},
                                                 index_label=XSS),
        "skeleton": theme.skeleton(XSS),
        "footer": theme.footer(XSS),
        "how_it_works": theme.how_it_works([("search", XSS, XSS)]),
        "steps": theme.steps(2, labels=[(XSS, "search", "a"), (XSS, "table", "b"), (XSS, "range", "c")]),
    }
    for name, html in outputs.items():
        assert "<script>" not in html, name
        assert "&lt;script&gt;" in html, name
        assert 'alert("x")' not in html, name           # the quotes are escaped too (safe inside attributes)


def test_table_tooltip_cannot_break_out_of_its_attribute():
    df = pd.DataFrame({"A": ["1"]}, index=["r"])
    html = theme.bank_table_html(df, notes={("r", "A"): '" onmouseover="x'})
    assert 'title="&quot; onmouseover=&quot;x"' in html and ' onmouseover="x' not in html


def test_unknown_level_and_icon_are_rejected():
    with pytest.raises(ValueError):
        theme.banner("nope", "a")
    with pytest.raises(ValueError):
        theme.icon("nope")


# ------------------------------------------------------------------------------------------ builders

def test_banner_structure():
    for level, word in (("ok", "OK"), ("caution", "Caution"), ("poor", "Poor")):
        html = theme.banner(level, "Title", "Body")
        assert f"c-banner cmp-banner is-{level}" in html and html.count(f"is-{level}") == 1
        assert f"({word})" in html                                # the level is also written, not only coloured
        assert 'role="status"' in html and "Title" in html and "Body" in html
    assert "c-banner-b" not in theme.banner("ok", "Title")        # no empty body block


def test_pill_tones():
    assert theme.pill("x") == '<span class="c-pill">x</span>'
    assert "is-caution" in theme.pill("x", "caution")
    row = theme.pills(["a", ("b", "ok")])
    assert row.startswith('<div class="c-pills">') and row.count('<span class="c-pill') == 2 and "is-ok" in row


def test_header_has_one_h1_and_the_subtitle():
    html = theme.header("Global Trading Comps", "Sub line")
    assert html.count("<h1") == 1 and "Global Trading Comps</h1>" in html and "Sub line" in html
    assert "<p" not in theme.header("Only a title")
    assert "data:image/svg+xml;base64," in html and "<svg" not in html      # st.html strips inline svg


def test_mark_uses_only_the_accent_and_text_tokens():
    svg = theme.mark_svg()
    colours = set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', svg))
    assert colours == {T.ACCENT, T.TEXT}


def test_steps_mark_done_current_and_link_to_the_sections():
    html = theme.steps(2, reached=3)
    assert html.count('class="c-step is-done"') == 2          # 1 and 3 were reached
    assert html.count('class="c-step is-active"') == 1 and html.count('aria-current="step"') == 1
    for anchor in ("screen", "build", "value"):
        assert f'href="#{anchor}"' in html and f'data-goto="{anchor}"' in html
    assert "Step 2: " in html and "Screen" in html and "Build" in html and "Value" in html
    # the active step sits at position 2, with a check mark on the completed step before it
    assert html.index("is-done") < html.index("is-active")
    assert html.count("c-ic check") == 1


def test_steps_later_steps_are_not_links_yet():
    html = theme.steps(2, reached=1)                        # reached is raised to the current step
    assert html.count("<a ") == 2 and 'href="#value"' not in html
    assert 'aria-disabled="true"' in html
    first = theme.steps(1)
    assert first.count("<a ") == 1 and first.count('aria-disabled="true"') == 2
    assert theme.steps(3).count("<a ") == 3 and "aria-disabled" not in theme.steps(3)
    assert theme.steps(3).count("c-step-sep is-done") == 2


def test_how_it_works_has_three_cards():
    html = theme.how_it_works()
    assert html.count('class="c-how-i"') == 3
    for title in ("1 · Screen", "2 · Build", "3 · Value"):
        assert title in html


def test_kpi_row_tiles_tone_and_sub_label():
    html = theme.kpi_row([("Market cap", "1,000.0", "USD m"), ("Premium", "5.0%", "to median", "neg"),
                          ("Discount", "(5.0%)", "", "pos")])
    assert len(re.findall(r'class="c-kpi(?: is-\w+)?"', html)) == 3
    assert "c-kpi is-neg" in html and "c-kpi is-pos" in html
    assert html.count('class="c-kpi-s"') == 2                                       # no empty sub line
    assert theme.kpi_row([("L", "1.0x")]).count("c-label") == 1
    assert "is-" not in theme.kpi_row([("L", "1", "s", "bogus")])    # an unknown tone is ignored


def test_num_outputs_data_count_with_the_final_text_inside():
    html = theme.Num(12.3456, "12.3x", 1, "", "x").html()
    assert 'data-count="12.3456"' in html and 'data-dec="1"' in html and 'data-suf="x"' in html
    assert html.endswith(">12.3x</span>") and 'class="c-num"' in html
    assert "data-count" not in theme.Num(float("nan"), "NM").html()
    assert theme.Num(float("inf"), "NM").html() == "NM"
    assert 'data-count="1e+06"' in theme.Num(1_000_000.0, "1,000,000").html()
    row = theme.kpi_row([("Cap", theme.Num(5.0, "5.0", 1), "m")])
    assert 'data-count="5"' in row and ">5.0</span>" in row


def test_bank_table_row_classes_and_tooltips():
    df = pd.DataFrame({"Company": ["Alpha", "Beta", "", "", "Target Co", ""],
                       "EV / EBITDA": ["10.0x", "NM", "11.0x", "10.0x", "12.0x", "9.0%"]},
                      index=["AAA", "BBB", "Max", "Median", "TGT (target)", "Premium / (discount) to median"])
    css = pd.DataFrame("", index=df.index, columns=df.columns)
    css.at["BBB", "EV / EBITDA"] = "color: #808080; font-style: italic"
    css.at["AAA", "EV / EBITDA"] = "background-color: #FFE08A"
    css.at["Premium / (discount) to median", "EV / EBITDA"] = \
        "color: #C00000; background-color: #FFC7CE; font-weight: bold"
    notes = {("AAA", "EV / EBITDA"): "Left out of the statistics: holding structure"}
    html = theme.bank_table_html(df, css=css, stats_rows=["Max", "Median"], notes=notes)
    by_label = {label: cls for cls, label in re.findall(r'<tr class="([^"]+)"><th scope="row">([^<]*)</th>', html)}
    assert by_label["AAA"] == by_label["BBB"] == "peer"
    assert by_label["Max"] == "stats first"                    # the first statistics row opens the block
    assert by_label["Median"] == "stats median"                # and the median is emphasised
    assert by_label["TGT (target)"] == "target"
    assert by_label["Premium / (discount) to median"] == "after"   # rows after the target belong to it
    assert '<td class="nm">NM</td>' in html
    assert '<td class="out" title="Left out of the statistics: holding structure">10.0x</td>' in html
    assert 'class="neg fill"' in html
    assert html.count("title=") == 1                           # only the cell with a note has a tooltip
    assert '<th scope="col" class=txt>Company</th>' in html and '<th scope="col">EV / EBITDA</th>' in html and '<td class="txt">Alpha</td>' in html
    assert html.startswith('<div class="c-table-wrap"') and html.count("<table") == 1


def test_cell_class_maps_meaning_to_classes():
    assert theme.cell_class("") == ""
    assert theme.cell_class("color: #808080; font-style: italic") == "nm"
    assert theme.cell_class("background-color: #FFE08A") == "out"
    assert theme.cell_class("color: #007A33") == "pos" and theme.cell_class("color: #C00000") == "neg"
    assert theme.cell_class("color: #007A33; background-color: #C6EFCE; font-weight: bold") == "pos fill"


def test_skeleton_shows_the_status_line_and_the_requested_rows():
    html = theme.skeleton("Screening peers for ABC…", rows=3)
    assert "Screening peers for ABC…" in html and html.count("c-skel-row") == 3
    assert 'aria-live="polite"' in html


def test_footer_wraps_the_text():
    assert theme.footer("Educational, not investment advice.") == \
        '<p class="c-foot">Educational, not investment advice.</p>'


# ------------------------------------------------------------------------------------------ target card

def test_target_card_shows_price_range_upside_and_the_not_a_forecast_note():
    html = theme.target_card(make_tp())
    assert "Peer-implied price" in html
    assert 'data-count="25"' in html and ">25.00</span>" in html           # the mid price, the headline
    for label, price in (("Low", "19.00"), ("Mid", "25.00"), ("High", "31.00")):
        assert f'<span class="c-label">{label}</span><b>{price}</b>' in html
    assert "+25.0% upside" in html and "c-tp-up is-pos" in html            # 25 / 20 - 1
    assert "vs current price 20.00 USD" in html
    assert "Not a forecast or a recommendation" in html and "Educational, not investment advice" in html
    assert "c-tp-warn" not in html
    assert "current 20.00" in html                                         # the current price is on the bar


def test_target_card_downside_wording_and_sign():
    html = theme.target_card(make_tp(upside_down=True))                    # 25 vs current 30
    assert "-16.7% downside" in html and "c-tp-up is-neg" in html
    assert "upside" not in html.replace("downside", "")


def test_target_card_range_bar_stays_inside_the_track():
    html = theme.target_card(make_tp())
    left = float(re.search(r'c-tp-span" style="left:([\d.]+)%', html).group(1))
    width = float(re.search(r'c-tp-span" style="left:[\d.]+%;width:([\d.]+)%', html).group(1))
    mid = float(re.search(r'c-tp-mid" style="left:([\d.]+)%', html).group(1))
    assert 0 <= left < mid < left + width <= 100


@pytest.mark.parametrize("level", ["caution", "poor"])
def test_target_card_carries_the_comparability_warning_inside_the_card(level):
    html = theme.target_card(make_tp(), (level, "Peers differ in margin."))
    card = html[html.index('<section class="c-tp"'):html.index("</section>")]
    assert f'c-tp-warn is-{level}' in card and "Peers differ in margin." in card
    assert f"Comparability: {level}." in card


def test_target_card_ignores_an_ok_verdict_and_no_warning():
    assert "c-tp-warn" not in theme.target_card(make_tp(), ("ok", "fine"))
    assert "c-tp-warn" not in theme.target_card(make_tp(), None)


def test_target_card_without_a_valid_price_says_nm():
    html = theme.target_card(make_tp(valid=False), ("poor", "Bad peers."))
    assert 'class="c-tp-v">NM<' in html and "No multiple gives a valid price" in html
    assert "c-tp-range" not in html and "data-count" not in html
    assert "Bad peers." in html and "Not a forecast" in html


# ------------------------------------------------------------------------------------------ preview card

SUMMARY = {
    "ticker": "ULVR.L", "name": "Unilever PLC", "short_name": "Unilever", "as_of": "2026-12-14", "currency": "USD",
    "n_peers": 7, "median_ev_ebitda": 12.0, "p25_ev_ebitda": 10.0, "p75_ev_ebitda": 14.0, "target_ev_ebitda": 10.8,
    "premium": -0.1,
    "peers": [{"ticker": "AAA", "ev_ebitda": 11.0, "in_stats": True}, {"ticker": "BBB", "ev_ebitda": 30.0,
                                                                          "in_stats": False},
              {"ticker": "CCC", "ev_ebitda": None, "in_stats": False}],
    "target_price": {"currency": "GBP", "current": 40.0, "low": 38.0, "mid": 44.0, "high": 50.0, "upside": 0.1,
                     "weights": "equal weights: EV / LTM EBITDA 100%"},
    "comparability": "ok",
}


def test_preview_card_renders_a_summary_dict():
    html = theme.preview_card(SUMMARY)
    assert "Unilever PLC" in html and "ULVR.L" in html and "as of 2026-12-14" in html
    assert "12.0x" in html and "10.8x" in html
    assert "10.0% discount to the peer median" in html and "c-prev-s is-pos" in html
    assert "44.00" in html and "GBP" in html and "+10.0% vs current 40.00" in html
    assert html.count('class="c-strip-dot') == 2                           # the NM peer has no dot
    assert 'c-strip-dot is-out' in html                                    # the peer outside the statistics
    assert "c-strip-band" in html and "c-strip-med" in html and "c-strip-tgt" in html
    assert "Educational, not investment advice" in html


def test_preview_card_with_missing_numbers_degrades_to_nm():
    html = theme.preview_card({"ticker": "XX", "name": "X Co", "as_of": "2026-01-01", "peers": [],
                               "median_ev_ebitda": None, "target_ev_ebitda": None, "premium": None,
                               "target_price": {}})
    assert html.count("NM") >= 2 and "c-strip" not in html and "Peer-implied price" not in html


def test_preview_card_matches_the_real_summary_dict_keys():
    """The card reads exactly the keys that summary_dict writes (guards against a rename on one side)."""
    import inspect

    src = inspect.getsource(theme.preview_card)
    keys = set(re.findall(r's\.get\("(\w+)"', src)) | set(re.findall(r'tp\.get\("(\w+)"', src))
    written = inspect.getsource(summary_dict)
    for key in keys:
        assert f'"{key}"' in written, key


# ------------------------------------------------------------------------------------------ misc

def test_page_config_points_to_an_existing_icon():
    cfg = theme.page_config()
    assert cfg["page_title"] == "Global Trading Comps" and Path(cfg["page_icon"]).is_file()


def test_chart_colors_start_with_the_accent():
    cols = theme.chart_colors()
    assert cols[0] == T.ACCENT and all(HEX.match(c) for c in cols)


def test_streamlit_config_matches_tokens():
    cfg = (ROOT / ".streamlit" / "config.toml").read_text()

    def value(key):
        return re.search(rf'^{key}\s*=\s*"([^"]+)"', cfg, re.M).group(1).upper()

    assert value("primaryColor") == T.ACCENT.upper()
    assert value("backgroundColor") == T.BG.upper()
    assert value("secondaryBackgroundColor") == T.SURFACE.upper()
    assert value("textColor") == T.TEXT.upper()
    assert value("linkColor") == T.ACCENT_TEXT.upper()
    assert value("borderColor") == T.BORDER.upper()
    assert value("greenColor") == T.POSITIVE.upper() and value("redColor") == T.NEGATIVE.upper()
    assert value("yellowColor") == T.AMBER.upper()
    assert 'base = "dark"' in cfg


@pytest.mark.parametrize("name", ["icon.svg", "icon-mark.svg", "wordmark.svg", "favicon-32.png",
                                  "apple-icon-180.png", "icon-512.png"])
def test_assets_exist(name):
    path = ROOT / "assets" / name
    assert path.is_file() and path.stat().st_size > 200


def test_png_sizes():
    def size(name):
        with open(ROOT / "assets" / name, "rb") as f:
            head = f.read(24)
        return struct.unpack(">II", head[16:24])

    assert size("favicon-32.png") == (32, 32)
    assert size("apple-icon-180.png") == (180, 180)
    assert size("icon-512.png") == (512, 512)
