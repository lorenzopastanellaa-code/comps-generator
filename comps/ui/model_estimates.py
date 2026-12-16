"""Optional, explicitly separate model values when market data cannot be retrieved."""
import streamlit as st

from comps import model_estimates as models


@st.cache_data(ttl=3600, max_entries=128, show_spinner=False)
def estimates(listings):
    return models.fetch(listings)


def render(ticker, companies):
    listings = models.cohort(companies, ticker)
    if not listings or listings[0][0] != models.symbol(ticker):
        return
    st.caption("An independent model may cover this listing. Estimates are model outputs. "
               "Closing prices and trading multiples are unavailable.")
    if not st.toggle("Compare model estimates", key="estimates_" + ticker):
        return
    with st.spinner("Checking exact listings and currencies…"):
        try:
            values = estimates(listings)
        except (OSError, ValueError, TypeError, KeyError):
            st.warning("The model feed is unavailable.")
            return
    target = values.get(listings[0][0])
    if not target:
        st.info("No model estimate matched this exact listing and currency.")
        return
    st.subheader(f"{target['Company']} · {target['Listing']}")
    st.caption(f"Source · [fairvalue-calculator.com]({models.SOURCE}/developers) · "
               f"[CC BY 4.0]({models.LICENSE}) · Model date {target['As of']:%d %b %Y}")
    st.metric("Model value per share", f"{target['Currency']} {target['Model value']:,.2f}")
    st.caption("Company estimates are shown individually. Per-share amounts cannot be averaged across "
               "companies. No market price or peer-implied range is calculated here.")
    peers = [values[symbol] for symbol, _ in listings[1:] if symbol in values
             and values[symbol]["As of"] == target["As of"]]
    if peers:
        st.caption("Same industry, currency and date. The initial screen prioritises similar company "
                   "size and country. Only exact listing matches with published values are shown.")
        options = {r["Listing"]: r for r in peers}
        selected = st.multiselect("Model comparison peers", list(options), default=list(options)[:10],
                                  format_func=lambda key: options[key]["Company"] + " · " + key)
        peers = [options[s] for s in selected]
    else:
        st.caption("No matching peer estimates on this date.")
    rows = [target, *peers]
    st.dataframe(rows, hide_index=True, width="stretch")
    st.download_button("Download model estimates", models.workbook(rows),
                       file_name=f"{ticker}_model_estimates_{target['As of']}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       on_click="ignore")
