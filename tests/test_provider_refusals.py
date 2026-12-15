"""A provider that does not answer is not the same as a ticker that does not exist (D-071).

Offline: the `yfinance` module is replaced by a stand-in whose `Ticker(...).info` returns or raises
whatever the test needs.
"""

import logging
import sys
import types
from types import SimpleNamespace

import pytest

from comps.data import fetch, fx
from comps.data.fetch import UNKNOWN_KEY, DataFetchError, YFinanceProvider, describe_refusal
from comps.peers.select import PeerSelectionError, build_target


class HttpError(Exception):
    """Shaped like the library's HTTP error: it carries the response with its status code."""

    def __init__(self, status: int, text: str = ""):
        super().__init__(f"HTTP Error {status}: ")
        self.response = SimpleNamespace(status_code=status, text=text)


GOOD = {"currentPrice": 50.0, "marketCap": 1.0e11, "currency": "GBp", "shortName": "Test plc"}


@pytest.fixture
def yahoo(monkeypatch):
    """Stand-in for the data library. `answers[ticker]` is a dict to return or an exception to raise."""
    state = SimpleNamespace(answers={}, calls=[], checks=[])

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol

        @property
        def info(self):
            state.calls.append(self.symbol)
            answer = state.answers[self.symbol]
            if isinstance(answer, Exception):
                raise answer
            return answer

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    # The session check makes two real requests; here it only records that it was asked.
    monkeypatch.setattr(YFinanceProvider, "session_check", staticmethod(lambda: state.checks.append(1) or "stubbed"))
    return state


def test_a_refusal_is_not_cached_and_the_reason_is_kept(cache, yahoo):
    yahoo.answers["ULVR.L"] = HttpError(401, '{"finance":{"error":{"description":"Invalid Crumb"}}}')
    p = YFinanceProvider(cache=cache)

    assert p.get_info("ulvr.l") is None
    assert p.screen("ULVR.L") is None
    assert yahoo.calls == ["ULVR.L", "ULVR.L"]                 # asked again: nothing was remembered
    assert cache.get("yf:info:ULVR.L") is None and cache.get(f"{UNKNOWN_KEY}ULVR.L") is None
    assert p.failure_reason("ulvr.l") == "HTTP 401 Invalid Crumb"   # the reason, not the JSON around it

    yahoo.answers["ULVR.L"] = GOOD                              # the provider answers again
    assert p.get_info("ULVR.L") == GOOD
    assert p.failure_reason("ULVR.L") is None
    assert p.get_info("ULVR.L") == GOOD and len(yahoo.calls) == 3   # now served from the cache


def test_a_rate_limit_without_a_response_is_a_refusal_too(cache, yahoo):
    class YFRateLimitError(Exception):
        pass

    yahoo.answers["KO"] = YFRateLimitError("Too Many Requests. Rate limited. Try after a while.")
    p = YFinanceProvider(cache=cache)
    assert p.get_info("KO") is None and p.get_info("KO") is None
    assert len(yahoo.calls) == 2
    assert p.failure_reason("KO").startswith("YFRateLimitError: Too Many Requests")


def test_an_unknown_symbol_is_remembered_so_a_screen_does_not_ask_again(cache, yahoo):
    yahoo.answers["GONE"] = HttpError(404)
    yahoo.answers["NOPRICE"] = {"trailingPegRatio": None}        # answered, but there is no price
    p = YFinanceProvider(cache=cache)

    assert p.get_info("NOPRICE") is None
    assert "incomplete" in p.failure_reason("NOPRICE")
    assert not p.unknown("NOPRICE")
    for ticker in ("GONE",):
        assert p.get_info(ticker) is None and p.get_info(ticker) is None
        assert yahoo.calls.count(ticker) == 1
        assert p.failure_reason(ticker) is None                  # not a refusal: nothing to retry
        assert cache.get(f"{UNKNOWN_KEY}{ticker}") is not None
    assert p.get_info("GONE", refresh=True) is None and yahoo.calls.count("GONE") == 2


