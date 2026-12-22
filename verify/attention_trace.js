// Injected only in the baseline runner's disposable Electron renderer.
(() => {
  const ids = new WeakMap();
  let nextId = 1;
  function identity(node) {
    if (!node) return null;
    if (!ids.has(node)) ids.set(node, nextId++);
    return ids.get(node);
  }
  function segmentFiber(section) {
    // Read the segment's actual input. Fail explicitly if the packaged React
    // version changes its development-tools representation.
    let fiber = section[Object.keys(section).find(k => k.startsWith('__reactFiber$'))];
    while (fiber && !fiber.memoizedProps?.block) fiber = fiber.return;
    if (!fiber) throw Error('Cannot read source block for ' + section.dataset.block);
    return fiber;
  }
  function props(section) {
    return segmentFiber(section).memoizedProps.block;
  }
  const renders = new WeakMap();
  new MutationObserver(records => {
    for (const r of records) if (r.target.matches('.pdf-page > canvas'))
      renders.set(r.target, (renders.get(r.target) || 0) + 1);
  }).observe(document.documentElement, {subtree:true, attributes:true, attributeFilter:['width','height']});

  function geometry(section) {
    const measure = section.querySelector(':scope > div > div');
    const rect = section.getBoundingClientRect();
    const port = section.closest('[data-reader-scroll]').getBoundingClientRect();
    const source = section.closest('.page-pair').querySelector('.pdf-page > canvas');
    const fiber = segmentFiber(section);
    const component = ids.get(fiber) || ids.get(fiber.alternate) || identity(fiber);
    ids.set(fiber, component);
    if (fiber.alternate) ids.set(fiber.alternate, component);
    return {
      component,
      instance: identity(section), measurementNode: identity(measure), canvas: identity(source),
      canvasResizes: renders.get(source) || 0, font: measure && getComputedStyle(measure).fontSize,
      width: measure?.offsetWidth, height: measure?.offsetHeight, scrollWidth: measure?.scrollWidth,
      available: section.style.height, cut: measure?.parentElement.style.height,
      folded: !!section.querySelector(':scope > .paper-action'),
      inViewport: rect.top < port.bottom && rect.bottom > port.top && rect.left < port.right && rect.right > port.left,
      text: measure && Array.from(measure.childNodes, n => n.nodeName === 'CANVAS' ? '[' + n.getAttribute('aria-label') + ']' : n.textContent).join(''),
    };
  }
  function paper(n) {
    return document.querySelector('.pdf-page[data-page-number="'+n+'"]')?.parentElement.querySelector('.translation-paper');
  }
  window.attentionBaseline = {
    snapshot(n) {
      const host = paper(n);
      return {page:n, notice:host?.querySelector('.paper-notice')?.textContent || '',
        scale:host?.querySelector('.paper-typeset')?.style.transform,
        segments:Array.from(host.querySelectorAll('section'), s => ({
          block:props(s), display:geometry(s), fullText:s.querySelector('dialog p')?.textContent,
          formulaLabels:Array.from(s.querySelectorAll('dialog canvas'), c=>c.getAttribute('aria-label')),
        }))};
    },
    async observe(n, anchors, ms) {
      const targets = anchors.map(prefix => {
        const matches = [...paper(n).querySelectorAll('section')].filter(s=>props(s).text.startsWith(prefix));
        if (matches.length !== 1) throw Error('Ambiguous or absent anchor: '+prefix);
        return matches[0].dataset.block;
      });
      const events = [], inputs = [], started = performance.now();
      const scroll = document.querySelector('[data-reader-scroll]');
      function watchInput(e) {
        inputs.push({t:performance.now()-started, type:e.type, trusted:e.isTrusted});
      }
      const inputTypes = ['keydown', 'pointermove', 'pointerdown', 'wheel', 'touchstart'];
      for (const type of inputTypes) window.addEventListener(type, watchInput, {capture:true,passive:true});
      let frames = 0, frame = 0, longestFrame = 0, lastFrame = started, last;
      function sample(origin) {
        const now = performance.now(), host = paper(n);
        const state = {visible:document.visibilityState, fonts:document.fonts.status,
          scrollTop:scroll.scrollTop, scrollLeft:scroll.scrollLeft,
          scale:host?.querySelector('.paper-typeset')?.style.transform,
          notice:host?.querySelector('.paper-notice')?.textContent || '', targets:{}};
        for (const id of targets) {
          const s = host?.querySelector('[data-block="'+id+'"]');
          state.targets[id] = s ? geometry(s) : null;
        }
        const serial = JSON.stringify(state);
        if (serial !== last) events.push({t:now-started, origin, state});
        last = serial;
      }
      function tick(now) {
        frames++;
        longestFrame = Math.max(longestFrame, now-lastFrame);
        lastFrame = now;
        sample('animation-frame');
        frame = requestAnimationFrame(tick);
      }
      sample('start');
      const observer = new MutationObserver(()=>sample('mutation-batch'));
      observer.observe(document.querySelector('[data-reader-scroll]'), {attributes:true, characterData:true, childList:true, subtree:true});
      const resize = new ResizeObserver(()=>sample('resize'));
      for (const id of targets) resize.observe(paper(n).querySelector('[data-block="'+id+'"] > div > div'));
      frame = requestAnimationFrame(tick);
      await new Promise(r=>setTimeout(r,ms));
      cancelAnimationFrame(frame); observer.disconnect(); resize.disconnect();
      for (const type of inputTypes) window.removeEventListener(type,watchInput,true);
      sample('end');
      return {durationMs:performance.now()-started, started, frames, longestFrame, events, inputs, targets};
    }
  };
})();
