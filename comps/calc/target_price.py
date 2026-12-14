"""Peer-implied target price: one headline number built from the implied valuation that already exists.

What it is. The share price the target would have if the market valued it like its peers, in the
target's trading currency, with a low / mid / high range and the upside or downside against the
current price. It is a statement about the PEERS' multiples, not a forecast and not a recommendation.

How it is built (no second calculation). ``comps.calc.multiples.implied_valuation`` already turns each
multiple into an implied share price at the peers' 25th percentile, median and 75th percentile:

    EV multiples:   implied EV = peer multiple x target metric
                    implied equity = implied EV - (debt + preferred + minority interest - cash)
    P/E:            implied equity = peer multiple x target net income
    price = implied equity / shares, converted to the target's trading currency

This module only BLENDS those prices with weights:

    low  = sum of weight_k x price_k at the peers' 25th percentile
    mid  = sum of weight_k x price_k at the peers' median
    high = sum of weight_k x price_k at the peers' 75th percentile

Default weights: equal on every multiple that gives a valid price. Custom weights can be any
non-negative numbers; they are rescaled over the multiples actually used so that they add up to 100%.

Left out of the blend, and listed with the reason (never silently):
  * a multiple that is NM for the target (missing or negative metric), or that the data source does not
    provide at all;
  * a multiple with fewer than ``MIN_PEERS`` peers in its statistics (a median of two is not a benchmark;
    the same minimum as the comparability check);
  * an implied price at or below zero at any of the three points (net debt larger than the implied EV);
  * for a bank or insurer, every enterprise-value multiple: only P/E is used, exactly as in the
    comparability check (enterprise value means nothing when deposits and policy liabilities are the
    business);
  * for a target that is itself a holding structure (D-065), every enterprise-value multiple, for the
    reason its own EV multiples are left out of other companies' statistics;
  * a multiple the user gave a weight of zero.

Relation to the "implied price vs market" check (D-046). That check takes the MEDIAN, across all
multiples with a result, of the price at the peer median. It exists to raise a flag when the peers
look wrong, so it is deliberately robust (one odd multiple cannot move a median) and it is not
filtered. The target price is a weighted MEAN over a filtered list with visible weights. They answer
different questions and can differ, so the interface shows the target price as the headline and the
median only inside the comparability check, where it is called a cross-check (D-067).
"""

from __future__ import annotations

from dataclasses import dataclass

from comps.calc.comparability import is_financial
from comps.calc.multiples import MULTIPLE_SPECS, SPECS_BY_KEY, CompsResult

MIN_PEERS = 3                       # peers in a multiple's statistics needed for it to enter the blend
EQUITY_KEYS = ("pe_ltm", "pe_ntm")  # the multiples used for a bank or insurer


class WeightsError(ValueError):
    """Raised for weights that cannot be used (unknown multiple, negative or non-numeric value)."""


@dataclass(frozen=True)
class BlendLine:
    """One multiple inside the blend: its weight (after rescaling, 0.25 = 25%) and its three prices."""
    key: str
    label: str
    weight: float
    low: float
    mid: float
    high: float
    n_peers: int


@dataclass(frozen=True)
class LeftOut:
    key: str
    label: str
    reason: str


@dataclass(frozen=True)
class TargetPrice:
    currency: str                      # the target's trading currency
    current: float | None              # current share price, same currency
    low: float | None                  # blend at the peers' 25th percentile multiples
    mid: float | None                  # blend at the peers' median multiples: the headline number
    high: float | None                 # blend at the peers' 75th percentile multiples
    used: tuple[BlendLine, ...]
    left_out: tuple[LeftOut, ...]
    financial: bool = False            # bank or insurer: P/E only
    custom_weights: bool = False       # False = the default equal weights

    @property
    def valid(self) -> bool:
        return self.mid is not None

    @property
    def upside(self) -> float | None:
        """Peer-implied price / current price - 1 (+0.20 = the peers' multiples imply 20% more)."""
        if self.mid is None or not self.current or self.current <= 0:
            return None
        return self.mid / self.current - 1

    @property
    def weights(self) -> dict[str, float]:
        return {line.key: line.weight for line in self.used}

    def weights_text(self) -> str:
        if not self.used:
            return "no multiple gives a valid price"
        kind = "custom weights" if self.custom_weights else "equal weights"
        return kind + ": " + ", ".join(f"{line.label} {line.weight:.0%}" for line in self.used)


def current_price(result: CompsResult) -> float | None:
    """The target's share price in its trading currency (the comps are in the reporting currency)."""
    if result.target is None:
        return None
    c = result.target.company
    return c.price / c.fx.rate_price if c.fx and c.fx.rate_price else c.price


def trading_currency(result: CompsResult) -> str:
    if result.target is None:
        return result.currency
    c = result.target.company
    return c.fx.original_price_currency if c.fx else c.price_currency


