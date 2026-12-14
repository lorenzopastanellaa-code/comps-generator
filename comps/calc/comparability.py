"""Comparability check: is this peer set a poor fit for the target, and why?

A pure function (no network) that turns a finished comps table (``assess_comps``) or a bare screening
table (``assess_screen``) into ONE verdict with reasons, so the app, the CLI and the Excel file can show
one banner instead of several scattered warnings.

Two kinds of evidence, treated differently on purpose:

  * FUNDAMENTALS gap (EBITDA margin, revenue growth): direct evidence that the peers are a different
    kind of business. A 25-point margin difference means the cost structure or the pricing power is
    not the same, whatever the multiples say.
  * VALUATION gap (the target's multiples vs the peer medians, and the implied-price check of D-046):
    only indirect evidence. A company can deserve a premium to its true peers, and companies often
    trade far from the peers they name themselves. A premium alone proves nothing about the peer set.

Rule (thresholds in ``ComparabilityConfig``, calibrated in benchmark/results/step3/comparability.md):

    "poor"     fundamentals gap AND valuation gap   (two independent lines of evidence agree), or
               an extreme valuation gap on its own (the target trades at 3x the peer median or more:
               no premium is plausible at that distance, so the peers are the likelier explanation)
    "caution"  exactly one line of evidence: a fundamentals gap alone (a margin gap and a growth gap
               together included, in a finished comps table), or a valuation gap alone,
               or too little data to judge (said explicitly, never passed silently as "ok")
    "ok"       nothing flagged, and enough data to have looked

One exception, on screening data only (``assess_screen``, no valuation exists yet): a margin gap AND a
growth gap together count as "poor", because there is nothing else to confirm or contradict them. In a
finished comps table (``assess_comps``) the same pair without a valuation-side gap stays "caution"
(growth alone is a noisy measure; decision D-058).

Financial targets (banks, insurers, brokers): enterprise value is not meaningful for them (deposits and
policy liabilities are operating items, not financing), so the valuation finding uses the equity
multiples only (P/E NTM, or P/E LTM when NTM is not measurable) and its text says so. See
``_is_financial`` for how such a target is recognised. The implied-price finding is NOT changed: it
stays flagged exactly when the D-046 sanity check is, and only gains a plain sentence of explanation.

Two STRUCTURAL findings sit beside those lines of evidence (D-065, D-068). They never make a set
"poor" on their own, but a set with one of them is never "ok":

  * OWNERSHIP: a peer that is not an independent company (a listed subsidiary, parent or holding
    company of the target or of another peer, or a holding structure whose enterprise value is not
    comparable). Such a peer is not a second opinion on value.
  * PEER MIX: at least 30% of the peers are a different kind of business from the target: a different
    sector, or a different industry together with an EBITDA margin at least 15 points away (two signals,
    because the provider's industries are narrow: a machinery maker's peers sit in several of them
    and are still fair peers when their margins are alike).

The check never raises on odd numbers: a zero, negative, missing, NaN or infinite input leaves that
metric unmeasured, and a peer-implied share price at or below zero is reported as an extreme gap.

A metric that cannot be measured (NM multiple, bank with no EBITDA, missing estimate) is absent from
the findings: it is neither "ok" nor a problem, and the check says what it could not look at.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from comps.calc.multiples import CompsResult
from comps.peers.ownership import Party, ownership_link

OK, CAUTION, POOR = "ok", "caution", "poor"
_RANK = {OK: 0, CAUTION: 1, POOR: 2}

# The three headline multiples the benchmark also uses: EV/EBITDA and EV/Revenue for operating
# businesses, P/E for banks and insurers (where EBITDA means nothing).
HEADLINE_MULTIPLES = (("ev_ebitda_ltm", "EV/EBITDA LTM"),
                      ("ev_revenue_ltm", "EV/Revenue LTM"),
                      ("pe_ntm", "P/E NTM"))

# Equity multiples, used instead of the headline set for a financial target (P/E LTM only as fallback).
_EQUITY_MULTIPLES = (("pe_ntm", "P/E NTM"), ("pe_ltm", "P/E LTM"))

# Industry words that mark a balance-sheet financial, where EV means nothing. Payment networks,
# exchanges and asset managers are NOT listed on purpose: they have a normal EBITDA and EV works.
_FINANCIAL_INDUSTRY_WORDS = ("bank", "insurance", "insurer", "capital markets", "mortgage", "thrift")
_FINANCIAL_SECTORS = ("financial services", "financials", "financial")

# Findings about the make-up of the peer set itself (not a gap between target and peers).
STRUCTURAL = ("ownership", "peer_mix")

_EPS = 1e-9  # so that a gap exactly at a threshold counts as reaching it despite float rounding


# ============================================================================================
# Configuration and result types
# ============================================================================================

@dataclass(frozen=True)
class ComparabilityConfig:
    # EBITDA margin: flag when target and peer median differ by this many percentage points.
    # 15 points: inside one industry, peers' margins routinely differ by 10 points or so, so 15 is
    # beyond normal dispersion (the peer screen itself scores a candidate at zero at 20 points).
    margin_gap_pts: float = 15.0
    # Revenue growth: flag at this many percentage points (the peer screen's zero-score tolerance).
    # Wider than margin because growth is noisy (acquisitions, disposals, spin-offs), so a small gap says little.
    growth_gap_pts: float = 20.0
    # Valuation: flag when the target's multiple is this many times the peer median, or its inverse.
    # 2.0 = "twice as expensive / half as expensive": a gap that fundamentals rarely explain.
    # (The implied-price check keeps D-046's own threshold, result.config.sanity_threshold.)
    valuation_ratio: float = 2.0
    # Extreme valuation: this far from the median the peers, not a premium, are the likelier explanation.
    valuation_ratio_extreme: float = 3.0
    # A median needs at least this many peers with data behind it, otherwise the metric is left out.
    min_obs: int = 3
    # Fewer peers than this in the set: say so, a median of two companies is not a benchmark.
    min_peers: int = 3
    # Peer mix: flag when at least this share of the peers is a different kind of business from the
    # target (different sector, or different industry AND a margin gap of margin_gap_pts or more).
    # 30% = 3 peers in a list of 10: one or two outsiders are normal for a large company with few true
    # peers, three or more move the median (calibrated on the 32 benchmark sets, D-068).
    mix_share: float = 0.30


@dataclass(frozen=True)
class Finding:
    """One measured comparison between the target and the peer median.

    gap units: multiples -> log ratio ln(target / peer median) (0 = at the median, +0.69 = twice);
    margin and growth -> percentage points (target minus peer median); implied price -> fraction,
    peer-implied price / market price - 1 (the same number as the D-046 sanity check).
    """
    key: str            # "valuation" | "implied_price" | "margin" | "growth" | "peer_count" | "evidence"
                        # | "ownership" | "peer_mix" (the two structural findings; gap = number of peers)
    label: str
    target: float | None
    peers: float | None
    gap: float | None
    severity: str       # "ok" | "caution" | "poor"
    text: str           # one plain sentence


_DEFAULT_ACTION = ("Check that the peers share the target's business model, margins and growth before "
                   "relying on the valuation range.")


@dataclass(frozen=True)
class ComparabilityCheck:
    level: str                                  # "ok" | "caution" | "poor"
    findings: tuple[Finding, ...]
    unmeasured: tuple[str, ...] = ()            # what could not be looked at (NM, missing data)
    alternatives: tuple[str, ...] = ()          # labels of other peer sets the caller offers (never hard-coded)

    @property
    def triggered(self) -> bool:
        return self.level != OK

    @property
    def reasons(self) -> tuple[Finding, ...]:
        """The findings that are not fine, worst first."""
        return tuple(sorted((f for f in self.findings if f.severity != OK),
                            key=lambda f: -_RANK[f.severity]))

    @property
    def notes(self) -> tuple[str, ...]:
        """Information that is not a warning: a structural finding below its threshold that still
        names peers (one outsider in a list of ten). Shown with the verdict, also when it is "ok"."""
        return tuple(f.text for f in self.findings
                     if f.key in STRUCTURAL and f.severity == OK and f.gap)

    @property
    def headline(self) -> str:
        if self.level == OK:
            return "The peer set looks comparable to the target on the measures checked."
        gaps = [f for f in self.reasons if f.key in ("margin", "growth")]
        vals = [f for f in self.reasons if f.key in ("valuation", "implied_price")]
        thin = [f for f in self.reasons if f.key in ("peer_count", "evidence")]
        struct = {f.key for f in self.reasons if f.key in STRUCTURAL}
        if self.level == POOR:
            if gaps and vals:
                return ("The peers look like a poor fit: they differ from the target in profitability or "
                        "growth and the target trades far from them.")
            if gaps:
                return "The peers look like a poor fit: they differ from the target in both margin and growth."
            return "The peers look like a poor fit: the target trades at a very different multiple from them."
        if struct and not (gaps or vals):
            if struct == {"ownership"}:
                return ("Some peers are not independent companies, so they are not separate observations "
                        "of how the market values this kind of business.")
            if struct == {"peer_mix"}:
                return "The peer set mixes different kinds of business."
            return ("The peer set mixes different kinds of business and includes companies that are not "
                    "independent.")
        if thin and not (gaps or vals):
            return "Too little data to judge whether the peer set is comparable."
        if gaps and not vals:
            return "The peers differ from the target in profitability or growth."
        if vals and not gaps:
            return ("The target trades well away from the peer median. This can be a deserved premium or "
                    "discount, so check the peers before concluding.")
        return "The peer set may not be fully comparable."

    def message(self, alternatives: tuple[str, ...] | None = None) -> str:
        """Banner text: headline, the findings behind it, and what to do next.

        ``alternatives`` are labels of other peer sets the caller can offer (e.g. "Closest by business
        description"); default: the ones passed to ``assess_comps``. They are named only when given;
        this module knows no peer-set names.
        """
        alternatives = self.alternatives if alternatives is None else tuple(alternatives)
        if self.level == OK:
            return "\n".join([self.headline] + [f"- Note: {n}." for n in self.notes])
        lines = [self.headline]
        lines += [f"- {f.text}" for f in self.reasons]
        lines += [f"- Note: {n}." for n in self.notes]
        if self.unmeasured:
            lines.append("- Not measurable: " + "; ".join(self.unmeasured) + ".")
        lines.append(_DEFAULT_ACTION)
        if alternatives:
            lines.append("Other peer sets are available: " + ", ".join(alternatives) + ".")
        return "\n".join(lines)


# ============================================================================================
# Small helpers
# ============================================================================================

def _num(v) -> float | None:
    """A finite float, or None for None / NaN / inf / non-numbers."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _median(values, min_obs: int) -> float | None:
    """Median of the usable values, or None when fewer than ``min_obs`` are usable."""
    vals = [v for v in (_num(x) for x in values) if v is not None]
    return float(np.median(vals)) if len(vals) >= min_obs else None


def _pct(v: float) -> str:
    return f"{v:.0%}"


def _points_text(label: str, t: float, p: float, gap_pts: float) -> str:
    direction = "higher" if gap_pts > 0 else "lower"
    n = round(abs(gap_pts))
    return f"{label} {_pct(t)} vs peer median {_pct(p)}: {n} point{'' if n == 1 else 's'} {direction}"


def _gap_finding(key: str, label: str, t: float | None, p: float | None, threshold_pts: float) -> Finding | None:
    """Margin / growth finding in percentage points; None when either side cannot be measured."""
    if t is None or p is None:
        return None
    gap = (t - p) * 100.0
    flagged = round(abs(gap), 9) >= threshold_pts - _EPS
    return Finding(key, label, t, p, gap, CAUTION if flagged else OK, _points_text(label, t, p, gap))


def _ratio_text(lr: float) -> str:
    """The gap as a multiple of the peer median: 2.5x the median is a premium, 0.4x a discount."""
    ratio = math.exp(max(min(lr, 700.0), -700.0))   # clamp: a huge log ratio must not overflow
    if abs(lr) < 0.05:
        return "in line with the peer median"
    return f"{ratio:.1f}x the peer median" + (" (a discount)" if lr < 0 else "")


_FIN_NOTE = " (financial company: enterprise value is not meaningful, so only P/E is used)"


def is_financial(result: CompsResult) -> bool:
    """Public form of the financial-target test, so the peer-implied target price uses exactly the
    same rule as this check (P/E only for a bank or insurer). False when there is no target."""
    return result.target is not None and _is_financial(result)


def _is_financial(result: CompsResult) -> bool:
    """Is the target a bank, insurer or broker, where enterprise value does not mean anything?

    Signal 1 (preferred): the provider's sector and industry already on the target. The sector must be a
    financial one AND the industry a balance-sheet kind (bank, insurance, capital markets, mortgage);
    payment networks, exchanges and asset managers share the sector but have an ordinary EBITDA, so
    they keep the EV multiples.
    Signal 2 (only when the target has no sector at all): the target has no EBITDA AND most peers have
    none either, which is what a bank looks like in this data. A loss-making operating company does NOT
    match: it still reports an EBITDA (negative), it is just not meaningful as a multiple, and
    EV/Revenue is exactly what people use for it.
    """
    t = result.target.company
    sector = (getattr(t, "sector", None) or "").strip().lower()
    industry = (getattr(t, "industry", None) or "").strip().lower()
    if sector:
        return sector in _FINANCIAL_SECTORS and any(w in industry for w in _FINANCIAL_INDUSTRY_WORDS)
    if _num(t.ebitda_ltm) is not None or not result.peers:
        return False
    without = sum(_num(p.company.ebitda_ltm) is None for p in result.peers)
    return without * 2 > len(result.peers)


def _valuation_finding(pairs: list[tuple[str, float, float, float]], cfg: ComparabilityConfig,
                       note: str = "") -> Finding | None:
    """One valuation finding from (label, target multiple, peer median, log ratio) triples.

    The central gap is the MEDIAN log ratio across the measurable headline multiples, the same idea as
    the D-046 sanity check: one odd multiple (a P/E distorted by a tax item) cannot drive the verdict.
    The finding quotes the multiple whose own gap is closest to that median.
    """
    if not pairs:
        return None
    lrs = [p[3] for p in pairs]
    central = float(np.median(lrs))
    label, t, med, _ = min(pairs, key=lambda p: abs(p[3] - central))
    mag = abs(central)
    if mag >= math.log(cfg.valuation_ratio_extreme) - _EPS:
        sev = POOR
    elif mag >= math.log(cfg.valuation_ratio) - _EPS:
        sev = CAUTION
    else:
        sev = OK
    n = len(pairs)
    if n == 1:
        text = f"{label} {t:.1f}x vs peer median {med:.1f}x: {_ratio_text(central)}{note}"
    else:
        text = (f"Median of {n} multiples: {_ratio_text(central)} "
                f"(e.g. {label} {t:.1f}x vs peer median {med:.1f}x){note}")
    return Finding("valuation", "Valuation vs peers", t, med, central, sev, text)


def _implied_finding(result: CompsResult, cfg: ComparabilityConfig, financial: bool = False) -> Finding | None:
    """The existing D-046 implied-price gap, folded in as one finding (not a second banner)."""
    try:
        s = result.sanity
    except (TypeError, ValueError, ZeroDivisionError, AttributeError):
        return None
    central, market, gap = _num(s.central_price), _num(s.market_price), _num(s.gap)
    if gap is None or central is None or market is None or not market > 0:
        return None
    ratio = central / market
    # Flagged exactly when the D-046 check is (|gap| > result.config.sanity_threshold, 50% by default),
    # so this banner and the Excel live banner can never disagree about the same number. This also
    # holds for a financial target: the severity is never changed by the company type.
    # "Extreme" (poor) is only used far beyond that line: an implied price at least 3x away from the
    # market price in either direction (+200% or -67%), which D-046 would also flag.
    # An implied price at or below zero (net debt larger than the peer-implied enterprise value) is by
    # definition more than 3x below the market price, so it counts as extreme; no logarithm of a
    # non-positive number is ever taken.
    extreme = (ratio <= 0 or ratio >= cfg.valuation_ratio_extreme - _EPS
               or ratio <= 1.0 / cfg.valuation_ratio_extreme + _EPS)
    if s.triggered and extreme:
        sev = POOR
    elif s.triggered:
        sev = CAUTION
    else:
        sev = OK
    if ratio <= 0:
        text = (f"The peer multiples imply an equity value at or below zero (peer-implied share price "
                f"{central:,.2f} vs market price {market:,.2f}): net debt exceeds the peer-implied "
                f"enterprise value")
    else:
        direction = "above" if gap > 0 else "below"
        text = (f"Peer-implied share price {central:,.2f} vs market price {market:,.2f}: "
                f"{abs(gap):.0%} {direction} the market")
    if financial and sev != OK:
        text += (". For a bank or insurer this price is the median across all implied multiples, including "
                 "enterprise-value multiples that mean little for it, so read the P/E-implied value instead")
        for key, label in _EQUITY_MULTIPLES:
            iv = result.implied.get(key)
            mid = getattr(iv, "mid", None) if iv is not None else None
            pe_price = _num(getattr(mid, "share_price_local", None)) if mid is not None else None
            if pe_price is not None:
                text += f" ({label}-implied: {pe_price:,.2f})"
                break
    return Finding("implied_price", "Implied share price vs market", market, central, gap, sev, text)


def _party(c) -> Party:
    """A company of the comps table in the form the ownership rules need: name, country, closely held
    share and the parent the provider names. Revenue and EBITDA are deliberately NOT passed: the
    "same consolidated business" test has already been applied when the multiples were built, with
    the extra condition that the holding company carries the minorities (``CompanyComps.holding``),
    and repeating it here without that condition could disagree with the table."""
    return Party(c.ticker, getattr(c, "name", None), getattr(c, "country", None),
                 getattr(c, "insiders_held", None), getattr(c, "parent_name", None))


def _related_finding(items: list[str]) -> Finding | None:
    if not items:
        return None
    n = len(items)
    text = ("Not independent: " + "; ".join(items) + ". A peer should be a separate company, otherwise "
            "the same business is counted twice")
    return Finding("ownership", "Independence of the peers", None, None, float(n), CAUTION, text)


def _ownership_finding(result: CompsResult, related: dict[str, str] | None) -> Finding | None:
    """Peers that are not independent observations (D-065), from three sources:

      * ``related``: links the peer screen found and the user overrode by adding the company by hand;
      * the same general rules applied to the table itself (parent named by the provider, shared
        name with a closely held company in another country), target vs each peer and peer vs peer;
      * holding structures recognised when the multiples were built, including a holding company
        that reports the same revenue as another company in the table (their EV multiples are
        already left out of the statistics; the banner says so, so nobody wonders about the dagger).
    """
    related = related or {}
    target = _party(result.target.company)
    items, linked = [], set()
    for p in result.peers:
        reason = related.get(p.ticker) or ownership_link(_party(p.company), target)
        if reason:
            items.append(f"{p.ticker} ({reason})")
            linked.add(p.ticker)
        elif p.holding:
            items.append(f"{p.ticker} ({p.holding}; its EV multiples are left out of the statistics)")
            linked.add(p.ticker)
    parties = [_party(p.company) for p in result.peers]
    for i, a in enumerate(parties):
        for b in parties[i + 1:]:
            if ownership_link(a, b):
                items.append(f"{a.ticker} and {b.ticker} (one is the parent or holding company of the other)")
    if result.target.holding:
        items.append(f"the target itself ({result.target.holding}; enterprise-value multiples are not "
                     f"comparable for it)")
    return _related_finding(items)


def _norm(v) -> str:
    return (v or "").strip().lower()


def _mix_finding(result: CompsResult, cfg: ComparabilityConfig) -> Finding | None:
    """How many peers are a different kind of business from the target (D-068).

    A peer counts as different when the provider puts it in another SECTOR, or in another INDUSTRY and
    its EBITDA margin is at least ``margin_gap_pts`` away from the target's. Industry alone is not used:
    the provider's industries are narrow, so a diversified machinery maker has nine of ten peers in
    another industry and they are still the right peers. Industry plus a clearly different margin is
    two independent signals that the business model differs (a mass-market retailer among luxury houses).
    None when the target has no sector or fewer than ``min_peers`` peers have one (nothing to judge).
    """
    t = result.target.company
    t_sector, t_industry = _norm(getattr(t, "sector", None)), _norm(getattr(t, "industry", None))
    if not t_sector:
        return None

    def margin(c):
        if c.revenue_ltm is None or c.ebitda_ltm is None or not c.revenue_ltm > 0:
            return None
        return _num(c.ebitda_ltm / c.revenue_ltm)

    t_margin = margin(t)
    classified, different = 0, []
    for p in result.peers:
        c = p.company
        sector, industry = getattr(c, "sector", None), getattr(c, "industry", None)
        if not _norm(sector):
            continue
        classified += 1
        if _norm(sector) != t_sector:
            different.append(f"{c.ticker} ({sector})")
            continue
        m = margin(c)
        if (t_industry and _norm(industry) and _norm(industry) != t_industry and m is not None
                and t_margin is not None and abs(m - t_margin) * 100.0 >= cfg.margin_gap_pts - _EPS):
            different.append(f"{c.ticker} ({industry}, EBITDA margin {_pct(m)} vs {_pct(t_margin)})")
    if classified < cfg.min_peers:
        return None
    n = len(different)
    own = getattr(t, "industry", None) or getattr(t, "sector", None)
    if n == 0:
        return Finding("peer_mix", "Peer mix", None, None, 0.0, OK,
                       f"All {classified} peers are the same kind of business as the target ({own})")
    shown = ", ".join(different[:6]) + (f" and {n - 6} more" if n > 6 else "")
    flagged = n / classified >= cfg.mix_share - _EPS
    text = (f"{n} of {classified} peers {'is' if n == 1 else 'are'} a different kind of business from the "
            f"target ({own}): {shown}")
    return Finding("peer_mix", "Peer mix", float(classified), float(n), float(n),
                   CAUTION if flagged else OK, text)


def _combine(margin: Finding | None, growth: Finding | None, valuation: Finding | None,
             implied: Finding | None, n_measured: int, min_lines: int, peer_note: Finding | None,
             screen: bool = False) -> str:
    """Level from the lines of evidence (see module docstring).

    ``screen`` = screening data only, no valuation exists yet. Then two independent fundamentals gaps
    (margin AND growth) together count as "poor"; in a finished comps table they stay "caution"
    unless the valuation confirms them, because growth alone is a noisy measure.
    """
    fund = [f for f in (margin, growth) if f and f.severity != OK]
    val = [f for f in (valuation, implied) if f and f.severity != OK]
    extreme = any(f.severity == POOR for f in val)
    if extreme or (fund and val) or (screen and len(fund) == 2):
        level = POOR
    elif fund or val:
        level = CAUTION
    else:
        level = OK
    # Too little evidence or too few peers: never "ok" (the checks that ran found nothing, but they
    # could not run properly). Does not lower a worse level.
    if level == OK and (n_measured < min_lines or peer_note is not None):
        level = CAUTION
    return level


def _finish(findings: list[Finding | None], unmeasured: list[str], level_args: dict,
            alternatives: tuple[str, ...] = ()) -> ComparabilityCheck:
    found = [f for f in findings if f is not None]
    level = _combine(**level_args)
    # A structural finding (a peer that is not independent, a mixed peer set) never makes the set
    # "poor" on its own, but the set cannot be called "ok" either.
    if level == OK and any(f.key in STRUCTURAL and f.severity != OK for f in found):
        level = CAUTION
    # If the only reason for "caution" is thin data, say so as a finding.
    if level == CAUTION and not any(f.severity != OK for f in found):
        n, need = level_args["n_measured"], level_args["min_lines"]
        text = (f"Only {n} of the checks could be measured ({'; '.join(unmeasured)}), so the comparison "
                f"rests on too little evidence." if n < need else "The peer set is too small to be a reliable benchmark.")
        found.append(Finding("evidence", "Evidence", None, None, None, CAUTION, text))
    return ComparabilityCheck(level, tuple(found), tuple(unmeasured), tuple(alternatives))


# ============================================================================================
# Public API
# ============================================================================================

def assess_comps(result: CompsResult, config: ComparabilityConfig | None = None,
                 alternatives: tuple[str, ...] = (), related: dict[str, str] | None = None) -> ComparabilityCheck:
    """Comparability of the peers in a finished comps table.

    Lines of evidence: valuation (headline multiples vs peer medians, plus the D-046 implied-price
    gap), EBITDA margin gap, revenue growth gap (NTM consensus vs LTM revenue, target vs peer median).
    ``alternatives`` = labels of other peer sets the caller can offer; ``message()`` names them (only
    when given). ``related`` = ticker -> why that peer is not independent of the target, as recorded by
    the peer screen for companies the user added by hand (``PeerSelection.related``).
    """
    cfg = config or ComparabilityConfig()
    unmeasured: list[str] = []
    if result.target is None:
        return ComparabilityCheck(CAUTION, (Finding("evidence", "Evidence", None, None, None, CAUTION,
                                                    "There is no target company to compare the peers with."),),
                                  ("target",), tuple(alternatives))
    n_peers = len(result.peers)
    peer_note = None
    if n_peers < cfg.min_peers:
        peer_note = Finding("peer_count", "Peer count", float(n_peers), float(cfg.min_peers), None, CAUTION,
                            f"Only {n_peers} peer{'s' if n_peers != 1 else ''} in the set: a median of "
                            f"so few companies is not a reliable benchmark")

    # --- valuation: headline multiples vs peer medians --------------------------------------
    # A bank or insurer is judged on equity multiples only: P/E NTM, with P/E LTM as the fallback.
    financial = _is_financial(result)
    pairs = []
    for key, label in (_EQUITY_MULTIPLES if financial else HEADLINE_MULTIPLES):
        tm = result.target.multiples.get(key)
        st = result.stats.get(key)
        t_val = _num(getattr(tm, "value", None)) if tm is not None else None
        med = _num(getattr(st, "median", None)) if st is not None else None
        if (tm is None or tm.is_nm or st is None or med is None or st.n < cfg.min_obs
                or not med > 0 or t_val is None or not t_val > 0):
            unmeasured.append(f"{label} (NM for the target or too few peers)")
            continue
        pairs.append((label, t_val, med, math.log(t_val / med)))
    if financial and any(p[0] == "P/E NTM" for p in pairs):
        pairs = [p for p in pairs if p[0] == "P/E NTM"]       # LTM only when NTM is not measurable
        unmeasured[:] = [u for u in unmeasured if not u.startswith("P/E LTM")]
    valuation = _valuation_finding(pairs, cfg, _FIN_NOTE if financial else "")
    implied = _implied_finding(result, cfg, financial)

    # --- fundamentals: margin and growth ----------------------------------------------------
    def margin(c):
        if c.revenue_ltm is None or c.ebitda_ltm is None or not c.revenue_ltm > 0:
            return None
        return _num(c.ebitda_ltm / c.revenue_ltm)

    def growth(c):
        if c.revenue_ltm is None or c.revenue_ntm is None or not c.revenue_ltm > 0:
            return None
        return _num(c.revenue_ntm / c.revenue_ltm - 1)

    t = result.target.company
    peers = [p.company for p in result.peers]
    m_find = _gap_finding("margin", "EBITDA margin", margin(t),
                          _median([margin(c) for c in peers], cfg.min_obs), cfg.margin_gap_pts)
    g_find = _gap_finding("growth", "Revenue growth", growth(t),
                          _median([growth(c) for c in peers], cfg.min_obs), cfg.growth_gap_pts)
    if m_find is None:
        unmeasured.append("EBITDA margin (no EBITDA for the target or too few peers)")
    if g_find is None:
        unmeasured.append("revenue growth (no NTM revenue estimate for the target or too few peers)")

    n_measured = sum(x is not None for x in (valuation or implied, m_find, g_find))
    in_table = {p.ticker for p in result.peers}
    own_find = _ownership_finding(result, {k: v for k, v in (related or {}).items() if k in in_table})
    mix_find = _mix_finding(result, cfg)
    return _finish([valuation, implied, m_find, g_find, own_find, mix_find, peer_note], unmeasured,
                   dict(margin=m_find, growth=g_find, valuation=valuation, implied=implied,
                        n_measured=n_measured, min_lines=2, peer_note=peer_note), alternatives)


def assess_screen(target_margin: float | None, target_growth: float | None, peers: pd.DataFrame,
                  config: ComparabilityConfig | None = None,
                  related: dict[str, str] | None = None) -> ComparabilityCheck:
    """Comparability from screening data only (before any comps are built).

    ``peers`` needs the candidates-frame columns ``ebitda_margin`` and ``revenue_growth`` (fractions,
    0.10 = 10%); the growth there is the last quarter year-on-year, a cruder number than the NTM growth
    ``assess_comps`` uses. Valuation is not known yet, so this can say "caution" (one fundamentals gap)
    or "poor" (margin and growth both off) but never judge the multiples. ``related`` = ticker -> why
    that company is not independent of the target (``PeerSelection.related``); only the tickers that
    are in ``peers`` (by index) are reported.
    """
    cfg = config or ComparabilityConfig()
    unmeasured: list[str] = []
    n_peers = 0 if peers is None else len(peers)
    peer_note = None
    if n_peers < cfg.min_peers:
        peer_note = Finding("peer_count", "Peer count", float(n_peers), float(cfg.min_peers), None, CAUTION,
                            f"Only {n_peers} peer{'s' if n_peers != 1 else ''} in the set: a median of "
                            f"so few companies is not a reliable benchmark")

    def col(name):
        return peers[name] if peers is not None and name in peers else []

    m_find = _gap_finding("margin", "EBITDA margin", _num(target_margin),
                          _median(col("ebitda_margin"), cfg.min_obs), cfg.margin_gap_pts)
    g_find = _gap_finding("growth", "Revenue growth", _num(target_growth),
                          _median(col("revenue_growth"), cfg.min_obs), cfg.growth_gap_pts)
    if m_find is None:
        unmeasured.append("EBITDA margin (missing for the target or too few peers)")
    if g_find is None:
        unmeasured.append("revenue growth (missing for the target or too few peers)")
    n_measured = sum(x is not None for x in (m_find, g_find))
    shown = set(peers.index) if peers is not None else set()
    own_find = _related_finding([f"{k} ({v})" for k, v in (related or {}).items() if k in shown])
    return _finish([m_find, g_find, own_find, peer_note], unmeasured,
                   dict(margin=m_find, growth=g_find, valuation=None, implied=None,
                        n_measured=n_measured, min_lines=1, peer_note=peer_note, screen=True))
