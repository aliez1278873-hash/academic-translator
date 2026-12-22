// Disposable Electron renderer only. Keep events at state changes plus a per-frame index.
async ({id, ms}) => {
  const section = document.querySelector('[data-block="' + id + '"]')
  const el = section.querySelector(':scope>div>div')
  const paper = section.closest('.translation-paper')
  const viewport = section.closest('[data-reader-scroll]')
  const began = performance.now(), requests = rows.length, events = [], ticks = []
  let ro = 0, frame = 0, last, toggles = 0, fonts = 0, heights = 0
  const range = document.createRange()
  range.selectNodeContents(el)
  function read(origin) {
    const s = getComputedStyle(el), rect = el.getBoundingClientRect()
    const port = viewport.getBoundingClientRect()
    const next = {
      computed: s.fontSize, written: el.style.fontSize, lineHeight: s.lineHeight,
      transition: s.transitionDuration, width: el.scrollWidth, height: el.offsetHeight,
      available: [section.style.width,section.style.height], cut: el.parentElement.style.height,
      button: !!section.querySelector(':scope>.paper-action'), status: document.fonts.status,
      overflow: el.offsetHeight > parseFloat(section.style.height)+.5 || el.scrollWidth > parseFloat(section.style.width)+1,
      lines: Array.from(range.getClientRects(),r=>[r.width,r.height,r.y-rect.y]),
      scale: paper.querySelector('.paper-typeset').style.transform,
      notice: paper.querySelector('.paper-notice')?.textContent,
      connected: el.isConnected, visible: rect.bottom>port.top && rect.top<port.bottom && rect.right>port.left && rect.left<port.right,
    }
    if (last) {
      toggles += Number(last.button !== next.button)
      fonts += Number(last.computed !== next.computed)
      heights += Number(last.height !== next.height)
    }
    if (JSON.stringify(last)!==JSON.stringify(next))
      events.push({t:performance.now()-began,frame,origin,...next})
    last = next
  }
  const observer = new ResizeObserver(()=>{ro++;read('size')})
  const mutation = new MutationObserver(()=>read('DOM'))
  observer.observe(el)
  mutation.observe(section,{attributes:true,childList:true,subtree:true,characterData:true})
  do {
    await new Promise(requestAnimationFrame)
    frame++
    read('frame')
    ticks.push([+(performance.now()-began).toFixed(2),events.length-1,ro])
  } while(performance.now()-began<ms || frame<30)
  mutation.disconnect()
  observer.disconnect()
  return {id, began, duration:performance.now()-began, frame, ro, toggles, fonts, heights,
    events,ticks, extra:rows.length-requests, text:el.textContent}
}