def candidates(result: CompsResult, min_peers: int = MIN_PEERS) -> tuple[list[BlendLine], list[LeftOut]]:
    """Every multiple, split into those that give a usable price (weight still 0) and those that do not."""
    usable: list[BlendLine] = []
    out: list[LeftOut] = []
    if result.target is None:
        return usable, out
    financial = is_financial(result)
    for spec in MULTIPLE_SPECS:
        iv, st = result.implied.get(spec.key), result.stats.get(spec.key)
        if financial and spec.key not in EQUITY_KEYS:
            out.append(LeftOut(spec.key, spec.label, "enterprise-value multiple: not meaningful for a bank "
                                                     "or insurer, so only P/E is used"))
            continue
        if result.target.holding and spec.numerator == "ev":
            out.append(LeftOut(spec.key, spec.label, "the target is a holding structure: its enterprise value "
                                                     "counts minorities at book value, so an EV-implied price "
                                                     "is overstated"))
            continue
        if iv is None or iv.mid is None:
            reason = iv.nm_reason if iv is not None and iv.nm_reason else "no implied value"
            out.append(LeftOut(spec.key, spec.label, f"not meaningful ({reason})"))
            continue
        n = st.n if st is not None else 0
        if n < min_peers:
            out.append(LeftOut(spec.key, spec.label, f"only {n} peer{'s' if n != 1 else ''} in the statistics "
                                                     f"(at least {min_peers} needed)"))
            continue
        prices = [p.share_price_local for p in (iv.low, iv.mid, iv.high)]
        if any(p is None for p in prices):
            out.append(LeftOut(spec.key, spec.label, "no price in the target's trading currency"))
            continue
        if min(prices) <= 0:
            out.append(LeftOut(spec.key, spec.label, "implied price at or below zero (net debt exceeds the "
                                                     "peer-implied enterprise value)"))
            continue
        usable.append(BlendLine(spec.key, spec.label, 0.0, prices[0], prices[1], prices[2], n))
    return usable, out


def clean_weights(weights: dict[str, float] | None) -> dict[str, float] | None:
    """Validated copy of user weights (multiple key -> any non-negative number); None stays None."""
    if weights is None:
        return None
    out = {}
    for key, value in weights.items():
        if key not in SPECS_BY_KEY:
            raise WeightsError(f"unknown multiple '{key}' (use one of: {', '.join(SPECS_BY_KEY)})")
        try:
            w = float(value)
        except (TypeError, ValueError):
            raise WeightsError(f"weight for {key} is not a number: {value!r}") from None
        if not w >= 0 or w == float("inf"):
            raise WeightsError(f"weight for {key} must be zero or positive, got {value!r}")
        out[key] = w
    return out


def equal_weights(keys) -> dict[str, float]:
    """Equal weights in percent over the given multiples (they add up to 100)."""
    keys = list(keys)
    return {k: 100.0 / len(keys) for k in keys} if keys else {}


def rebalance_weights(weights: dict[str, float], changed: str) -> dict[str, float]:
    """Weights in percent that add up to 100 again after the user changed one of them.

    The changed weight is kept (clipped to 0-100). The other weights share what is left in the same
    proportions they had before; if they were all zero, they share it equally. Used by the weights
    control in the app so that the inputs always sum to 100%. With a single multiple its weight is 100.
    """
    if changed not in weights:
        raise WeightsError(f"unknown multiple '{changed}'")
    others = [k for k in weights if k != changed]
    if not others:
        return {changed: 100.0}
    kept = min(100.0, max(0.0, float(weights[changed])))
    rest = 100.0 - kept
    before = {k: max(0.0, float(weights[k])) for k in others}
    total = sum(before.values())
    out = {k: (rest * before[k] / total if total > 0 else rest / len(others)) for k in others}
    out[changed] = kept
    return {k: out[k] for k in weights}          # same order as the input


def is_equal_weights(weights: dict[str, float], tolerance: float = 1e-6) -> bool:
    """True when every weight is the same positive number (the default blend)."""
    values = list(weights.values())
    return bool(values) and values[0] > 0 and all(abs(v - values[0]) <= tolerance for v in values)


def parse_weights(text: str | None) -> dict[str, float] | None:
    """CLI form 'ev_ebitda_ltm=40,pe_ntm=40,ev_revenue_ltm=20' -> weights. Multiples not named get zero."""
    if text is None or not text.strip():
        return None
    out: dict[str, float] = {}
    for part in text.replace(";", ",").split(","):
        if not part.strip():
            continue
        if "=" not in part:
            raise WeightsError(f"'{part.strip()}' is not of the form multiple=weight")
        key, value = (x.strip() for x in part.split("=", 1))
        out[key.lower()] = value
    return clean_weights(out)


def target_price(result: CompsResult, weights: dict[str, float] | None = None,
                 min_peers: int = MIN_PEERS) -> TargetPrice:
    """Blend the implied share prices into one peer-implied target price.

    ``weights`` = None for the default (equal weight on every usable multiple), or multiple key -> any
    non-negative number. A multiple missing from ``weights`` has weight zero. The weights of the
    multiples actually used are rescaled to add up to 100%, so a weight given to a multiple that had to
    be left out is shared among the others in proportion.
    """
    weights = clean_weights(weights)
    usable, out = candidates(result, min_peers)
    currency, current = trading_currency(result), current_price(result)
    financial = result.target is not None and is_financial(result)
    custom = weights is not None
    if custom:
        kept = []
        for line in usable:
            if weights.get(line.key, 0.0) > 0:
                kept.append(line)
            else:
                out.append(LeftOut(line.key, line.label, "weight set to 0%"))
        raw = [weights[line.key] for line in kept]
        if kept and sum(raw) <= 0:
            kept, raw = [], []
    else:
        kept, raw = usable, [1.0] * len(usable)
    order = {s.key: i for i, s in enumerate(MULTIPLE_SPECS)}
    out.sort(key=lambda x: order[x.key])
    if not kept:
        return TargetPrice(currency, current, None, None, None, (), tuple(out), financial, custom)
    total = sum(raw)
    used = tuple(BlendLine(line.key, line.label, w / total, line.low, line.mid, line.high, line.n_peers)
                 for line, w in zip(kept, raw))
    low = sum(line.weight * line.low for line in used)
    mid = sum(line.weight * line.mid for line in used)
    high = sum(line.weight * line.high for line in used)
    return TargetPrice(currency, current, low, mid, high, used, tuple(out), financial, custom)
