import { createContext, useContext, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { PDFPageProxy } from 'pdfjs-dist';
import { isolateInk, type FormulaInk } from '../../services/formulaInk';
import { restoreFigureEdges } from '../../services/figureRegions';
import type { Box, Formula, LayoutBlock, PageLayout } from '../../services/pageLayout';
import './translationPaper.css';

export interface SegmentResult { text?: string; error?: string }
interface OverflowMeasurement {
  contentWidth: number; contentHeight: number; availableWidth: number; availableHeight: number;
}
interface Props {
  page: PDFPageProxy;
  layout: PageLayout; source: HTMLCanvasElement; scale: number;
  results: Record<string, SegmentResult>; onRetry: (id: string) => void;
  onLocate: (box: Box) => void;
}

const InkContext = createContext<ReadonlyMap<Formula, FormulaInk> | null>(null);
function FormulaImage({ formula, source, ratio, font }: { formula: Formula; source: HTMLCanvasElement; ratio: number; font: number }) {
  const ink=useContext(InkContext)?.get(formula);
  const ref = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const c = ref.current!;
    if (ink) {
      c.width=ink.image.width; c.height=ink.image.height;
      c.getContext('2d')?.drawImage(ink.image,0,0);
      return;
    }
    const left = Math.floor(formula.x * ratio), top = Math.floor(formula.y * ratio);
    c.width = Math.ceil((formula.x + formula.w) * ratio) - left;
    c.height = Math.ceil((formula.y + formula.h) * ratio) - top;
    c.getContext('2d')?.drawImage(source, left, top, c.width, c.height, 0, 0, c.width, c.height);
  }, [formula, source, ratio, ink]);
  const y=ink?.y ?? formula.y, h=ink?.h ?? formula.h;
  return <canvas ref={ref} className="inline-formula" role="img" aria-label={formula.label}
    data-ink-y={y} data-isolated={!!ink}
    style={{ width: formula.w/font+'em', height: h/font+'em', verticalAlign: (formula.baseline-y-h)/font+'em' }} />;
}