def test_an_empty_entry_from_before_the_fix_is_asked_again(cache, yahoo):
    """Old caches hold `{}` for unknown tickers AND for refusals; they cannot be told apart."""
    cache.set("yf:info:AAPL", {})
    yahoo.answers["AAPL"] = GOOD
    p = YFinanceProvider(cache=cache)
    assert p.get_info("AAPL") == GOOD and yahoo.calls == ["AAPL"]


def test_full_download_says_unknown_or_refused(cache, yahoo):
    p = YFinanceProvider(cache=cache)
    yahoo.answers["GONE"] = HttpError(404)
    with pytest.raises(DataFetchError, match="ticker not found"):
        p.get_raw("GONE")
    assert p.failure_reason("GONE") is None

    yahoo.answers["KO"] = HttpError(429, "Too Many Requests")
    with pytest.raises(DataFetchError, match=r"could not download data from Yahoo Finance \(HTTP 429 Too Many Requests\)"):
        p.get_raw("KO")
    assert p.failure_reason("KO") == "HTTP 429 Too Many Requests"
    assert cache.get("yf:raw:KO") is None


def test_refusals_are_logged_once_a_minute_per_kind(cache, yahoo, caplog):
    for ticker in ("A", "B", "C"):
        yahoo.answers[ticker] = HttpError(403, "Forbidden")
    yahoo.answers["D"] = ConnectionError("timed out")
    p = YFinanceProvider(cache=cache)
    with caplog.at_level(logging.WARNING, logger="comps.data.fetch"):
        for ticker in ("A", "B", "C", "D"):
            p.get_info(ticker)
    lines = [r.getMessage() for r in caplog.records if "did not answer" in r.getMessage()]
    assert len(lines) == 2                                       # one per kind, not one per company
    assert "A" in lines[0] and "HTTP 403 Forbidden" in lines[0] and "ConnectionError" in lines[1]
    # ...and ONE session check for the whole burst: it says why the provider refuses this server.
    checks = [r.getMessage() for r in caplog.records if "session check" in r.getMessage()]
    assert checks == ["Yahoo Finance session check: stubbed"] and len(yahoo.checks) == 1


# --- the session check ---------------------------------------------------------------------------

class FakeSession:
    """Answers the cookie request and the token request with what the test sets."""

    def __init__(self, token_status=200, token_text="AbC/dEf.123", cookie_names=("A3",), fail=None):
        self.token_status, self.token_text, self.fail = token_status, token_text, fail
        self.cookies = SimpleNamespace(jar=[SimpleNamespace(name=n) for n in cookie_names])
        self.urls = []

    def get(self, url, **_kwargs):
        self.urls.append(url)
        if self.fail:
            raise self.fail
        if "getcrumb" in url:
            return SimpleNamespace(status_code=self.token_status, text=self.token_text, url=url)
        return SimpleNamespace(status_code=404, text="", url="https://fc.yahoo.com/")


def test_session_check_reports_a_working_session_without_the_token():
    session = FakeSession()
    line = fetch.session_check(session)
    assert line == "cookie request HTTP 404 from fc.yahoo.com (cookies: A3); token request HTTP 200, token received"
    assert "AbC" not in line                                     # the token is never written anywhere
    assert session.urls == ["https://fc.yahoo.com", "https://query1.finance.yahoo.com/v1/test/getcrumb"]


@pytest.mark.parametrize("status, text, expected", [
    (429, "Too Many Requests", "token request HTTP 429, no token: 'Too Many Requests'"),
    (401, '{"finance":{"error":{"description":"Invalid Cookie"}}}', "token request HTTP 401, no token: '{\"finance\""),
    (200, "<html><body>consent</body></html>", "token request HTTP 200, no token: '<html>"),
    (200, "", "token request HTTP 200, no token: ''"),
])
def test_session_check_says_why_there_is_no_token(status, text, expected):
    line = fetch.session_check(FakeSession(token_status=status, token_text=text, cookie_names=()))
    assert "(cookies: none)" in line and expected in line


def test_session_check_never_raises():
    line = fetch.session_check(FakeSession(fail=TimeoutError("timed out")))
    assert line == "could not be completed (TimeoutError: timed out)"


