"""Ownership overlap between two listed companies: general rules, no per-ticker knowledge (D-065).

Why it matters for comps. A peer must be an INDEPENDENT observation of how the market values a
similar business. Two cases break that:

  * A listed subsidiary or parent of the target (Hindustan Unilever for Unilever). Its results are
    already inside the target's consolidated accounts (or the other way round), so it is not a second
    opinion; it is partly the same company.
  * A holding company whose business is another listed company (Christian Dior SE owns its stake in
    LVMH and consolidates it). Both report the SAME revenue and EBITDA, so keeping both counts one
    business twice; and the holding's enterprise value is misleading, because the part of the
    business it does not own enters EV as minority interest at BOOK value while the market cap is at
    market value. That is why such a holding shows an EV/EBITDA of 5-6x next to 12x for the
    operating company. The operating company is the one to keep.

The data provider does not say who owns whom, so three independent signals are used, each one
deliberately strict (a wrong match only costs a peer that the user can add back by hand, and the
funnel always says why a company was left out):

  1. NAMED PARENT. The provider's business description ends with "... is a subsidiary of X" /
     "operates as a subsidiary of X". If X is the other company, the link is stated by the source.
  2. SHARED NAME + CLOSELY HELD + DIFFERENT COUNTRY. One company's whole name sits inside the
     other's ("Unilever" in "Hindustan Unilever"), the longer-named one has at least 20% of its shares
     held by insiders and strategic holders (the provider's figure; 20% is the accounting line for
     significant influence), the two are domiciled in different countries (the classic locally
     listed subsidiary), and the shared name is rare in the universe (so "International" or
     "Automotive" never links two strangers). Same-country groups are left to signal 1: there a
     shared name is too often a coincidence ("Bank of India" / "State Bank of India").
  3. SAME CONSOLIDATED BUSINESS. Both report the same revenue to the unit, in the same currency (and
     the same EBITDA within 5% when both have one). The one with the smaller market value is the
     holding company.

A holding company that does NOT consolidate its listed asset (it books the stake at equity) is caught
by signal 1 plus one more fact: the named parent has no revenue of its own (``holding_parent_of``).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from comps.peers.universe import normalize_name

# 20% of the shares: the level at which accounting standards presume significant influence
# (IAS 28 / ASC 323), used here as "the company has a controlling or strategic shareholder".
OWNERSHIP_THRESHOLD = 0.20
# A shared name must be rare: at most this many companies in the whole universe carry it. Brand
# families are small (Unilever 3, Nestle 2, Siemens 5); generic words are not (International 900).
MAX_NAME_SHARED = 6
MIN_NAME_LETTERS = 5
# "The same revenue": equal to 1 part in 100,000. Two unrelated companies never match this closely
# (checked on 4,650 companies: only holding/operating pairs and second listings do).
SAME_REVENUE_TOLERANCE = 1e-5
SAME_EBITDA_TOLERANCE = 0.05
# The holding must be clearly the smaller of the two (at most 90% of the other's market value); closer
# than that, the two lines are more likely two listings of one company than a holding and its asset.
HOLDING_MAX_SIZE = 0.90

_PARENT_PATTERN = re.compile(r"\b(?:is|operates|operating)(?: as)? an? (?:[\w-]+ ){0,3}?subsidiary of\s+(.+)$",
                             re.IGNORECASE | re.DOTALL)
_SENTENCE_END = re.compile(r"\.\s+(?=[A-Z])")


@dataclass(frozen=True)
class Party:
    """What the ownership rules need to know about one company. Every field but the ticker is optional."""
    ticker: str
    name: str | None = None
    country: str | None = None
    insiders_held: float | None = None     # 0.62 = 62% of the shares held by insiders / strategic holders
    parent_name: str | None = None         # parent named in the provider's description
    revenue: float | None = None           # LTM revenue, full units of `currency`
    ebitda: float | None = None
    currency: str | None = None
    market_cap: float | None = None        # any ONE common currency across the parties being compared


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def parent_from_description(text: str | None) -> str | None:
    """'... Maruti Suzuki India Limited operates as a subsidiary of Suzuki Motor Corporation.' -> the parent."""
    if not text:
        return None
    m = _PARENT_PATTERN.search(text.strip())
    if not m:
        return None
    rest = _SENTENCE_END.split(m.group(1), maxsplit=1)[0]
    rest = rest.strip().rstrip(".").strip()
    return rest or None


def name_tokens(name: str | None) -> tuple[str, ...]:
    """Company name without legal forms, lower case: 'Hindustan Unilever Limited' -> ('hindustan', 'unilever')."""
    return tuple(normalize_name(name).split())


def _contains(longer: tuple[str, ...], shorter: tuple[str, ...]) -> bool:
    """True if `shorter` appears inside `longer` as consecutive whole words (and is strictly shorter)."""
    n = len(shorter)
    if not n or n >= len(longer):
        return False
    return any(longer[i:i + n] == shorter for i in range(len(longer) - n + 1))


def _distinctive(tokens: tuple[str, ...], name_frequency: Callable[[str], int] | None) -> bool:
    """Is this name specific enough to link two companies? Long enough, and rare in the universe."""
    if sum(len(t) for t in tokens) < MIN_NAME_LETTERS:
        return False
    if name_frequency is None:
        return len(tokens) >= 2            # without a universe to count in, a single word is never enough
    return name_frequency(" ".join(tokens)) <= MAX_NAME_SHARED


def _same_name(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    """Equal names, or one starts with the other ('unilever indonesia' / 'unilever')."""
    if not a or not b:
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return long_[:len(short)] == short and sum(len(t) for t in short) >= MIN_NAME_LETTERS


def same_business(a: Party, b: Party) -> bool:
    """Do the two report the same consolidated business? (signal 3)"""
    ra, rb = _num(a.revenue), _num(b.revenue)
    if ra is None or rb is None or ra <= 0 or rb <= 0 or not a.currency or a.currency != b.currency:
        return False
    if abs(ra / rb - 1) > SAME_REVENUE_TOLERANCE:
        return False
    ea, eb = _num(a.ebitda), _num(b.ebitda)
    if ea is not None and eb is not None and ea > 0 and eb > 0:
        return abs(ea / eb - 1) <= SAME_EBITDA_TOLERANCE
    return True


def holding_of(a: Party, b: Party) -> Party | None:
    """Of two companies that report the same business, the HOLDING: the one with the smaller market
    value (it is worth its stake, the operating company is worth the whole). None if a market value is missing."""
    ca, cb = _num(a.market_cap), _num(b.market_cap)
    if ca is None or cb is None or ca <= 0 or cb <= 0:
        return None
    if min(ca, cb) / max(ca, cb) > HOLDING_MAX_SIZE:      # too close to call (or two lines of one company)
        return None
    return a if ca < cb else b


# A parent with less than a tenth of its subsidiary's revenue does not consolidate it: it only holds the shares.
HOLDING_PARENT_MAX_REVENUE = 0.10


def holding_parent_of(parent: Party, subsidiary: Party) -> bool:
    """Is `parent` a pure holding company of `subsidiary`? (signal 1 + no business of its own)

    True when the data provider names `parent` as the subsidiary's parent AND the parent reports no
    revenue of its own: none at all, or less than a tenth of the subsidiary's in the same currency
    (Porsche Automobil Holding SE and Volkswagen AG: the holding accounts for its stake at equity, so
    signal 3, identical revenue, cannot see it). Its value is its stake, so it is not a second
    observation of the business. An operating parent that consolidates the subsidiary (larger revenue)
    is NOT a holding company: both stay, and the comparability check flags the pair.
    """
    if not subsidiary.parent_name or not _same_name(name_tokens(subsidiary.parent_name), name_tokens(parent.name)):
        return False
    mine, theirs = _num(parent.revenue), _num(subsidiary.revenue)
    if mine is None or mine <= 0:
        return True
    if theirs is None or theirs <= 0 or not parent.currency or parent.currency != subsidiary.currency:
        return False                       # sizes cannot be compared: do not guess
    return mine < HOLDING_PARENT_MAX_REVENUE * theirs


def ownership_link(candidate: Party, target: Party,
                   name_frequency: Callable[[str], int] | None = None) -> str | None:
    """Why `candidate` is not independent of `target`, in plain words; None when no rule fires.

    `name_frequency(phrase)` = how many companies in the universe carry that name phrase (signal 2's
    rarity test). Without it, a shared single word never links two companies.
    """
    ct, tt = name_tokens(candidate.name), name_tokens(target.name)

    # 1. the provider names the parent
    if candidate.parent_name and _same_name(name_tokens(candidate.parent_name), tt):
        return f"listed subsidiary of the target (the data provider names {candidate.parent_name} as its parent)"
    if target.parent_name and _same_name(name_tokens(target.parent_name), ct):
        return f"parent of the target (the data provider names {target.parent_name} as the target's parent)"

    # 3. the same consolidated business
    if same_business(candidate, target):
        holder = holding_of(candidate, target)
        if holder is candidate:
            return "holding company of the target (it reports the same revenue: its business is its stake in the target)"
        if holder is target:
            return "operating company that the target is the holding company of (both report the same revenue)"
        return "reports the same revenue as the target: one consolidates the other"

    # 2. shared name + closely held + different country
    countries_differ = bool(candidate.country and target.country and candidate.country != target.country)
    if countries_differ:
        held = _num(candidate.insiders_held)
        if _contains(ct, tt) and held is not None and held >= OWNERSHIP_THRESHOLD and _distinctive(tt, name_frequency):
            return (f"likely a listed subsidiary or affiliate of the target (it carries the target's name and "
                    f"{held:.0%} of its shares are held by insiders and strategic holders)")
        held = _num(target.insiders_held)
        if _contains(tt, ct) and held is not None and held >= OWNERSHIP_THRESHOLD and _distinctive(ct, name_frequency):
            return (f"likely the parent or an affiliate of the target (the target carries its name and "
                    f"{held:.0%} of the target's shares are held by insiders and strategic holders)")
    return None


def find_holdings(parties: list[Party]) -> dict[str, str]:
    """{holding's ticker: operating company's ticker} for every pair that reports the same business.

    `market_cap` must be in one common currency. A pair whose market values cannot be compared is skipped.
    """
    out: dict[str, str] = {}
    for i, a in enumerate(parties):
        for b in parties[i + 1:]:
            if a.ticker == b.ticker or not same_business(a, b):
                continue
            holder = holding_of(a, b)
            if holder is not None:
                out[holder.ticker] = b.ticker if holder is a else a.ticker
    return out
