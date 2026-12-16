"""Optional third-party model comparison. No quotes, inferred prices or blended values."""
import csv
from datetime import date
from io import BytesIO, StringIO
import math
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SOURCE = "https://www.fairvalue-calculator.com"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
SUFFIXES = {"DE": "XETRA", "L": "LSE", "T": "TSE", "TO": "TO", "AX": "AU"}


def symbol(ticker):
    root, _, suffix = ticker.partition(".")
    return root + "." + SUFFIXES.get(suffix, suffix or "US")


def parse(payload, expected, today):
    models = {}
    for row in csv.DictReader(StringIO(payload.decode("utf-8-sig"))):
        code = row["symbol"]
        if code not in expected or row["currency"] != expected[code]:
            continue
        try:
            asof = date.fromisoformat(row["as_of"])
            estimate = float(row["fair_value"])
        except (ValueError, TypeError):
            continue
        if not math.isfinite(estimate) or estimate <= 0 or asof > today:
            continue
        models[code] = {"Listing": code, "Company": row["company"], "Currency": row["currency"],
                        "Model value": estimate, "Model assessment": row["valuation"], "As of": asof}
    return models


def fetch(listings):
    if not 1 <= len(listings) <= 50 or any(not re.fullmatch(r"[A-Z0-9.-]{1,24}", s) for s, _ in listings):
        raise ValueError("Invalid listing set")
    url = SOURCE + "/fair-value.csv?" + urlencode({"s": ",".join(s for s, _ in listings)}, safe=",")
    with urlopen(Request(url, headers={"User-Agent": "GlobalTradingComps/1.0"}), timeout=12) as res:
        return parse(res.read(300000), dict(listings), date.today())


def cohort(companies, ticker):
    if ticker not in companies.index:
        return ()
    company = companies.loc[ticker]
    other = companies.loc[(companies.industry == company.industry)
                          & (companies.currency == company.currency)
                          & (companies.index != ticker)]
    ordered = other.assign(same_size=other.market_cap_category == company.market_cap_category,
                           same_country=other.country == company.country).sort_values(
                               ["same_size", "same_country"], ascending=False, kind="stable")
    return tuple((symbol(t), str(company.currency)) for t in [ticker, *ordered.index[:24]]
                 if re.fullmatch(r"[A-Z0-9.-]{1,24}", symbol(t)))


def workbook(rows):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    book = Workbook()
    sheet = book.active
    sheet.title = "Model estimates"
    sheet.append(["Model estimates only", "No market quotes or peer-implied prices"])
    sheet.append(["Source", SOURCE, "CC BY 4.0", LICENSE])
    sheet["B2"].hyperlink = SOURCE
    sheet["D2"].hyperlink = LICENSE
    sheet.append(["Selection", "Same industry and currency. Original provider estimates."])
    sheet.append(list(rows[0]))
    for row in rows:
        sheet.append(list(row.values()))
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    for col in "ABCDEF":
        sheet.column_dimensions[col].width = 53 if col == "B" else 24
    for cell in sheet[4]:
        cell.font = Font(bold=True, color="F0D294")
        cell.fill = PatternFill("solid", fgColor="101A26")
    sheet.freeze_panes = "B5"
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()