function Segment({ block, result, source, ratio, onRetry, onLocate, onOverflow }: {
  block: LayoutBlock; result?: SegmentResult; source: HTMLCanvasElement; ratio: number;
  onRetry: Props['onRetry']; onLocate: Props['onLocate']; onOverflow: (block: LayoutBlock, value: OverflowMeasurement | null) => void;
}) {
  const measure = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const [cut, setCut] = useState<number | null>(null);
  const [excerptTop,setExcerptTop] = useState(0);
  const ink = useContext(InkContext);
  const small = block.role === 'caption' || block.role === 'footnote';
  const font = Math.max(block.font, small ? 8 : 9);
  const room = block.h + (block.extraHeight ?? 0);
  const width = block.typesetWidth ?? block.w;
  const parts = (result?.text ?? '').split(/(\[\[F\d+\]\])/g);
  const renderText = () => <>{block.marker && <sup>{block.marker} </sup>}{parts.map((s, i) => {
    const m = /^\[\[F(\d+)\]\]$/.exec(s);
    const formula = m && block.formulas[Number(m[1])];
    return formula ? <FormulaImage key={i} formula={formula} source={source} ratio={ratio} font={block.font} /> : s;
  })}</>;
  function expand() {
    const panel = dialog.current, button = opener.current;
    if (!panel || !button) return;
    const anchor = button.getBoundingClientRect();
    const paper = button.closest('.translation-slot, .translation-paper')!.getBoundingClientRect();
    const left = Math.max(8, paper.left);
    const right = Math.min(window.innerWidth - 8, paper.right);
    const width = Math.min(560, Math.max(1, right - left));
    panel.style.width = width + 'px';
    panel.style.left = Math.max(left, Math.min(anchor.left, right - width)) + 'px';
    panel.showModal();
    const height = panel.getBoundingClientRect().height;
    const top = anchor.bottom + height + 8 <= window.innerHeight ? anchor.bottom + 4 : anchor.top - height - 4;
    panel.style.top = Math.max(8, Math.min(top, window.innerHeight - height - 8)) + 'px';
  }
  useLayoutEffect(() => {
    const el = measure.current;
    if (!el || !result?.text || result.error) return;
    let frame = 0;
    let active = true;
    let fontsReady = false;
    function fit() {
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const scale = rect.width / width;
      const floor = Math.max(small ? 8 : 9, block.font * .9);
      el.style.fontSize = font + 'px';
      if (el.offsetHeight > room + .5) el.style.fontSize = floor + 'px';
      const overflow = el.offsetHeight > room + .5 || el.scrollWidth > width + 1;
      let height = 0;
      if (overflow && scale) {
        // Only expose complete rendered lines above the expansion button.
        const range = document.createRange();
        range.selectNodeContents(el);
        const lineBottoms = Array.from(range.getClientRects()).map(r => (r.bottom - rect.top) / scale);
        const available = room - Math.max(11, font * 1.3);
        for (const bottom of lineBottoms) if (bottom <= available) height = Math.max(height, bottom);
        // A tall formula can straddle a text rect on the same line.
        for (const f of el.querySelectorAll('canvas')) {
          const r = f.getBoundingClientRect();
          if ((r.top - rect.top) / scale < height && (r.bottom - rect.top) / scale > height + .5)
            height = Math.min(height, Math.max(0, (r.top - rect.top) / scale - font));
        }
      }
      let start = 0;
      if (overflow && scale && block.role === 'footnote') {
        // A prefix-only preview can hide the very expression the footnote
        // explains. Show its complete line and keep the full note in the dialog.
        const expressions = Array.from(el.querySelectorAll<HTMLCanvasElement>('canvas[data-isolated=true]'));
        const focus = expressions.sort((a,b)=>b.width-a.width)[0];
        if (focus) {
          const box=focus.getBoundingClientRect();
          const bottom=(box.bottom-rect.top)/scale;
          if (bottom>height && box.height/scale<=room) {
            start=Math.max(0,bottom-room+.3);
            height=room;
          }
        }
      }
      setExcerptTop(start);
      setCut(overflow ? height : null);
      cancelAnimationFrame(frame);
      if (!overflow) onOverflow(block,null);
      else if (fontsReady && ink !== null) {
        const contentWidth=el.scrollWidth, contentHeight=el.offsetHeight;
        frame=requestAnimationFrame(()=>{
          if (el.scrollWidth!==contentWidth || el.offsetHeight!==contentHeight) { fit(); return; }
          onOverflow(block,{contentWidth,contentHeight,availableWidth:width,availableHeight:room});
        });
      }
    }
    fit();
    document.fonts.ready.then(()=>{ if (active) { fontsReady=true; fit(); } });
    const observer = new ResizeObserver(fit);
    observer.observe(el);
    return () => {
      active=false;
      observer.disconnect();
      cancelAnimationFrame(frame);
      onOverflow(block,null);
    };
  }, [result?.text, result?.error, block, font, room, width, small, ink, onOverflow]);
  return <section className="translation-segment" data-block={block.id} data-role={block.role}
    onClick={() => onLocate(block)} style={{
      left: block.x, top: block.y, width, height: room, fontSize: font,
      lineHeight: 1.15, fontWeight: block.role === 'heading' ? 600 : 400
    }}>
    {result?.error ? <button className="paper-action" title={result.error} onClick={() => onRetry(block.id)}>重试</button>
      : !result?.text ? <span className="segment-pending">待译</span> : <>
        <div style={{ height: cut ?? 'auto', overflow: 'hidden' }}><div ref={measure} style={excerptTop ? {position:'relative',top:-excerptTop} : undefined}>{renderText()}</div></div>
        {cut !== null && <button className={'paper-action' + (excerptTop || block.role==='footnote' && cut===room || room < font * 1.15 || width < font * 4 ? ' gutter-action' : '')} ref={opener}
          onClick={expand}>展开全文</button>}
        <dialog className="translation-full" aria-label="段落全文" ref={dialog} onClose={() => opener.current?.focus({ preventScroll: true })}>
          <button className="paper-action" onClick={() => dialog.current?.close()}>关闭全文</button>
          <p>{renderText()}</p>
        </dialog>
      </>}
  </section>;
}

