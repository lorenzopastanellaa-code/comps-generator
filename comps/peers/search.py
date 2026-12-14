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
  * A ticker typed exactly is used as typed, as before. A class ticker written with a space or a dot
    ("BRK B", "BRK.B", "BRK.A") is read as the class listing ("BRK-B") when that exists, and the
    answer says so. Decoration around a ticker ("$AAPL", "AAPL,", "NASDAQ:AAPL") is stripped, and the
    answer says so. Exception: when the same word is also the name of a larger company (or the exact
    full name of any other company, "Cig"), both are listed and the user chooses.
  * Otherwise the query resolves on its own when the best tier (1-3) holds exactly one company, or
    one company that is clearly the largest there, i.e. in a higher size bucket than every other
    ("nestle" -> Nestle S.A., a mega cap, not Nestle (Malaysia), a mid cap).
  * Several companies of similar size in the best tier ("toyota industries" vs "toyota tsusho"), or
    only partial / typo matches: the matches are shown and the user chooses.
  * A name hit never wins silently against a company whose TICKER (without its exchange suffix, and
    split on "." and "-": BRK-B is BRK) is the same letters, when that company is in the same or a
    higher size bucket: both are listed ("VOW": a micro cap named Vow, or Volkswagen = VOW.DE).
  * A ticker typed without its exchange suffix ("NESN") resolves the same way, unless a larger
    company's name starts with those letters ("ferr" is a small Argentine ticker, and Ferrari).
    A number alone ("7203") is only a ticker root: it resolves when exactly one company has it, is
    ambiguous when several do, and is "none" otherwise (never passed on as an unknown ticker).
  * The complete legal name typed in ("Compass, Inc.", "Metro AG") is a stronger signal than the
    shortened name: if exactly one company has that name it wins over a larger namesake of the
    short form; if several have it, the user chooses. This holds even for names made only of generic
    words or digits ("S-1 Corporation", "1&1 AG"): the complete name is not a generic query.
  * Initials ("P&G": only one-letter words) match a name only exactly; no loose list is shown.
  * Too little to go on never resolves by name: no word of 2+ letters outside the legal / generic
    words ("1", "holdings", "group", "s.a.", "series 1"). Digit words are never matched against names
    (par values, "Series 1"), and a query that contains one only lists matches. A text longer than
    MAX_WORDS words or MAX_QUERY_CHARS characters is cut to that size and only ever lists matches.
  * Words in brackets stay matchable as secondary words: "nestle malaysia" finds Nestle (Malaysia)
    Berhad, whose full name typed in resolves to it, while "nestle" alone still means Nestle S.A.
    (the Malaysian company is listed as an alternative). A bracket word alone never makes a match.
  * A misspelled legal word ("microsft corportion") is ignored when looking for typos; typo
    matches are always listed, never run.
