"""Alternative peer sets: other ways of choosing from the candidates the screen has already scored.

The automatic list (select.py, D-051/D-052) ranks by one blended score. An analyst sometimes wants to
see the same universe cut differently, e.g. the traditional "same industry, similar size" screen. This
module builds up to two such alternatives from ``selection.candidates``. Nothing here calls a market-data
provider: every input (classification, size, margin, growth, description closeness) is already a column
of the candidate table, so the result is deterministic and instant.

Rules (each is general: no company is named anywhere):
  industry  "Same industry, closest in size": the classic classification-first screen. Companies in the
            target's industry, nearest market cap first; if there are too few, companies of the same
            industry group fill the remaining places (again nearest in size first).
  profile   "Similar margins and growth": financial profile first. Companies ranked by how close their
            EBITDA margin (mostly) and revenue growth are to the target's; business-description
            closeness breaks ties and a minimum business closeness keeps out unrelated companies that
            just happen to have the same margin.
  business  "Closest business description": description similarity only. Not offered by default
            (only with ``max_sets=3``): the description is already the largest part of the automatic
            score, so this view adds no information the automatic list does not use, and its peers'
            EBITDA margins are the furthest from the target's (benchmark/results/step3).

An alternative is offered only when it is usable (at least MIN_PEERS names) and different enough from the
automatic list (at least ``min_different(n)`` of its names are not in the automatic list). Manual
inclusions stay in every set; excluded tickers were never candidates. Curated sets (peers_overrides.yaml)
are a separate mechanism: when one is active it IS the automatic list, and the alternatives are built
from the screened candidates around it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from comps.peers.select import PeerSelection, gap_closeness, match_level, size_closeness

MIN_PEERS = 5          # fewer than this is not a comp set a reader can take a median of
MIN_DIFFERENT_ABS = 3  # ...and at least this many names must be new compared with the automatic list
MIN_DIFFERENT_SHARE = 0.30   # ...or this share of n, whichever is larger (n=10 -> 3, n=15 -> 5)
MARGIN_WEIGHT = 2.0    # profile rule: margin counts twice as much as growth. Margin is the steadier
GROWTH_WEIGHT = 1.0    # measure of the business model; one-year revenue growth is noisy.
BUSINESS_FLOOR = 0.25  # profile rule: business closeness must exceed 0.25, i.e. the description is at least
                       # a quarter of the way from the typical in-scope company to the target's nearest
                       # neighbour (select.business_closeness). Picked on the tune split (step3 report).
RULE_ORDER = ("industry", "profile", "business")   # stable order of the alternatives
DEFAULT_RULES = ("industry", "profile")            # shipped by default (third rule needs max_sets=3)


@dataclass(frozen=True)
class PeerSetOption:
    key: str                  # short url-safe id: "auto", "industry", "profile", "business"
    label: str                # button text, at most 30 characters
    how: str                  # one plain sentence on how the set was built
    tickers: tuple[str, ...]  # in display order
    frame: pd.DataFrame       # the chosen rows of selection.candidates, same columns + ``rule_value``
    value_label: str = ""     # what the ``rule_value`` column means for this option


def min_different(n: int) -> int:
    """How many of the n names must be new, compared with the automatic list, for a set to count as
    a genuine alternative: 3, or 30% of n for larger lists."""
    return max(MIN_DIFFERENT_ABS, math.ceil(MIN_DIFFERENT_SHARE * n))


# --------------------------------------------------------------------------------------------
# Building blocks
# --------------------------------------------------------------------------------------------

def _business_closeness(sel: PeerSelection) -> pd.Series:
    """Business closeness (0-1) recovered from the stored points: pts_business = weight x closeness."""
    w = sel.config.weights.business
    return sel.candidates["pts_business"] / w if w else sel.candidates["pts_business"] * 0.0


def _level(sel: PeerSelection) -> pd.Series:
    """Finest classification level each candidate shares with the target (None / 'adjacent' if none).
    Recomputed from the sector/industry columns, because the 'match' column reads 'Manually added' or
    'Curated' for those rows."""
    return sel.candidates.apply(lambda r: match_level(r, sel.target), axis=1)


def _size_distance(sel: PeerSelection) -> pd.Series:
    """Distance in size, in log terms (2x bigger and 2x smaller are equally far)."""
    return sel.candidates["size_x"].map(lambda x: abs(math.log(x)) if x and x > 0 else math.inf)


def _rank_industry(sel: PeerSelection) -> tuple[pd.Series, str]:
    """Same industry first, then same industry group; inside each, nearest market cap first.
    Returns the rule value (size closeness 0-1; only eligible rows) in rank order."""
    band = sel.band_x
    level = _level(sel)
    size_c = sel.candidates["size_x"].map(lambda x: size_closeness(x, band))
    dist = _size_distance(sel)
    rows = pd.DataFrame({"level": level, "dist": dist, "size_c": size_c, "tk": sel.candidates.index})
    rows = rows[rows["level"].isin(["industry", "industry_group"])]
    # Industry (0) before industry group (1), nearest size first, ticker as the final tie-break.
    rows = rows.assign(tier=rows["level"].map({"industry": 0, "industry_group": 1}))
    rows = rows.sort_values(["tier", "dist", "tk"])
    return pd.Series(rows["size_c"].values, index=rows["tk"].values), "Size closeness (0-1)"


def _rank_profile(sel: PeerSelection, margin_weight: float = MARGIN_WEIGHT,
                  business_floor: float = BUSINESS_FLOOR) -> tuple[pd.Series, str]:
    """Financial profile first: EBITDA-margin and revenue-growth closeness to the target, any sector in
    the pool. Needs the target's margin and the candidate's margin. A missing candidate growth counts as
    no growth closeness, so a company is never helped by missing data."""
    t, cfg = sel.target.screening, sel.config
    if t.ebitda_margin is None or pd.isna(t.ebitda_margin):
        return pd.Series(dtype=float), "Profile fit (0-1)"
    c = sel.candidates
    biz = _business_closeness(sel)
    m = c["ebitda_margin"].map(lambda v: gap_closeness(v, t.ebitda_margin, cfg.margin_tolerance))
    use_growth = t.revenue_growth is not None and not pd.isna(t.revenue_growth)
    g = c["revenue_growth"].map(lambda v: gap_closeness(v, t.revenue_growth, cfg.growth_tolerance)) \
        if use_growth else pd.Series(0.0, index=c.index)
    gw = GROWTH_WEIGHT if use_growth else 0.0
    fit = (margin_weight * m.fillna(0.0) + gw * g.fillna(0.0)) / (margin_weight + gw)
    ok = m.notna() & (biz > business_floor)
    # Rounded to whole percent so that near-identical fits are ordered by business closeness (the
    # tie-break), not by noise in the third decimal.
    rows = pd.DataFrame({"fit": fit.round(2), "biz": biz, "tk": c.index})[ok]
    rows = rows.sort_values(["fit", "biz", "tk"], ascending=[False, False, True])
    return pd.Series(rows["fit"].values, index=rows["tk"].values), "Profile fit (0-1)"


def _rank_business(sel: PeerSelection) -> tuple[pd.Series, str]:
    """Description similarity only (business closeness 0-1); the blended score breaks ties."""
    c = sel.candidates
    biz = _business_closeness(sel)
    rows = pd.DataFrame({"biz": biz, "score": c["score"], "tk": c.index})[biz > 0]
    rows = rows.sort_values(["biz", "score", "tk"], ascending=[False, False, True])
    return pd.Series(rows["biz"].values, index=rows["tk"].values), "Business closeness (0-1)"


RULES = {
    "industry": ("Same industry, closest size", _rank_industry,
                 "Companies in the same industry as the target, nearest market cap first; companies of the "
                 "same industry group fill the list when there are too few."),
    "profile": ("Similar margins and growth", _rank_profile,
                "Companies ranked by how close their EBITDA margin (twice the weight) and revenue growth "
                "are to the target's, from any sector, among those with a business description closer "
                "than the typical company."),
    "business": ("Closest business description", _rank_business,
                 "Companies ranked only by how similar their business description is to the target's."),
}


def _assemble(sel: PeerSelection, n: int, key: str, ranked: pd.Series, value_label: str) -> PeerSetOption:
    """Manual inclusions first (always kept), then the rule's ranking up to n names."""
    label, _, how = RULES[key]
    manual = list(sel.candidates.index[sel.candidates["manual"]])
    rest = [tk for tk in ranked.index if tk not in set(manual)][:max(n - len(manual), 0)]
    tickers = manual + rest
    frame = sel.candidates.loc[tickers].copy()
    if key == "industry":
        value = {tk: ranked.get(tk) for tk in tickers}
        # a manual peer outside the industry has no rank value: show its size closeness instead
        band = sel.band_x
        for tk in tickers:
            if value[tk] is None or pd.isna(value[tk]):
                value[tk] = size_closeness(frame.at[tk, "size_x"], band)
    else:
        value = {tk: ranked.get(tk, math.nan) for tk in tickers}
    frame["rule_value"] = pd.Series(value)
    return PeerSetOption(key, label, how, tuple(tickers), frame, value_label)


