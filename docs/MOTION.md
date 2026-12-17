# Motion on the valuation desk

Three issues can make a site feel static.

1. **Choreography** is missing when the whole screen appears at once. This is the main issue here. The old field already moved, but almost everything around it appeared together.
2. **Interaction feedback** is missing when exploring a control gives no hint about what will change. On mobile the chart starts below the price, so it is easy to miss the effect of a switch.
3. **Ambient motion** is movement while nobody is interacting. A recurring pulse could suggest an incoming quote, which would misrepresent a dated demo.

## Reference observations

I followed the [Awwwards nominees](https://www.awwwards.com/#nominees) on 17 December 2026 in desktop Chromium. On [Sums Lab](https://sumslab.com/) the browser reported opacity and transform animations between 450 and 600 ms on entry, then a 1,800 ms pulse. [Slate](https://slateteams.com/) exposed a 200 ms opacity transition at entry and a 600 ms transform after scrolling. These are samples of animation timings from the browser, not a complete catalogue. [Exosat](https://www.exosat.com/) showed media elements but no active Web Animations in the samples. That API does not measure video or canvas playback.

On this desk, short overlapping entrances carry the rhythm. The longer pause belongs to the reader. A fixed price scale puts the comparison above the fold on a phone.

## Vocabulary in order of impact

| Term and reference | Meaning | Where it applies | What to request |
|---|---|---|---|
| 1. [Stagger, Motion](https://motion.dev/docs/stagger) | Successive elements start at slightly different times. | First impression | Introduce the Ferrari name, ticker and ranges in order. |
| 2. [Intersection Observer, MDN](https://developer.mozilla.org/en-US/docs/Web/API/Intersection_Observer_API) | The browser reports when an element intersects the viewport. | Scrolling | Reveal each visible group of results once. |
| 3. [Hover, Motion](https://motion.dev/docs/react-hover-animation) | A pointer over a control can preview an action. | Peer choice | Preview the alternative price and offer the same information on keyboard focus. |
| 4. [Interpolation, D3](https://d3js.org/d3-transition) | Positions between two known values make a change traceable. | Switching sets | Move the range and its midpoint while the market stays fixed. |
| 5. [Easing, D3](https://d3js.org/d3-ease) | The speed changes during the movement. | Price changes | Slow to a stop without crossing the final price. |
| 6. [Keyframes, MDN](https://developer.mozilla.org/en-US/docs/Web/API/Element/animate) | Defined visual states bound the animation. | New metrics | Reveal a completed result with a small shift and a fade. |
| 7. [Cancellation, MDN](https://developer.mozilla.org/en-US/docs/Web/API/Animation/cancel) | A running animation can be stopped and its effects cleared. | Rapid switches | Start a reversal from the visible position. |
| 8. [Reduced motion, MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion) | The device signals that the user wants less movement. | Accessibility | Show the target state directly and stop ongoing movement. |

## Lessons from nearby fields

**Broadcast graphics** uses stagger and easing to direct attention. Here the reader sets the pace, so the sequence must be interruptible.

**Measurement instruments** use a stable scale for comparing positions. Interpolation helps follow the needle, but the prices in the text must always be real scenario outputs. A pointer preview must leave the workbook unchanged.

## Risks and verification

Keep values readable with scripts disabled, test rapid reversals, avoid moving the benchmark as text wraps, and check the view on narrow phones. Watch for battery use, colour contrast and keyboard focus. A page at rest should not poll for animation work.

Run `python scripts/desk_motion.py` for fixture-based geometry checks and `python scripts/check_hosted_desk.py` against the deployed version. Frame positions measure visible changes, not refresh rate.

## Rewritten brief

Give the first visit a short sequence that leads the eye to the peer-implied price. Show both peer scenarios on a common scale, preview the alternative on hover or focus and commit it on selection. Keep the market reference and the source date stable. Bring results into view once, respect reduced motion and leave the screen still for reading.

## Hosted check on 17 December 2026

Playwright sampled the mobile and desktop price scale during the switch from auto to luxury. Chromium at 1440 px showed 15 distinct positions. WebKit showed 12 at 1440 px and 15 at 390 px. With reduced motion enabled, Chromium at 375 px showed only the two endpoints. The market reference moved less than one pixel in all four checks. The desktop hover preview left the selected price unchanged.

The colour review compared blue ink, graphite and petrol. Graphite keeps the price and its interval in champagne while the search action uses ivory. The smallest measured contrast across the 21 text and background pairs in the theme tests was 5.83 to 1.