def test_describe_refusal_is_one_short_line():
    assert describe_refusal(HttpError(503, "  upstream\n  unavailable " + "x" * 400)).startswith("HTTP 503 upstream unavailable x")
    assert len(describe_refusal(HttpError(503, "y" * 400))) <= len("HTTP 503 ") + 120
    assert describe_refusal(HttpError(401)) == "HTTP 401"
    assert describe_refusal(TimeoutError()) == "TimeoutError"


def test_provider_errors_are_made_visible_when_the_library_allows_it():
    """The real library: after building a provider its "hide exceptions" switch is off."""
    from yfinance.config import YfConfig

    YfConfig.debug.hide_exceptions = True
    YFinanceProvider.__new__(YFinanceProvider)                   # no side effect without __init__
    assert YfConfig.debug.hide_exceptions is True
    assert fetch._show_provider_errors() is True
    assert YfConfig.debug.hide_exceptions is False


def test_fx_history_treats_a_raised_error_as_no_history(monkeypatch):
    """With errors visible the library raises for a currency pair that does not exist."""
    class Ticker:
        def __init__(self, symbol):
            pass

        def history(self, **_kwargs):
            raise HttpError(404)

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    from datetime import date

    assert fx._yf_history("XXXYYY=X", date(2026, 12, 1), date(2026, 12, 11)) is None


# --- the message the user sees ------------------------------------------------------------------

class OneCompanyUniverse:
    def find(self, ticker):
        return SimpleNamespace(name="Test plc")


def test_target_error_says_the_provider_refused():
    refused = SimpleNamespace(screen=lambda _t: None, failure_reason=lambda _t: "HTTP 401 Invalid Crumb")
    with pytest.raises(PeerSelectionError) as err:
        build_target("ULVR.L", OneCompanyUniverse(), refused, usd=lambda v, c: v)
    assert "Yahoo Finance unavailable (HTTP 401 Invalid Crumb)" in str(err.value)
    assert "Try again later" in str(err.value)


def test_target_error_for_a_company_without_market_data_is_unchanged():
    answered = SimpleNamespace(screen=lambda _t: None, failure_reason=lambda _t: None)
    plain = SimpleNamespace(screen=lambda _t: None)               # a provider without the method
    for provider in (answered, plain):
        with pytest.raises(PeerSelectionError, match="no market data available to size the peer search"):
            build_target("ULVR.L", OneCompanyUniverse(), provider, usd=lambda v, c: v)


@pytest.mark.parametrize("error, calls", [(HttpError(401), 1), (HttpError(403), 1), (HttpError(429), 1),
                                          (TimeoutError(), 2), (HttpError(503), 2)])
def test_retry_budget_and_expired_cache(cache, yahoo, monkeypatch, error, calls):
    from datetime import timedelta

    monkeypatch.setattr(fetch.time, "sleep", lambda _: None)
    cache.set("yf:info:AAPL", GOOD)
    cache.ttl = timedelta(seconds=-1)
    yahoo.answers["AAPL"] = error
    p = YFinanceProvider(cache)
    assert p.screen("AAPL") is None
    assert len(yahoo.calls) == calls
    assert "stale cache ignored" in p.failure_reason("AAPL")
    assert cache.get("yf:info:AAPL", ttl=None) == GOOD


def test_empty_accounts_never_cached_as_success(cache, yahoo):
    yahoo.answers["KO"] = GOOD
    with pytest.raises(DataFetchError, match="incomplete financials"):
        YFinanceProvider(cache).fetch("KO")
    assert cache.get("yf:raw:KO") is None


def test_transport_failure_has_no_http_status():
    assert "HTTP 0" not in describe_refusal(HttpError(0))


def test_refused_fx_stops_before_inverse_pair(cache, monkeypatch):
    from datetime import date

    calls = []

    class Blocked:
        def __init__(self, symbol):
            calls.append(symbol)

        def history(self, **kwargs):
            raise HttpError(403)

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Blocked))
    with pytest.raises(fx.FxError, match="HTTP 403"):
        fx.YFinanceFxProvider(cache).rate("EUR", "USD", date(2026, 12, 11))
    assert calls == ["EURUSD=X"]
