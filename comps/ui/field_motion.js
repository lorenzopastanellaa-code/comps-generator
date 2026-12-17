// The two samples share a scale and row order. Plotly can replace the SVG on a
// Streamlit rerun, so a CSS transition on the old path alone cannot bridge them.
(function () {
  const doc = document, reduce = matchMedia('(prefers-reduced-motion: reduce)');
  if (window.__fieldMotion || !Element.prototype.animate) return;
  window.__fieldMotion = true;
  const root = '.st-key-ferrari';
  const active = new Set();
  let last, pending, selectedRow;
  function stop() {
    active.forEach(a => a.cancel());
    active.clear();
  }
  reduce.addEventListener('change', stop);

  // Reveal results once, including sections mounted later by Streamlit.
  // Leave the document visible if observers or animations are unavailable.
  if ('IntersectionObserver' in window) {
    const seen = new WeakSet();
    const reveals = new Set();
    const targets = '.c-tp-cell,.c-tp-v,.c-strip-dot,.c-steps li,[data-testid="stMetricValue"],' +
      '.c-table-wrap tbody tr:nth-child(-n+8),[data-testid="stMain"] [data-testid="stDownloadButton"]';
    const observer = new IntersectionObserver(entries => {
      let order = 0;
      for (const {target, isIntersecting} of entries) {
        if (!isIntersecting) continue;
        observer.unobserve(target);
        if (reduce.matches || !target.isConnected) continue;
        const motion = target.animate(
          [{opacity:.25, translate:'0 10px'}, {opacity:1, translate:'0 0'}],
          {duration:260, delay:Math.min(order++, 6)*32, easing:'cubic-bezier(.22,1,.36,1)', fill:'backwards'}
        );
        reveals.add(motion);
        motion.onfinish = motion.oncancel = () => reveals.delete(motion);
      }
    });
    function track(node, added) {
      if (node.nodeType !== 1 || node.namespaceURI !== 'http://www.w3.org/1999/xhtml') return;
      const matches = node.querySelectorAll(targets);
      for (const el of node.matches(targets) ? [node, ...matches] : matches) {
        if (!added) {
          observer.unobserve(el);
        } else if (!seen.has(el)) {
          seen.add(el);
          observer.observe(el);
        }
      }
    }
    track(doc.body, true);
    new MutationObserver(changes => {
      for (const change of changes) {
        for (const node of change.removedNodes) track(node, false);
        for (const node of change.addedNodes) track(node, true);
      }
    }).observe(doc.body, {subtree:true, childList:true});
    reduce.addEventListener('change', () => reveals.forEach(a => a.cancel()));
  }

  function play(el, from, to, delay = 0) {
    const animation = el.animate([from, to], {
      duration: 280, delay, easing: 'cubic-bezier(.22,.7,.25,1)', fill: 'backwards'
    });
    active.add(animation);
    animation.onfinish = animation.oncancel = () => active.delete(animation);
    return animation;
  }

  // One readout for keyboard, touch and pointer. Never change the valuation
  // or make a Streamlit request when inspecting a different row.
  function inspect(index) {
    const field = doc.querySelector(root);
    const select = field?.querySelector('.compare select');
    if (!select || 0 > index || index >= select.options.length) return;
    selectedRow = index;
    select.selectedIndex = index;
    // The guide follows the inspected row, even when the range itself moves.
    const plot = field.querySelector('.js-plotly-plot');
    const tick = plot?.querySelectorAll('.scatterlayer .point')[index];
    if (tick) {
      const box = tick.getBoundingClientRect();
      plot.style.setProperty('--guide-y', (box.y + box.height/2 - plot.getBoundingClientRect().y) + 'px');
      plot.classList.add('has-guide');
    }
    for (const selector of ['.compare .pair', '.barlayer path', '.scatterlayer .point']) {
      field.querySelectorAll(selector).forEach((el,i) =>
        el.classList.toggle(selector === '.compare .pair' ? 'active' : 'inspected', i === index));
    }
  }
  doc.addEventListener('change', e => {
    if (e.target.matches(root+' .compare select')) inspect(e.target.selectedIndex);
  });
  function point(e) {
    const plot = e.target.closest(root+' .js-plotly-plot');
    if (!plot) return;
    const ticks = plot.querySelectorAll('.scatterlayer .point');
    for (const [i,tick] of ticks.entries()) {
      const rect = tick.getBoundingClientRect();
      if (20 > Math.abs(e.clientY - rect.y - rect.height/2)) {
        if (doc.querySelector(root+' .compare select')?.selectedIndex !== i) inspect(i);
        break;
      }
    }
  }
  doc.addEventListener('pointermove', e => { if (e.pointerType === 'mouse') point(e); });
  doc.addEventListener('pointerup', point);

  function draw() {
    pending = false;
    const plot = doc.querySelector(root + ' .js-plotly-plot');
    if (!plot) return;
    const bars = [...plot.querySelectorAll('.barlayer .point path')];
    const ticks = [...plot.querySelectorAll('.scatterlayer .point')];
    if (!bars.length || bars.length !== ticks.length) return;
    if (selectedRow !== undefined) inspect(selectedRow);
    // Use SVG coordinates, independent of scrolling and the position of the panel.
    if (ticks.some(t => !t.transform.baseVal.numberOfItems)) return;
    const rows = bars.map((bar,i) => {
      const {x,width} = bar.getBBox();
      const mid = ticks[i].transform.baseVal.getItem(0).matrix.e;
      return {x,width,mid};
    });
    if (rows.some(row => !row.width)) return;
    const before = last;
    const width = plot.clientWidth;
    if (before?.width === width && before.rows.length === rows.length &&
        before.rows[0].mid === rows[0].mid) return;
    last = {width, rows};
    if (reduce.matches) return;
    if (before && (before.width !== last.width || before.rows.length !== rows.length)) return;
    // A quick reversal starts from the visible position of the prior transition.
    const starts = before?.rows.map(row => {
      const t = row.animation?.effect.getComputedTiming().progress ?? 1;
      const at = k => row.start[k] + t * (row[k] - row.start[k]);
      return t === 1 ? {x:row.x, width:row.width, mid:row.mid}
                     : {x:at('x'), width:at('width'), mid:at('mid')};
    });
    stop();
    rows.forEach(({x,width,mid},i) => {
      const old = starts?.[i];
      rows[i].start = old || {x:mid, width:0, mid};
      const delay = old ? 0 : i * 22;
      // Open each range from its own median. On a switch, move both ends and
      // the median together. The dashed market line is never animated.
      const offset = (old ? old.x : mid) - x;
      const scale = old ? old.width / width : 0;
      rows[i].animation = play(bars[i], {transform: 'translateX('+offset+'px) scaleX('+scale+')'},
                    {transform: 'translateX(0px) scaleX(1)'}, delay);
      if (old) play(ticks[i], {translate:(old.mid-mid)+'px 0'}, {translate:'0px 0'});
    });
  }
  // Coalesce Plotly's writes before paint. No polling, timers or idle loop.
  function schedule() {
    if (!pending) {
      pending = true;
      queueMicrotask(draw);
    }
  }
  new MutationObserver(records => {
    for (const record of records) {
      const node = record.target;
      if (node.nodeType === 1 && node.closest(root) &&
          (node.closest('.barlayer,.scatterlayer') ||
           [...record.addedNodes].some(el => el.matches?.('.compare') || el.querySelector?.('.compare')))) {
        schedule();
        break;
      }
    }
  }).observe(doc.body, {subtree:true, childList:true, attributes:true, attributeFilter:['d','transform']});
  schedule();
})();
