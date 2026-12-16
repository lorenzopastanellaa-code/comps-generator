"""Show reported exchange multiples separately from statement-based valuations."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from comps import market_close as mc


@st.cache_data(ttl=1800, max_entries=2, show_spinner=False)
def quotes(source):
    return mc.twse() if source == "TWSE" else mc.tpex()


def render(ticker):
    source = "TWSE" if ticker.endswith(".TW") else "TPEx"
    url = mc.TWSE if source == "TWSE" else mc.TPEX
    with st.spinner(f"Checking {source} closing prices and multiples…"):
        try:
            rows = quotes(source)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            st.warning(f"{source} daily data is unavailable. No verified close can be shown.")
            return
    target = rows.get(ticker)
    if not target:
        st.warning(f"No matching {source} close and valuation ratios for {ticker}.")
        return
    today = datetime.now(timezone(timedelta(hours=8))).date()
    if target.day > today:
        st.warning("The exchange returned a future date. No valuation is available.")
        return
    st.subheader(f"{target.name} · {ticker}")
    stale = "Stale close · " if (today - target.day).days > 4 else ""
    st.caption(f"{stale}[{source}]({url}) · {target.day:%d %b %Y} close · TWD · "
               "[Taiwan Open Government Data License 1.0](https://data.gov.tw/license)")
    st.metric("Closing price", f"TWD {target.price:,.2f}")
    st.caption("Exchange ratios only. EV, forecasts, currency conversion and global screening filters "
               "are unavailable in this view. The exchange feed is cached for up to 30 minutes.")
    pool = mc.candidates(target, rows)
    if len(pool) < 3:
        st.info("Fewer than three same-industry peers have a close on this date.")
        return
    st.markdown(f"**{len(pool)} peers in exchange industry {target.industry}**")
    st.caption("All companies in the same exchange industry with a matching close date start selected. "
               "Untick a company to exclude it. Missing and non-positive ratios are excluded, "
               "as are peer P/E ratios above 100×.")
    frame = pd.DataFrame([{"Use": True, "Ticker": q.ticker, "Name": q.name, "Close": q.price,
                           "P/E": q.pe, "P/B": q.pb} for q in pool])
    selected = st.data_editor(frame, disabled=list(frame.columns[1:]), hide_index=True,
                              key=f"close_{ticker}_{target.day}", width="stretch", height=290)
    peers = [rows[t] for t in selected.loc[selected["Use"], "Ticker"]]
    if not peers:
        st.info("Select peers to calculate the range.")
        return
    st.subheader("Implied prices · TWD")
    st.caption("Each method scales the closing price by the peer multiple divided by the company's "
               "own multiple. Exchange ratios are rounded. Each range needs three eligible peers.")
    for metric, label in (("pe", "P/E"), ("pb", "P/B")):
        values = mc.compare(target, peers, metric)
        count = sum(mc.eligible(p, metric) is not None for p in peers)
        if values is None:
            reason = "target ratio unavailable" if not getattr(target, metric) else "fewer than three eligible peers"
            st.caption(f"{label} unavailable · {reason}")
        else:
            low, mid, high = values
            st.metric(f"{label} median · {count} peers · target {getattr(target, metric):.2f}×", f"{mid:,.2f}")
            st.caption(f"25th to 75th percentile · {low:,.2f} – {high:,.2f}")
    st.download_button("Download Excel", mc.workbook(target, peers, source),
                       file_name=f"{ticker}_{source}_{target.day}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       type="primary", on_click="ignore")
