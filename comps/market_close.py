"""Comparable equity ratios from dated exchange closes. Never synthesize balance sheets."""
from dataclasses import dataclass
from datetime import date
from io import BytesIO
import json
import math
import re
from urllib.request import Request, HTTPRedirectHandler, build_opener

TWSE = "https://openapi.twse.com.tw/v1/"
TPEX = "https://www.tpex.org.tw/openapi/v1/"



@dataclass(frozen=True)
class Quote:
    ticker: str
    name: str
    industry: str
    day: date
    currency: str
    price: float
    pe: float | None
    pb: float | None


def positive(value):
    try:
        n = float(value)
    except (ValueError, TypeError):
        return None
    return n if math.isfinite(n) and n > 0 else None


def twse_rows(profile, prices, ratios, suffix=".TW"):
    listings = {r["公司代號"]: r for r in profile}
    closes = {(r["Code"], r["Date"]): positive(r["ClosingPrice"]) for r in prices}
    out = {}
    for row in ratios:
        code, stamp = row["Code"], row["Date"]
        company = listings.get(code)
        price = closes.get((code, stamp))
        if not company or not price or not company.get("產業別") or not re.fullmatch(r"[0-9]{7}", stamp):
            continue
        day = date(int(stamp[:3]) + 1911, int(stamp[3:5]), int(stamp[5:]))
        ticker = code + suffix
        out[ticker] = Quote(ticker, company.get("英文簡稱", "").strip() or code, company["產業別"],
                            day, "TWD", price, positive(row["PEratio"]), positive(row["PBratio"]))
    return out


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _json(url):
    headers = {"Accept": "application/json", "User-Agent": "GlobalTradingComps/1.0"}
    with build_opener(NoRedirect).open(Request(url, headers=headers), timeout=8) as response:
        return json.loads(response.read(5_000_000))


def twse():
    return twse_rows(*(_json(TWSE + endpoint) for endpoint in
                       ("opendata/t187ap03_L", "exchangeReport/STOCK_DAY_ALL", "exchangeReport/BWIBBU_ALL")))


def tpex_rows(profile, prices, ratios):
    return twse_rows(
        ({"公司代號": r["SecuritiesCompanyCode"], "英文簡稱": r["Symbol"],
          "產業別": r["SecuritiesIndustryCode"]} for r in profile),
        ({"Code": r["SecuritiesCompanyCode"], "ClosingPrice": r["Close"], "Date": r["Date"]} for r in prices),
        ({"Code": r["SecuritiesCompanyCode"], "PEratio": r["PriceEarningRatio"],
          "PBratio": r["PriceBookRatio"], "Date": r["Date"]} for r in ratios), ".TWO")


def tpex():
    return tpex_rows(*(_json(TPEX + endpoint) for endpoint in
                       ("mopsfin_t187ap03_O", "tpex_mainboard_quotes", "tpex_mainboard_peratio_analysis")))


def candidates(target, rows):
    # Keep selection independent of the ratios used for valuation.
    return sorted((q for q in rows.values() if q.ticker != target.ticker and q.day == target.day
                   and q.industry == target.industry and q.currency == target.currency), key=lambda q: q.ticker)


def eligible(quote, metric):
    from comps.calc.multiples import DEFAULT_OUTLIER_CAPS
    value = getattr(quote, metric)
    return value if positive(value) and (metric != "pe" or value <= DEFAULT_OUTLIER_CAPS["P/E"]) else None


def compare(target, peers, metric):
    """Price scales in proportion to the multiple at fixed per-share earnings or book value."""
    if (len({q.ticker for q in [target, *peers]}) != len(peers) + 1
            or any((q.day, q.currency, q.industry) != (target.day, target.currency, target.industry) for q in peers)):
        raise ValueError("Only distinct peers from the same industry, market date and currency can be compared.")
    from comps.calc.multiples import summary_stats
    base = getattr(target, metric)
    stats = summary_stats([v for p in peers if (v := eligible(p, metric)) is not None])
    if not positive(base) or stats.n < 3:
        return None
    return tuple(target.price * v / base for v in (stats.p25, stats.median, stats.p75))


def workbook(target, peers, source):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from comps.calc.multiples import DEFAULT_OUTLIER_CAPS

    cap = DEFAULT_OUTLIER_CAPS["P/E"]
    compare(target, peers, "pe")
    book = Workbook()
    sheet = book.active
    sheet.title = "Market close"
    url = TWSE if source == "TWSE" else TPEX
    sheet.append(["Equity multiples", target.ticker, target.day, target.currency])
    sheet.append(["Data by " + source, url])
    sheet["B2"].hyperlink = url
    sheet["C2"] = "Open Government Data License, Taiwan 1.0"
    sheet["C2"].hyperlink = "https://data.gov.tw/license"
    sheet.append(["Daily close. Rounded ratios. At least three eligible peers per method."])
    sheet.append([f"Blank ratios are unavailable or non-positive. Peer P/E above {cap:g}x is excluded."])
    sheet.append(["Symbol", "Company", "Close", "P/E", "P/B", "Eligible P/E", "Eligible P/B"])
    for i, q in enumerate([target, *peers], 6):
        sheet.append([q.ticker, q.name, q.price, q.pe, q.pb])
        for col in "AB":
            sheet[f"{col}{i}"].data_type = "s"
        if i > 6:
            sheet[f"F{i}"] = f'=IF(AND(ISNUMBER(D{i}),D{i}>0,D{i}<={cap}),D{i},"")'
            sheet[f"G{i}"] = f'=IF(AND(ISNUMBER(E{i}),E{i}>0),E{i},"")'
    end = sheet.max_row
    sheet.append(["Implied price", "25th percentile", "Median", "75th percentile"])
    for label, base, col in (("P/E", "D6", "F"), ("P/B", "E6", "G")):
        block = f"{col}7:{col}{end}"
        sheet.append([label] + [
            f'=IF(AND(ISNUMBER({base}),{base}>0,COUNT({block})>=3),C6*PERCENTILE({block},{p})/{base},"NM")'
            for p in (0.25, 0.5, 0.75)])
    for col in "ABCDEFG":
        sheet.column_dimensions[col].width = 38 if col == "B" else 19
    for i in (1, 5, end + 1):
        for cell in sheet[i]:
            cell.font = Font(bold=True, color="F0D294")
            cell.fill = PatternFill("solid", fgColor="101A26")
    for row in sheet.iter_rows(min_row=6):
        for cell in row[1:]:
            cell.number_format = '#,##0.00'
    sheet.freeze_panes = "C7"
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()
