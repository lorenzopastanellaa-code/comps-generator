# What makes a valuation reproducible?

Three problems can look like a broken company search.

* **Availability** is the issue when a known symbol gets a refusal or a timeout.
* **Data completeness** is the issue when the quote arrives but a statement or bridge input is absent.
* **Reconciliation** is the issue when the same inputs produce different figures across the interface and workbook.

The clearest reproduced defect concerned completeness. D-011 and the original tests deliberately treated missing debt as zero. The uncached three-company smoke run succeeded, so it cannot establish a recurring Yahoo outage.

## Terms ranked by their effect on the implementation

| Term and meaning | Where it matters | What to ask an agent to do |
|---|---|---|
| 1. [Provenance](https://www.w3.org/TR/prov-dm/) records where a result came from and which processing produced it. | Yahoo quote, peer selection and FX | Distinguish the quote date, FX date and retrieval time in every export. |
| 2. [Formula recalculation](https://support.microsoft.com/en-us/office/change-formula-recalculation-iteration-or-precision-in-excel-73fc7dac-91cf-4d36-86e8-67124f6bcce4) evaluates spreadsheet formulas after inputs change. | Missing bridge inputs and editable weights | Change a blue input, recalculate and compare the affected statistics and prices with Python. |
| 3. [Stale-if-error](https://www.rfc-editor.org/rfc/rfc5861) allows older content to be served after an upstream failure. | Last successful workbook | Offer a separately dated archive download and keep expired quotes out of a new calculation. |
| 4. [Fixtures](https://docs.pytest.org/en/stable/how-to/fixtures.html) supply repeatable test inputs and setup. | Ferrari comparison | Hold the quote and conversion rates fixed while changing only the peers. |
| 5. [Mocking](https://playwright.dev/python/docs/network) substitutes controlled responses for external calls. | 403, 429 and timeouts | Inject failures at the Python provider boundary and test Yahoo separately. |
| 6. [Download events](https://playwright.dev/python/docs/downloads) signal a browser file transfer. | Excel handoff | Arm expect_download before clicking and reconcile the saved bytes. |
| 7. [Reflow](https://www.w3.org/TR/WCAG22/) keeps content usable when available width shrinks. | Phone layout | Test the main scroll width at 375 and 390 pixels and isolate table scrolling. |
| 8. [Focus visible](https://www.w3.org/TR/WCAG22/) lets keyboard users see which control will receive input. | Peer switch and export | Navigate by keyboard, inspect the focus outline and activate the switch. |

## Lessons from nearby fields

**HTTP caching** supplies stale-if-error and explicit freshness boundaries. A valuation has dependencies across companies, so the safe unit of fallback here is a finished workbook. Serving one expired input can silently mix valuation dates.

**Scientific computing** supplies provenance, fixtures and reproducible comparisons. A frozen experiment isolates the peer-set effect. It cannot validate today's data or establish whether a luxury company is economically comparable to Ferrari.

**Accessibility engineering** supplies reflow and visible focus. A wide financial grid needs two-dimensional navigation, while a quote, its source and the download action can fit in one column.

A further risk is **reproducibility after sharing**. A URL replays a screen against available data. A dated workbook preserves a particular result. Retain the workbook for review, especially after hand edits or changes to weights. The automatic screen can change with the universe, ownership flags and business-description vectors.

## Rewritten brief

Build a reproducible trading-comps workflow on the existing Streamlit engine. Preserve quote and FX provenance, classify provider failures, and use stale-if-error only for identifiable archived workbooks. Show Ferrari on a fixed scale with recorded inputs and two peer populations. Make exclusions, reporting units, local share prices and uncertainty legible. Preserve reflow, keyboard focus and the product mark on saved shortcuts. Use provider fixtures and a separate uncached smoke run. Capture browser download events and reconcile recalculated formulas with the same Python inputs, including missing claims and changes to weights.
