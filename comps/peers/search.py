"""Find a company by name or ticker in the equity universe, without any network call.

A visitor types "ferrari", "nestle", "LVMH" or a ticker. The lookup runs on a name index built once
from the universe that is already in memory (peers/universe.py): no new data source, nothing is sent
anywhere per keystroke.

Matching is case- and accent-insensitive and ignores legal suffixes ("Nestlé S.A." = "nestle",
"Hermès International" starts with "hermes"). Matches are ranked in tiers, best first:

    0  exact ticker                 RACE.MI, RACE, AAPL (any listing in the data)
    1  exact company name           "nestle" -> Nestle S.A.
    2  name starts with the query   "hermes" -> Hermes International;  or the ticker without its
       (whole words)                exchange suffix: "NESN" -> NESN.SW
    3  every word is in the name    "louis vuitton" -> LVMH Moet Hennessy Louis Vuitton
    4  the query is the start of a word still being typed   "ferr" -> Ferrari
    5  small typos                  "ferari" -> Ferrari (one letter off; two for long words)

Inside a tier: larger companies first (financedatabase size bucket), then the primary listing
before the US one (Ferrari -> RACE.MI before RACE).

Resolution rule (D-056): never guess silently. Whatever is chosen is shown, with the other matches.
  * A ticker typed exactly is used as typed, as before. Exception: when the same word is also the
    name of a clearly larger company, both are listed and the user chooses.
  * Otherwise the query resolves on its own when the best tier (1-3) holds exactly one company, or
    one company that is clearly the largest there, i.e. in a higher size bucket than every other
    ("nestle" -> Nestle S.A., a mega cap, not Nestle (Malaysia), a mid cap).
  * Several companies of similar size in the best tier ("toyota industries" vs "toyota tsusho"), or
    only partial / typo matches: the matches are shown and the user chooses.
  * A ticker typed without its exchange suffix ("NESN") resolves the same way, unless a larger
    company's name starts with those letters ("ferr" is a small Argentine ticker, and Ferrari).
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass, field

import pandas as pd

from comps.peers.universe import MARKET_CAP_ORDER, Universe, _LEGAL_TOKENS, _SHARE_CLASS

TIER_TICKER, TIER_EXACT, TIER_PREFIX, TIER_WORDS, TIER_PARTIAL, TIER_TYPO = range(6)
AUTO_RESOLVE_TIERS = (TIER_TICKER, TIER_EXACT, TIER_PREFIX, TIER_WORDS)
MIN_PARTIAL_CHARS = 3          # shorter fragments match too much to be useful
# An unknown input is passed on as a ticker only if it looks like one: a short code, or one with a
# digit, dash or exchange suffix. A plain longer word ("google") is a name nobody is listed under.
TICKER_SHAPE = re.compile(r"^(?:[A-Z]{1,5}|(?=[A-Z0-9&\-]*[0-9\-])[A-Z0-9&\-]{1,12}|[A-Z0-9&\-]{1,12}\.[A-Z]{1,3})$")

SIZE_LABEL = {b: b.lower() for b in MARKET_CAP_ORDER}       # "Large Cap" -> "large cap"
_SIZE_RANK = {b: i for i, b in enumerate(MARKET_CAP_ORDER)}


def fold(text: str | None) -> str:
    """Lower case, accents removed: 'Hermès' -> 'hermes', 'Nestlé' -> 'nestle', 'Børs' -> 'bors'."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKD", str(text))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.lower().replace("ø", "o").replace("æ", "ae").replace("ß", "ss").replace("đ", "d").replace("ł", "l")