"""

from __future__ import annotations

import re
import sys
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass, field

import pandas as pd

from comps.peers.universe import MARKET_CAP_ORDER, Universe, _LEGAL_TOKENS, _SHARE_CLASS

TIER_TICKER, TIER_EXACT, TIER_PREFIX, TIER_WORDS, TIER_PARTIAL, TIER_TYPO = range(6)
AUTO_RESOLVE_TIERS = (TIER_TICKER, TIER_EXACT, TIER_PREFIX, TIER_WORDS)
MIN_PARTIAL_CHARS = 3          # shorter fragments match too much to be useful
MAX_WORDS = 8                  # a longer query is not a company name: only this many words are looked at,
MAX_QUERY_CHARS = 200          # and it never resolves by itself (also caps the work per query)
TYPO_CACHE_SIZE = 4096         # misspelled words remembered with their near vocabulary words
_CLASS_TICKER = re.compile(r"^([A-Z0-9]{1,6})[. \-]([A-Z])$")   # BRK.B, BRK B -> BRK-B (Yahoo's spelling)
_ROOT_SPLIT = re.compile(r"[.\-]")                              # NOVO-B.CO and NESN.SW -> NOVO / NESN
_DECORATION = " \t\r\n,;:!?\""                                  # around a pasted ticker
_EXCHANGE_PREFIX = re.compile(r"^[A-Za-z]{2,10}:\s*([A-Za-z0-9][A-Za-z0-9.\-]*)$")     # NASDAQ:AAPL
_DIGIT_WORD = re.compile(r"(?<![a-z0-9])[0-9]+(?![a-z0-9])")
_DIGITS = re.compile(r"[0-9]+")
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


def _clean(text: str | None) -> str:
    """Folded text without dots and apostrophes, ready to be cut into words."""
    s = re.sub(r"\.com\b", " ", fold(text))        # Amazon.com, Booking.com
    return s.replace(".", "").replace("'", "").replace("’", "").replace("a/s", "as")


def _words_of(s: str) -> list[str]:
    """Words of cleaned text: share classes, digit words and legal suffixes dropped."""
    tokens = [t for t in re.split(r"[^a-z0-9]+", _SHARE_CLASS.sub(" ", s)) if t and not t.isdigit()]
    return [t for t in tokens if t not in _LEGAL_TOKENS] or tokens     # only legal words: keep them ("The Group")


def _key_of(s: str) -> str:
    """The complete cleaned name, legal suffixes and brackets included: 'metro ag, (x)' -> 'metro ag x'."""
    return " ".join(t for t in re.split(r"[^a-z0-9]+", s) if t)


def search_tokens(name: str | None, parens: bool = False) -> list[str]:
    """Words of a company name for matching: folded, legal suffixes, share classes and numbers dropped.

    'Nestlé S.A.' -> ['nestle'];  "L'Oréal S.A." -> ['loreal'];  'Amazon.com, Inc.' -> ['amazon'];
    'AT&T Inc.' -> ['at', 't'] (also matched without spaces, as 'att').
    Words in brackets are dropped, unless parens=True ('Nestlé (Malaysia) Berhad' -> ['nestle',
    'malaysia']): they tell namesakes apart, so the index keeps both forms. Words that are only
    digits (par values, 'Series 1', 'Navne-Aktier DK 10') are dropped: they are noise in a name.
    """
    s = _clean(name)
    return _words_of(re.sub(r"[()]", " ", s) if parens else re.sub(r"\(.*?\)", " ", s))


def _clean_query(query: str | None) -> tuple[str, str]:
    """Strip decoration around a ticker -> (cleaned query, note for the user, '' when unchanged).

    '$AAPL', 'AAPL,' and 'NASDAQ:AAPL' are read as 'AAPL'. Names are not touched: only a trailing
    comma / semicolon / colon / quote, a leading '$' and a leading 'EXCHANGE:' are removed.
    """
    q = (query or "").strip()
    c = q.strip(_DECORATION).lstrip("$").strip(_DECORATION)
    m = _EXCHANGE_PREFIX.match(c)
    if m:
        c = m.group(1)
    return (c, f"read as {c if ' ' in c else c.upper()}") if c and c != q else (q, "")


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


_LEGAL_LONG = tuple(sorted(t for t in _LEGAL_TOKENS if len(t) >= 6))      # corporation, holdings, limited ...


def _misspelled_legal_word(word: str) -> bool:
    """'corportion' for 'corporation': a legal suffix with a typo says nothing about the company."""
    return len(word) >= 6 and any(abs(len(word) - len(t)) <= 1 and edit_distance_within(word, t, 1)
                                  for t in _LEGAL_LONG)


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


@dataclass
class _Ranked:
    """The matches of one query and how each was reached (internal)."""

    query: str = ""                                         # the query without decoration, cut to MAX_QUERY_CHARS
    rows: list[int] = field(default_factory=list)           # matching company rows, best first
    tier_of: dict[int, int] = field(default_factory=dict)   # row -> best tier
    typed: dict[int, str] = field(default_factory=dict)     # row -> the listing the user typed (tier 0)
    by_name: dict[int, int] = field(default_factory=dict)   # row -> best tier reached through the company NAME
    roots: set[int] = field(default_factory=set)            # rows reached as a ticker without exchange suffix
    full: list[int] = field(default_factory=list)           # rows whose complete name is the query
    full_wins: bool = False                                 # the query spells more than the short name
    note: str = ""                                          # how the query was read, for the user
    digits: bool = False                                    # the query is a number alone
    numbers: bool = False                                   # the query has digit words, which never match names
    too_long: bool = False                                  # more than MAX_WORDS words or MAX_QUERY_CHARS characters


class NameIndex:
    """Normalized names and tickers of every company in the universe, built once."""

    def __init__(self, universe: Universe):
        comp = universe.companies
        self.symbols: list[str] = [str(s) for s in comp.index]
        self.names: list[str] = [str(n) for n in comp["name"]]
        # Exchange, country and size repeat across thousands of rows: one string object each.
        self.exchanges = [None if pd.isna(v) else sys.intern(str(v)) for v in comp["market"]]
        self.countries = [None if pd.isna(v) else sys.intern(str(v)) for v in comp["country"]]
        self.sizes = [None if pd.isna(v) else sys.intern(str(v)) for v in comp["market_cap_category"]]
        self.keys: list[str] = [str(k) for k in comp["company_key"]]
        self._size_rank = [_SIZE_RANK.get(s or "", -1) for s in self.sizes]

        self._tokens: list[tuple[str, ...]] = []        # words of the name, brackets left out
        self._norm: list[str] = []
        self._row_of_symbol = {s: i for i, s in enumerate(self.symbols)}
        self._row_of_key = {k: i for i, k in enumerate(self.keys)}

        self._exact: dict[str, list[int]] = {}          # name, with and without spaces -> rows
        self._by_token: dict[str, list[int]] = {}       # word (bracket words too) -> rows whose name has it
        self._by_root: dict[str, list[int]] = {}        # ticker without exchange suffix -> rows
        self._by_full: dict[str, list[int]] = {}        # complete name, legal suffixes included -> rows
        compact_pairs: list[tuple[str, int]] = []
        for i, name in enumerate(self.names):
            s = _clean(name)
            self._by_full.setdefault(_key_of(s), []).append(i)
            toks = tuple(sys.intern(t) for t in _words_of(re.sub(r"\(.*?\)", " ", s)))
            with_brackets = tuple(sys.intern(t) for t in _words_of(re.sub(r"[()]", " ", s))) if "(" in s else toks
            norm = " ".join(toks)
            self._tokens.append(toks)
            self._norm.append(sys.intern(norm))
            if toks:
                compact_pairs.append(("".join(toks), i))
            for variant in {toks, with_brackets}:        # "nestle", and "nestle malaysia" for the bracket name
                for form in {" ".join(variant), "".join(variant)}:
                    if form:
                        self._exact.setdefault(form, []).append(i)
            for t in set(with_brackets):
                self._by_token.setdefault(t, []).append(i)
            sym = self.symbols[i]
            for root in {sym.split(".", 1)[0], _ROOT_SPLIT.split(sym, 1)[0]}:     # NOVO-B and NOVO
                self._by_root.setdefault(root, []).append(i)
        self._sorted_norm = sorted((n, i) for i, n in enumerate(self._norm) if n)
        self._sorted_compact = sorted(compact_pairs)
        self._vocab = sorted(self._by_token)
        self._vocab_by_len: dict[int, list[str]] = {}
        for v in self._vocab:
            self._vocab_by_len.setdefault(len(v), []).append(v)
        self._typo_cache: dict[str, tuple[str, ...]] = {}

        # Other listings of each company: every ticker resolves; the US line is offered as a suggestion.
        al = universe.aliases
        self._alias_key = {str(s): sys.intern(str(k)) for s, k in zip(al.index, al["company_key"])}
        self._alias_isin = {str(s): v for s, v in zip(al.index, al["isin"]) if isinstance(v, str)}
        self._alias_market = ({str(s): sys.intern(v) for s, v in zip(al.index, al["market"]) if isinstance(v, str)}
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

    def suggestions(self, limit: int = 2500) -> dict[str, str]:
        """{"Company name (TICKER)": ticker} for the largest companies, biggest size bucket first and
        alphabetical inside a bucket: the options of the search box, which filters them as the user
        types. A small universe is returned whole. Any other company is still found by typing its
        name or ticker (``resolve``)."""
        order = sorted(range(len(self.symbols)), key=lambda i: (-self._size_rank[i], self.names[i].lower()))
        out: dict[str, str] = {}
        for i in order[:limit]:
            out.setdefault(f"{self.names[i]} ({self.symbols[i]})", self.symbols[i])
        return out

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

    def _near_words(self, w: str) -> tuple[str, ...]:
        """Vocabulary words within the typo budget of `w` (itself included when it is one), memoised.
        Only words of a nearby length are compared, so the scan is a small slice of the vocabulary."""
        k = typo_budget(w)
        if not k:
            return (w,)
        hit = self._typo_cache.get(w)
        if hit is None:
            hit = tuple(v for n in range(len(w) - k, len(w) + k + 1) for v in self._vocab_by_len.get(n, ())
                        if edit_distance_within(w, v, k))
            if len(self._typo_cache) >= TYPO_CACHE_SIZE:
                self._typo_cache.clear()
            self._typo_cache[w] = hit
        return hit or (w,)

    def _ranked(self, query: str) -> _Ranked:
        """Every matching company row, best first, with how each was reached (see _Ranked).

        The name tier is kept apart from the overall tier because a company can match through its
        ticker and, less well, through its name ("ferr" = ticker FERR.BA, and the start of "Ferrum").
        """
        out = _Ranked()
        q_raw, out.note = _clean_query(query)
        if len(q_raw) > MAX_QUERY_CHARS:
            q_raw, out.too_long = q_raw[:MAX_QUERY_CHARS], True
        out.query = q_raw
        if not q_raw:
            return out
        tier_of, typed_listing, by_name = out.tier_of, out.typed, out.by_name

        def add(rows, tier, name=True):
            for r in rows:
                if name and tier < by_name.get(r, 99):
                    by_name[r] = tier
                if r not in tier_of or tier < tier_of[r]:
                    tier_of[r] = tier

        ticker = q_raw.upper()
        row = self._row_of_ticker(ticker)
        class_form = _CLASS_TICKER.match(ticker)
        if row is None and class_form:                       # BRK.B, BRK B -> BRK-B
            alt = f"{class_form[1]}-{class_form[2]}"
            row = self._row_of_ticker(alt)
            if row is not None:
                ticker = alt
                out.note = "; ".join(p for p in (out.note, f"read as the class ticker {alt}") if p)
        if row is not None:
            add([row], TIER_TICKER, name=False)
            typed_listing[row] = ticker
        if "." not in ticker and " " not in ticker:
            roots = self._by_root.get(ticker, ())
            add(roots, TIER_PREFIX, name=False)              # NESN -> NESN.SW, BRK -> BRK-A
            out.roots.update(roots)
        out.digits = bool(_DIGITS.fullmatch(q_raw))

        # The complete name as typed ("Metro AG", "1&1 AG"): exactly one company has it, or several do.
        # This needs no "enough to go on" test: it is the whole name, not a generic word.
        if not out.too_long and not out.digits:
            fk = _key_of(_clean(q_raw))
            out.full = self._by_full.get(fk, [])
            add(out.full, TIER_EXACT)
            out.full_wins = bool(out.full)

        words_all = search_tokens(q_raw, parens=True)
        # Enough to go on: a word of 2+ characters with a letter that is not a legal / generic word
        # ("at&t" and "p&g" count through their letters together). Never digits, never "holdings".
        real = [w for w in words_all if w not in _LEGAL_TOKENS and any(c.isalpha() for c in w)]
        if any(len(w) >= 2 for w in real) or sum(c.isalpha() for w in real for c in w) >= 2:
            out.numbers = bool(_DIGIT_WORD.search(fold(q_raw)))
            out.too_long = out.too_long or len(words_all) > MAX_WORDS
            words = words_all[:MAX_WORDS]
            norm, compact = " ".join(words), "".join(words)
            # The short form of a name ("metro") is a weaker claim than the complete one ("Metro AG").
            out.full_wins = out.full_wins and _key_of(_clean(q_raw)) != norm
            # Initials ("p&g"): a name is only found if it is exactly that; anything looser is junk.
            initials = len(words) > 1 and all(len(w) == 1 for w in words)

            def primary(rows):
                """A bracket word alone is no match: some word must be in the name proper."""
                return [r for r in rows if any(t.startswith(w) for t in self._tokens[r] for w in words)]

            add(self._exact.get(norm, ()), TIER_EXACT)
            add(self._exact.get(compact, ()), TIER_EXACT)
            if not initials:
                add(self._prefix_rows(self._sorted_norm, norm + " "), TIER_PREFIX)
                add(primary(self._rows_with_all([[w] for w in words])), TIER_WORDS)
            if len(compact) >= MIN_PARTIAL_CHARS and not initials:
                add(self._prefix_rows(self._sorted_norm, norm), TIER_PARTIAL)          # "ferr", "coca co"
                if len(words) > 1:
                    add(self._prefix_rows(self._sorted_compact, compact), TIER_PARTIAL)  # "cocacola"
                # every word present, the last one still being typed ("louis vuit")
                last = self._vocab_prefix(words[-1]) if len(words[-1]) >= MIN_PARTIAL_CHARS else [words[-1]]
                add(primary(self._rows_with_all([[w] for w in words[:-1]] + [last])), TIER_PARTIAL)
            if row is None and not initials and not out.too_long and (not by_name or min(by_name.values()) > TIER_WORDS):
                # Typos: only when no name matched as typed and no ticker was typed exactly, so a
                # correct spelling is never "corrected".
                # A misspelled legal word ("corportion") says nothing about the company: it is skipped.
                options = [list(self._near_words(w)) for w in words
                           if w in self._by_token or not _misspelled_legal_word(w)]
                if options:
                    near = set().union(*options)
                    # a bracket word alone is no match here either: one of the words is in the name proper
                    add([r for r in self._rows_with_all(options) if near.intersection(self._tokens[r])], TIER_TYPO)

        def order(r: int):
            return (tier_of[r], -self._size_rank[r], len(self._norm[r]), self._norm[r], self.symbols[r])

        out.rows = sorted(tier_of, key=order)
        return out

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
        rk = self._ranked(query)
        return self._suggestions(rk.rows, rk.tier_of, rk.typed, limit)

    def resolve(self, query: str, limit: int = 8) -> Resolution:
        """Decide what to run for a query: see the resolution rule in the module docstring."""
        q = (query or "").strip()
        rk = self._ranked(q)
        rows, tier_of, by_name, size = rk.rows, rk.tier_of, rk.by_name, self._size_rank

        def listing(first: tuple[int, ...] = ()) -> tuple[Match, ...]:
            order = [*first, *(r for r in rows if r not in first)]      # the rows to compare come first
            return tuple(self._suggestions(order, tier_of, rk.typed, limit))

        def why(text: str) -> str:
            return f"{text}, {rk.note}" if rk.note else text

        def ambiguous(reason: str, *first: int) -> Resolution:
            return Resolution(q, "ambiguous", None, None, listing(first), reason)

        def resolved(row: int, reason: str) -> Resolution:
            matches = listing((row,))
            return Resolution(q, "resolved", matches[0].symbol, matches[0], matches, why(reason))

        if not rows:
            if (TICKER_SHAPE.match(rk.query.upper()) and not rk.digits and not rk.too_long
                    and not all(t in _LEGAL_TOKENS for t in _key_of(_clean(rk.query)).split())):
                # Looks like a ticker we don't know: pass it on, the screen explains if it can't be used.
                return Resolution(q, "resolved", rk.query.upper(), None, (), why("ticker not in the company list"))
            return Resolution(q, "none", reason=f"No company or ticker matches '{q}'. Try the company's "
                                                "official name or its ticker.")

        top = rows[0]

        def bigger_name_rival(worst_tier: int) -> int | None:
            """A different company whose NAME matches (at `worst_tier` or better) and that sits in a
            higher size bucket than the top hit: the more likely meaning of the query."""
            return next((r for r in rows if r != top and by_name.get(r, 99) <= worst_tier
                         and size[r] > size[top]), None)

        if tier_of[top] == TIER_TICKER:
            # A ticker is used as typed, unless the same word names a larger company, or is the
            # exact full name of an equally large one.
            rival = bigger_name_rival(TIER_PREFIX)
            if rival is None and "." not in rk.query:      # "TOU.AX" is not the name "Touax"
                rival = next((r for r in rk.full if r != top), None)
            if rival is not None:
                return ambiguous(f"'{q}' is the ticker of {self.names[top]} and also the name of "
                                 f"{self.names[rival]}.", top, rival)
            return resolved(top, "ticker")

        if rk.digits:
            # A number alone is at best the ticker root of one company (7203 -> 7203.T).
            if len(rows) == 1:
                return resolved(top, "matched as a ticker without its exchange suffix")
            return ambiguous(f"'{q}' is the ticker (without exchange suffix) of several companies.")

        if tier_of[top] not in AUTO_RESOLVE_TIERS:
            return ambiguous(f"No exact match for '{q}'. Did you mean one of these?")

        named = by_name.get(top, 99) <= TIER_WORDS
        if len(rk.full) > 1:
            return ambiguous(f"Several companies are called exactly '{q}'.", *rk.full)
        if rk.full_wins:
            # The complete legal name typed in: the one company that has it, not a larger namesake.
            top, named = rk.full[0], True
        elif rk.too_long:
            return ambiguous(f"'{q[:40]}...' is longer than a company name. Did you mean one of these?")
        elif rk.numbers:
            return ambiguous(f"Numbers are ignored when matching names, so '{q}' could mean several companies.")

        if named:
            # A company whose ticker (without suffix) is the same letters, in the same or a higher size
            # bucket than the name hit ("VOW": a micro cap named Vow, or Volkswagen = VOW.DE).
            rival = next((r for r in rows if r in rk.roots and r != top and size[r] >= size[top]), None)
            if rival is not None:
                return ambiguous(f"'{q}' is the name of {self.names[top]} and also the ticker of "
                                 f"{self.names[rival]}.", top, rival)
        else:
            # Matched only as a ticker without its exchange suffix: fine unless a larger company's
            # name starts with the same letters.
            rival = bigger_name_rival(TIER_PARTIAL)
            if rival is not None:
                return ambiguous(f"'{q}' is the ticker of {self.names[top]}, and the name of "
                                 f"{self.names[rival]} starts with it.", top, rival)
        if rk.full_wins:
            return resolved(top, "company name")
        if named and bigger_name_rival(TIER_WORDS) is not None:
            # A larger company has the word elsewhere in its name ("porsche": the holding company's
            # name starts with it, the carmaker's contains it): the user decides.
            return ambiguous(f"Several companies match '{q}'.")
        same_tier = [r for r in rows if tier_of[r] == tier_of[top]]
        if len(same_tier) == 1 or size[top] > size[same_tier[1]]:
            # One company, or one clearly larger than every other at this level (rows are sorted by size).
            return resolved(top, "company name" if named else "ticker without exchange suffix")
        return ambiguous(f"Several companies match '{q}'.")


def format_matches(matches, numbered: bool = True) -> str:
    """Suggestions as text lines (CLI)."""
    return "\n".join(f"  {i:>2}. {m.label}" if numbered else f"  {m.label}" for i, m in enumerate(matches, 1))
