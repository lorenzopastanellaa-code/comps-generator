# What makes the valuation desk feel alive?

1. **Transition continuity** matters when your eye loses the old value during a switch. The original chart showed only two positions for each moving part. This is the main problem.
2. **Interaction feedback** matters when pointing at a row leaves you unsure which value you are reading. The highlighted range and paired prices address this.
3. **Ambient motion** means the page moves even when nobody interacts. That would be misleading here. The Ferrari quote is a dated observation.

## What other sites do

The [Highcharts bar race](https://www.highcharts.com/demo/highcharts/bar-race) uses 500 ms linear updates to show time passing. Its [Olympic comparison](https://www.highcharts.com/demo/highcharts/column-comparison) uses an 800 ms update to compare two results. These timings come from the published examples. Ferrari is closer to the second example, but the analyst may switch back immediately. I chose 280 ms with a fast start and a gentle stop. The market line stays put so you can judge the size of the move.

## Vocabulary in order of impact

| Term and meaning | Where it matters | What to ask for |
|---|---|---|
| 1. [Interpolation](https://d3js.org/d3-transition) fills in positions between known values. | The moving field | Move both endpoints and the median on the same scale. |
| 2. [Layout animation](https://motion.dev/docs/react-layout-animations) makes a change in geometry visible using transforms. | Streamlit redraws | Remember the previous SVG geometry across replacement. |
| 3. [Cancellation](https://developer.mozilla.org/en-US/docs/Web/API/Animation/cancel) stops an animation and clears its effects. | Rapid switches | Sample the current position before reversing. |
| 4. [Reduced motion](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion) signals a preference to limit movement. | Accessibility | Show both final states immediately and respect changes during use. |
| 5. [Hover](https://motion.dev/docs/react-hover-animation) gives feedback when a pointer rests over a target. | Exploring multiples | Provide touch and keyboard access to the same prices. |
| 6. [Easing](https://d3js.org/d3-ease) controls how quickly a transition progresses. | The feel of the switch | Decelerate without overshooting a price. |
| 7. [Keyframes](https://developer.mozilla.org/en-US/docs/Web/API/Element/animate) describe the states of an animation. | Moving ranges | Derive the start and end from the measured bars. |
| 8. [Stagger](https://motion.dev/docs/stagger) delays successive starts. | First impression | Open rows 22 ms apart on entry, then move them together on comparison. |

## Lessons from nearby fields

**Sports graphics** uses interpolation to let viewers follow a competitor. Here, keep row order constant because rank changes would make the financial comparison harder.

**Interface design** uses layout animation and cancellation to keep an object under visual control. A valuation has numerical bounds, so avoid the bounce common in playful controls.

**Accessibility engineering** supplies reduced motion and keyboard alternatives to hover. A highlighted bar alone cannot convey two precise euro values. Keep both in text and leave the market date in view.

## Risks and verification

Follow the market marker on both axes. Text wrapping above the chart can move it even with a fixed price scale. Watch for tooltips obscuring another row, interrupted transitions, and changes to Plotly's SVG structure after upgrades. Idle animation costs battery and could suggest a quote feed.

Run `.venv/bin/python scripts/desk_motion.py` from the repository root. Set `DESK_RECORD=1` for a Chromium clip. The check samples visible geometry on animation frames, verifies the final range after a reversal, and exercises the row selector. Counts describe distinct positions in this run and do not measure display refresh rate.

## Rewritten brief

Make the Ferrari comparison easy to follow through a Streamlit redraw. Interpolate ranges and median ticks on a fixed scale with brief ease-out motion. Keep the dated quote stationary. Allow immediate reversal, offer one comparison readout for pointer, touch and keyboard, and honor reduced motion. Verify the movement in Chromium and WebKit and leave the desk still while the reader studies it.