# --------------------------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------------------------

def auto_option(selection: PeerSelection, n: int) -> PeerSetOption:
    """The automatic list (what the app and Excel show today), as an option."""
    frame = selection.top(n).copy()
    frame["rule_value"] = frame["score"]
    how = ("The curated peer set from peers_overrides.yaml, plus any manual additions." if selection.curated
           else "Companies ranked by one similarity score: business description, classification, EBITDA "
                "margin, size and growth.")
    return PeerSetOption("auto", "Automatic (similarity score)", how, tuple(frame.index), frame,
                         "Similarity score (0-100)")


def _is_usable(option: PeerSetOption, auto: PeerSetOption, n: int) -> bool:
    new = len(set(option.tickers) - set(auto.tickers))
    return len(option.tickers) >= MIN_PEERS and new >= min_different(n)


def _build(sel: PeerSelection, n: int, key: str) -> PeerSetOption:
    ranked, value_label = RULES[key][1](sel)
    return _assemble(sel, n, key, ranked, value_label)


def build_alternatives(selection: PeerSelection, n: int, max_sets: int = 2) -> list[PeerSetOption]:
    """Up to ``max_sets`` genuinely different, usable alternatives to the automatic list, in a stable
    order (industry, profile, business). With ``max_sets`` of 2 or less only the two shipped rules
    (industry, profile) are considered; ``max_sets=3`` adds 'business'. Never includes 'auto'; empty when
    nothing qualifies."""
    if selection.candidates is None or selection.candidates.empty or max_sets <= 0:
        return []
    auto = auto_option(selection, n)
    out: list[PeerSetOption] = []
    # The third rule is only looked at when more than the default two sets are asked for: it never
    # replaces a missing industry or profile set with a weaker one.
    for key in (DEFAULT_RULES if max_sets <= len(DEFAULT_RULES) else RULE_ORDER):
        opt = _build(selection, n, key)
        if not _is_usable(opt, auto, n):
            continue
        if any(set(opt.tickers) == set(o.tickers) for o in out):
            continue                                   # an identical set is not a second choice
        out.append(opt)
        if len(out) >= max_sets:
            break
    return out


def option_for(selection: PeerSelection, key: str, n: int) -> PeerSetOption:
    """The option with this key; ValueError (listing the valid keys) for an unknown key or one that
    does not qualify for this company. Looks at all rules, whatever ``max_sets`` the app uses."""
    auto = auto_option(selection, n)
    if key == "auto":
        return auto
    # Every rule that is usable for this company, whether or not the app shows it as a button
    # (no de-duplication here: asking for a rule by name should give that rule's set).
    available = {}
    for k in RULE_ORDER:
        opt = _build(selection, n, k)
        if _is_usable(opt, auto, n):
            available[k] = opt
    if key not in available:
        valid = ["auto", *available]
        raise ValueError(f"Unknown or unavailable peer set '{key}' for {selection.target.ticker}; "
                         f"valid keys: {', '.join(valid)}")
    return available[key]