def search_tokens(name: str | None) -> list[str]:
    """Words of a company name for matching: folded, legal suffixes and share classes dropped.

    'Nestlé S.A.' -> ['nestle'];  "L'Oréal S.A." -> ['loreal'];  'Amazon.com, Inc.' -> ['amazon'];
    'AT&T Inc.' -> ['at', 't'] (also matched without spaces, as 'att').
    """
    s = fold(name)
    s = re.sub(r"\.com\b", " ", s)                 # Amazon.com, Booking.com
    s = s.replace(".", "").replace("'", "").replace("’", "").replace("a/s", "as")
    s = re.sub(r"\(.*?\)", " ", s)
    s = _SHARE_CLASS.sub(" ", s)
    tokens = [t for t in re.split(r"[^a-z0-9]+", s) if t]
    kept = [t for t in tokens if t not in _LEGAL_TOKENS]
    return kept or tokens                          # a name made only of such words keeps them ("The Group")


def edit_distance_within(a: str, b: str, k: int) -> bool:
    """True if `a` becomes `b` with at most k single-letter edits (insert, delete, replace, or
    swapping two neighbouring letters). Stops early: only a band of width k is computed."""
    la, lb = len(a), len(b)
    if abs(la - lb) > k:
        return False
    if a == b:
        return True
    prev2: list[int] | None = None
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [k + 1] * lb
        lo, hi = max(1, i - k), min(lb, i + k)
        for j in range(lo, hi + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                v = min(v, prev2[j - 2] + 1)       # neighbouring letters swapped
            cur[j] = v
        if min(cur[lo - 1: hi + 1]) > k:
            return False
        prev2, prev = prev, cur
    return prev[lb] <= k


def typo_budget(word: str) -> int:
    """How many letters may be wrong: none in short words (too many false hits), 1 from 5 letters, 2 from 9."""
    return 0 if len(word) < 5 else 1 if len(word) < 9 else 2


@dataclass(frozen=True)
class Match:
    """One suggestion: a company on one of its listings."""

    symbol: str                 # ticker to use (the primary listing unless the user typed another one)
    name: str
    exchange: str | None        # e.g. "Euronext Paris"
    country: str | None         # company's country
    size: str | None            # financedatabase size bucket, e.g. "Large Cap"
    company_key: str
    tier: int
    primary: bool = True        # False: a secondary (US) listing of the company

    @property
    def label(self) -> str:
        """'Ferrari N.V. — RACE.MI · Borsa Italiana · Italy · large cap' (US line: '... (US listing) ...')."""
        exchange = re.sub(r"\s*\(.*?\)", "", self.exchange or "")       # drop data-source qualifiers
        if exchange and not self.primary:
            exchange += " (US listing)" if self.country != "United States" else ""
        name = self.name if len(self.name) <= 60 else self.name[:57].rstrip() + "…"
        parts = [f"{name} — {self.symbol}", exchange, self.country, SIZE_LABEL.get(self.size or "", "")]
        return " · ".join(p for p in parts if p)


@dataclass(frozen=True)
class Resolution:
    """What a query means: one ticker to run, a list to choose from, or nothing."""

    query: str
    status: str                             # "resolved" | "ambiguous" | "none"
    ticker: str | None = None               # set when resolved
    match: Match | None = None              # the company it resolved to (None: ticker unknown to the universe)
    matches: tuple[Match, ...] = field(default_factory=tuple)   # ranked suggestions, best first
    reason: str = ""                        # one sentence for the user

    @property
    def alternatives(self) -> tuple[Match, ...]:
        """Other suggestions, without the company the query resolved to."""
        if self.match is None:
            return self.matches
        return tuple(m for m in self.matches if m.company_key != self.match.company_key)


class NameIndex:
    """Normalized names and tickers of every company in the universe, built once."""

    def __init__(self, universe: Universe):
        comp = universe.companies
        self.symbols: list[str] = [str(s) for s in comp.index]
        self.names: list[str] = [str(n) for n in comp["name"]]
        self.exchanges = [None if pd.isna(v) else str(v) for v in comp["market"]]
        self.countries = [None if pd.isna(v) else str(v) for v in comp["country"]]
        self.sizes = [None if pd.isna(v) else str(v) for v in comp["market_cap_category"]]
        self.keys: list[str] = [str(k) for k in comp["company_key"]]
        self._size_rank = [_SIZE_RANK.get(s or "", -1) for s in self.sizes]

        self._tokens: list[tuple[str, ...]] = [tuple(search_tokens(n)) for n in self.names]
        self._norm: list[str] = [" ".join(t) for t in self._tokens]
        self._row_of_symbol = {s: i for i, s in enumerate(self.symbols)}
        self._row_of_key = {k: i for i, k in enumerate(self.keys)}

        self._exact: dict[str, list[int]] = {}          # name, with and without spaces -> rows
        self._by_token: dict[str, list[int]] = {}       # word -> rows whose name has it
        self._by_root: dict[str, list[int]] = {}        # ticker without exchange suffix -> rows
        for i, toks in enumerate(self._tokens):
            for form in {self._norm[i], "".join(toks)}:
                if form:
                    self._exact.setdefault(form, []).append(i)
            for t in set(toks):
                self._by_token.setdefault(t, []).append(i)
            self._by_root.setdefault(self.symbols[i].split(".", 1)[0], []).append(i)
        self._sorted_norm = sorted((n, i) for i, n in enumerate(self._norm) if n)
        self._sorted_compact = sorted(("".join(t), i) for i, t in enumerate(self._tokens) if t)
        self._vocab = sorted(self._by_token)

        # Other listings of each company: every ticker resolves; the US line is offered as a suggestion.
        al = universe.aliases
        self._alias_key = {str(s): str(k) for s, k in zip(al.index, al["company_key"])}
        self._alias_isin = {str(s): v for s, v in zip(al.index, al["isin"]) if isinstance(v, str)}
        self._alias_market = ({str(s): v for s, v in zip(al.index, al["market"]) if isinstance(v, str)}
                              if "market" in al else {})
        self._row_of_isin = {v: i for i, v in enumerate(comp["isin"]) if isinstance(v, str)}
        self._us_line: dict[int, str] = {}
        if "listing_country" in al:
            us = al[al["listing_country"] == "United States"]
            home_is_us = (comp["listing_country"] == "United States").tolist()
            for sym, key in zip(us.index, us["company_key"]):
                row = self._row_of_key.get(str(key))
                sym = str(sym)
                # Only for companies whose primary listing is abroad; "^"/"-P" lines are preferred stock.
                if row is None or home_is_us[row] or "^" in sym or re.search(r"-P[A-Z]?$", sym):
                    continue
                if row not in self._us_line or len(sym) < len(self._us_line[row]):
                    self._us_line[row] = sym

    def __len__(self) -> int:
        return len(self.symbols)

    # ------------------------------------------------------------------------------ building blocks

    def _match(self, row: int, tier: int, symbol: str | None = None) -> Match:
        primary = symbol is None or symbol == self.symbols[row]
        sym = self.symbols[row] if primary else symbol
        exchange = self.exchanges[row] if primary else self._alias_market.get(sym)
        return Match(sym, self.names[row], exchange, self.countries[row], self.sizes[row], self.keys[row],
                     tier, primary)

    def _row_of_ticker(self, ticker: str) -> int | None:
        """Row of the company behind any listing (same rule as Universe.find)."""
        if ticker in self._row_of_symbol:
            return self._row_of_symbol[ticker]
        key = self._alias_key.get(ticker)
        if key is None:
            return None
        row = self._row_of_key.get(key)
        if row is None:
            row = self._row_of_isin.get(self._alias_isin.get(ticker, ""))
        return row

    @staticmethod
    def _prefix_rows(sorted_pairs: list[tuple[str, int]], prefix: str) -> list[int]:
        out, i = [], bisect_left(sorted_pairs, (prefix, -1))
        while i < len(sorted_pairs) and sorted_pairs[i][0].startswith(prefix):
            out.append(sorted_pairs[i][1])
            i += 1
        return out

    def _vocab_prefix(self, prefix: str) -> list[str]:
        out, i = [], bisect_left(self._vocab, prefix)
        while i < len(self._vocab) and self._vocab[i].startswith(prefix):
            out.append(self._vocab[i])
            i += 1
        return out

    def _rows_with_all(self, word_options: list[list[str]]) -> set[int]:
        """Rows whose name has, for every query word, at least one of the accepted spellings."""
        rows: set[int] | None = None
        for options in word_options:
            hit: set[int] = set()
            for w in options:
                hit.update(self._by_token.get(w, ()))
            rows = hit if rows is None else rows & hit
            if not rows:
                return set()
        return rows or set()

    # ------------------------------------------------------------------------------ search

    def _ranked(self, query: str) -> tuple[list[int], dict[int, int], dict[int, str], dict[int, int]]:
        """Every matching company row, best first -> (rows, tier per row, listing typed, NAME tier per row).

        The name tier is kept apart from the overall tier because a company can match through its
        ticker and, less well, through its name ("ferr" = ticker FERR.BA, and the start of "Ferrum").
        """
        q_raw = (query or "").strip()
        tier_of: dict[int, int] = {}                # row -> best tier
        typed_listing: dict[int, str] = {}          # row -> the listing the user typed (tier 0)
        by_name: dict[int, int] = {}                # row -> best tier reached through the company NAME
        if not q_raw:
            return [], tier_of, typed_listing, by_name

        def add(rows, tier, name=True):
            for r in rows:
                if name and tier < by_name.get(r, 99):
                    by_name[r] = tier
                if r not in tier_of or tier < tier_of[r]:
                    tier_of[r] = tier

        ticker = q_raw.upper()
        row = self._row_of_ticker(ticker)
        if row is not None:
            add([row], TIER_TICKER, name=False)
            typed_listing[row] = ticker
        if "." not in ticker and " " not in ticker:
            add(self._by_root.get(ticker, ()), TIER_PREFIX, name=False)          # NESN -> NESN.SW

        words = search_tokens(q_raw)
        if words:
            norm, compact = " ".join(words), "".join(words)
            add(self._exact.get(norm, ()), TIER_EXACT)
            add(self._exact.get(compact, ()), TIER_EXACT)
            add(self._prefix_rows(self._sorted_norm, norm + " "), TIER_PREFIX)
            add(self._rows_with_all([[w] for w in words]), TIER_WORDS)
            if len(compact) >= MIN_PARTIAL_CHARS:
                add(self._prefix_rows(self._sorted_norm, norm), TIER_PARTIAL)          # "ferr", "coca co"
                if len(words) > 1:
                    add(self._prefix_rows(self._sorted_compact, compact), TIER_PARTIAL)  # "cocacola"
                # every word present, the last one still being typed ("louis vuit")
                last = self._vocab_prefix(words[-1]) if len(words[-1]) >= MIN_PARTIAL_CHARS else [words[-1]]
                add(self._rows_with_all([[w] for w in words[:-1]] + [last]), TIER_PARTIAL)
            if not by_name or min(by_name.values()) > TIER_WORDS:
                # Typos: only when no name matched as typed, so a correct spelling is never "corrected".
                options = []
                for w in words:
                    k = typo_budget(w)
                    near = [v for v in self._vocab if abs(len(v) - len(w)) <= k and edit_distance_within(w, v, k)] \
                        if k else [w]
                    options.append(near or [w])
                add(self._rows_with_all(options), TIER_TYPO)

        def order(r: int):
            return (tier_of[r], -self._size_rank[r], len(self._norm[r]), self._norm[r], self.symbols[r])

        return sorted(tier_of, key=order), tier_of, typed_listing, by_name

    def _suggestions(self, rows, tier_of, typed_listing, limit: int) -> list[Match]:
        out: list[Match] = []
        for r in rows:
            typed = typed_listing.get(r)
            if typed and typed != self.symbols[r]:
                out.append(self._match(r, tier_of[r], typed))             # the listing as typed (RACE) ...
                out.append(self._match(r, tier_of[r]))                    # ... then its primary (RACE.MI)
            else:
                out.append(self._match(r, tier_of[r]))                    # primary listing first
                if r in self._us_line:
                    out.append(self._match(r, tier_of[r], self._us_line[r]))
            if len(out) >= limit:
                break
        return out[:limit]

    def search(self, query: str, limit: int = 8) -> list[Match]:
        """Ranked suggestions for a name or ticker (best tier first, then larger companies first)."""
        rows, tier_of, typed, _ = self._ranked(query)
        return self._suggestions(rows, tier_of, typed, limit)

    def resolve(self, query: str, limit: int = 8) -> Resolution:
        """Decide what to run for a query: see the resolution rule in the module docstring."""
        q = (query or "").strip()
        rows, tier_of, typed, by_name = self._ranked(q)
        matches = tuple(self._suggestions(rows, tier_of, typed, limit))
        if not rows:
            if TICKER_SHAPE.match(q.upper()):
                # Looks like a ticker we don't know: pass it on, the screen explains if it can't be used.
                return Resolution(q, "resolved", q.upper(), None, (), "ticker not in the company list")
            return Resolution(q, "none", reason=f"No company or ticker matches '{q}'. Try the company's "
                                                "official name or its ticker.")

        top, size = rows[0], self._size_rank
        best = matches[0]

        def bigger_name_rival(worst_tier: int) -> int | None:
            """A different company whose NAME matches (at `worst_tier` or better) and that sits in a
            higher size bucket than the top hit: the more likely meaning of the query."""
            return next((r for r in rows if r != top and by_name.get(r, 99) <= worst_tier
                         and size[r] > size[top]), None)

        if tier_of[top] == TIER_TICKER:
            # A ticker is used as typed, unless the same word names a clearly larger company.
            rival = bigger_name_rival(TIER_PREFIX)
            if rival is not None:
                return Resolution(q, "ambiguous", None, None, matches,
                                  f"'{q}' is the ticker of {self.names[top]} and also the name of "
                                  f"{self.names[rival]}.")
            return Resolution(q, "resolved", best.symbol, best, matches, "ticker")

        if tier_of[top] not in AUTO_RESOLVE_TIERS:
            return Resolution(q, "ambiguous", None, None, matches,
                              f"No exact match for '{q}'. Did you mean one of these?")
        named = by_name.get(top, 99) <= TIER_WORDS
        if not named:
            # Matched only as a ticker without its exchange suffix: fine unless a larger company's
            # name starts with the same letters.
            rival = bigger_name_rival(TIER_PARTIAL)
            if rival is not None:
                return Resolution(q, "ambiguous", None, None, matches,
                                  f"'{q}' is the ticker of {self.names[top]}, and the name of "
                                  f"{self.names[rival]} starts with it.")
        elif bigger_name_rival(TIER_WORDS) is not None:
            # A larger company has the word elsewhere in its name ("porsche": the holding company's
            # name starts with it, the carmaker's contains it): the user decides.
            return Resolution(q, "ambiguous", None, None, matches, f"Several companies match '{q}'.")
        same_tier = [r for r in rows if tier_of[r] == tier_of[top]]
        if len(same_tier) == 1 or size[top] > size[same_tier[1]]:
            # One company, or one clearly larger than every other at this level (rows are sorted by size).
            return Resolution(q, "resolved", best.symbol, best, matches,
                              "company name" if named else "ticker without exchange suffix")
        return Resolution(q, "ambiguous", None, None, matches, f"Several companies match '{q}'.")


def format_matches(matches, numbered: bool = True) -> str:
    """Suggestions as text lines (CLI)."""
    return "\n".join(f"  {i:>2}. {m.label}" if numbered else f"  {m.label}" for i, m in enumerate(matches, 1))