export function TranslationPaper(props: Props) {
  const { layout, source, scale, onLocate } = props;
  const angle = layout.rotation;
  // A quarter-turn is a lossless integer-pixel transform. Typeset in horizontal
  // writing coordinates, then return the paper and hit boxes to the reader view.
  const upright = useMemo(() => {
    if (!angle) return source;
    const c = document.createElement('canvas'), swap = angle !== 180;
    c.width = swap ? source.height : source.width;
    c.height = swap ? source.width : source.height;
    const ctx = c.getContext('2d')!;
    if (angle === 90) ctx.setTransform(0, -1, 1, 0, 0, c.height);
    if (angle === 180) ctx.setTransform(-1, 0, 0, -1, c.width, c.height);
    if (angle === 270) ctx.setTransform(0, 1, -1, 0, c.width, 0);
    ctx.drawImage(source, 0, 0);
    return c;
  }, [source, angle, scale]);
  if (!angle) return <UprightPaper {...props} />;
  const w = Math.floor(layout.width * scale), h = Math.floor(layout.height * scale);
  const transform = angle === 90 ? 'translateX(' + h + 'px)' : angle === 180 ? 'translate(' + w + 'px,' + h + 'px)' : 'translateY(' + w + 'px)';
  const locate = (b: Box) => {
    if (angle === 90) onLocate({ x: layout.height - b.y - b.h, y: b.x, w: b.h, h: b.w });
    if (angle === 180) onLocate({ ...b, x: layout.width - b.x - b.w, y: layout.height - b.y - b.h });
    if (angle === 270) onLocate({ x: b.y, y: layout.width - b.x - b.w, w: b.h, h: b.w });
  };
  return <div style={{ transformOrigin: 'top left', transform: transform + ' rotate(' + angle + 'deg)' }}>
    <UprightPaper {...props} source={upright} onLocate={locate} />
  </div>;
}

function UprightPaper({ page, layout, source, scale, results, onRetry, onLocate }: Props) {
  const ref = useRef<HTMLCanvasElement>(null);
  // Canvas dimensions are floored, while PDF.js paints with the unrounded CTM.
  // Recover the actual sampling scale for the desktop and the single-page renderer.
  const nativeScale=scale*(window.devicePixelRatio || 1);
  const ratio=Math.abs(source.width-layout.width*nativeScale)<1.01 ? nativeScale :
    Math.abs(source.width-layout.width*scale)<1.01 ? scale : source.width/layout.width;
  const [ink,setInk] = useState<ReadonlyMap<Formula,FormulaInk> | null>(null);
  const [overflows, setOverflows] = useState<Map<LayoutBlock,OverflowMeasurement>>(new Map());
  const [reportOverflow] = useState(() => (block: LayoutBlock, value: OverflowMeasurement | null) => setOverflows(old => {
    const prev=old.get(block);
    if (!value && !prev || value && prev && prev.contentWidth===value.contentWidth &&
      prev.contentHeight===value.contentHeight && prev.availableWidth===value.availableWidth &&
      prev.availableHeight===value.availableHeight) return old;
    const next = new Map(old);
    if (value) next.set(block,value); else next.delete(block);
    return next;
  }));
  useLayoutEffect(() => {
    const c = ref.current!;
    c.width = source.width; c.height = source.height;
    const ctx = c.getContext('2d')!;
    ctx.drawImage(source, 0, 0);
    ctx.fillStyle = '#fff';
    for (const block of layout.blocks) {
      const b = block.erase ?? block;
      const x = Math.floor(b.x * ratio) - 1, y = Math.floor(b.y * ratio) - 1;
      ctx.fillRect(x, y, Math.ceil((b.x + b.w) * ratio) + 1 - x, Math.ceil((b.y + b.h) * ratio) + 1 - y);
    }
    const controller = new AbortController();
    const { signal } = controller;
    setInk(null);
    Promise.all([
      isolateInk(page,layout,source,scale,ratio,signal).catch(() => new Map<Formula,FormulaInk>()),
      restoreFigureEdges(page,layout,scale,ratio,ctx,signal,source),
    ]).then(([next]) => {
      if (!signal.aborted) setInk(next);
    });
    return () => controller.abort();
  }, [page, source, layout, scale, ratio]);
  return <div className="translation-paper" data-ink-ready={ink!==null} aria-label="中文译文" style={{ width: Math.floor(layout.width * scale), height: Math.floor(layout.height * scale) }}>
    <canvas ref={ref} className="paper-background" />
    <div className="paper-typeset" style={{ width: layout.width, height: layout.height, transform: 'scale(' + scale + ')' }}>
      <InkContext.Provider value={ink}>{layout.blocks.map(b => <Segment key={b.id} block={b} result={results[b.id]} source={source}
        ratio={ratio} onRetry={onRetry} onLocate={onLocate} onOverflow={reportOverflow} />)}</InkContext.Provider>
    </div>
    {(overflows.size > 0 || layout.review) && <small className="paper-notice"
      data-overflows={JSON.stringify(Array.from(overflows,([block,size])=>({id:block.id,...size})))}>{[
      overflows.size > 0 && '本页有段落无法完全对齐', layout.review && '部分版面保留原貌，待核对'
    ].filter(Boolean).join(' · ')}</small>}
  </div>;
}
