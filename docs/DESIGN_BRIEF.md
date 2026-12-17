# Trading desk redesign

Three different failures can look like a broken search.

1. **Provider refusal** means a listing resolves but a request returns HTTP 401 or 403.
2. **Coverage gap** means the source answers but lacks the exact share class, currency or inputs.
3. **Discoverability** means the capability exists but visitors cannot find it without knowing a ticker.

The first issue matters most. The hosted provider refused a valid request, while the Ferrari example and exchange comparisons still worked. In `app.py`, the search route and the available data determine which analysis is possible. The interface should show that distinction before someone mistakes a model value for a quote.

## Vocabulary in order of impact

| Term and working reference | What it means here | Request to give an agent |
|---|---|---|
| [Provenance, W3C PROV](https://www.w3.org/TR/prov-dm/) | A figure has a traceable origin. | Carry the listing, source, currency and date into the workbook. |
| [Stale-if-error, HTTP caching](https://datatracker.ietf.org/doc/html/rfc5861) | A failed refresh can leave an older response usable. | Verify the saved ticker and market date before offering a labelled fallback. |
| [Status messages, WCAG](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html) | A result can be announced without moving focus. | Announce the changed Ferrari valuation when the peer set switches. |
| [Vertical lines, Plotly](https://plotly.com/python/horizontal-vertical-shapes/) | A line pins a benchmark to an axis coordinate. | Share the price scale and keep the market marker fixed across both sets. |
| [Reflow, WCAG](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html) | Narrow layouts rearrange content within the viewport. | Stack the valuation and chart on phones and confine horizontal scrolling to tables. |
| [Tabular figures, CSS](https://developer.mozilla.org/en-US/docs/Web/CSS/font-variant-numeric) | Each digit occupies the same width. | Use tabular figures for prices, spreads and peer multiples. |
| [Focus visible, WCAG](https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html) | Keyboard users can see the active control. | Check the switch and file download with the keyboard. |
| [Reduced motion, CSS](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion) | The operating system can signal a preference for less movement. | Show the final range immediately when requested. |
| [Contrast ratio, WCAG](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) | Relative luminance determines how legible text is on its background. | Keep normal text above 4.5 to 1, including source notes. |

## What transfers from adjacent fields

**HTTP caching** supplies stale-if-error. Finance also needs provenance because retrieval time and trading date can differ. An archived workbook can be internally consistent yet too old for a trade.

**Scientific plotting** supplies a common scale and vertical reference line. Business comparability is a judgment. A percentile interval across selected peers carries no guarantee about the probability of a future price.

## Revised brief

Let a visitor see which sources are available, open a real exchange close or test Ferrari’s sensitivity to peer selection. Keep the benchmark fixed and show the size of the change, with keyboard access and reduced motion. Show the source and date beside the result and in Excel. Preserve the distinction between a close, an archived valuation and an independent estimate. Treat listing mismatches, weekends, missing denominators and spreadsheet formula injection as explicit test cases.
