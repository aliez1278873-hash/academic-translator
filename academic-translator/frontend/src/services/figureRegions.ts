import { OPS, type PDFPageProxy } from 'pdfjs-dist';
import type { Box, GlyphRun, LayoutBlock, PageLayout } from './pageLayout';

type Line = Box & { raw: string; base: number; runs: GlyphRun[]; size: number };
const bottom = (a: Box) => a.y + a.h;
const right = (a: Box) => a.x + a.w;
const intersects = (a: Box, b: Box) =>
  right(a) > b.x && right(b) > a.x && bottom(a) > b.y && bottom(b) > a.y;
const contains = (a: Box, b: Box, pad: number) =>
  a.x <= b.x + pad && a.y <= b.y + pad && right(a) + pad >= right(b) && bottom(a) + pad >= bottom(b);
const figureTitle = /^fig(?:ure)?\.?\s*(?:\d+(?:\.\d+)*|[IVX]+)\s*[.:]/i;

/** Only opaque-looking white *fill* paths are candidates. A white stroke,
 * arbitrary polygon or a clip is not evidence of a plot background. */
export function whiteRectangles(ops: Awaited<ReturnType<PDFPageProxy['getOperatorList']>>) {
  const found = new Set<number>(), stack: boolean[] = [];
  let white = false;
  for (const [i, op] of ops.fnArray.entries()) {
    const args = ops.argsArray[i];
    if (op === OPS.save || op === OPS.paintFormXObjectBegin) stack.push(white);
    else if (op === OPS.restore || op === OPS.paintFormXObjectEnd) white = stack.pop() ?? false;
    else if (op === OPS.setFillRGBColor) white = args[0] === '#ffffff';
    else if (op === OPS.setFillColorN || op === OPS.setFillTransparent || op === OPS.setGState) white = false;
    else if (white && op === OPS.constructPath && (args[0] === OPS.fill || args[0] === OPS.eoFill)) {
      // PDF.js DrawOPS: moveTo, lineTo × 3, closePath. Reject slanted edges.
      const v = args[1]?.[0];
      if (v?.length === 13 && v[0] === 0 && v[3] === 1 && v[6] === 1 && v[9] === 1 && v[12] === 4 &&
        ((v[1] === v[4] && v[5] === v[8] && v[7] === v[10] && v[11] === v[2]) ||
         (v[2] === v[5] && v[4] === v[7] && v[8] === v[11] && v[10] === v[1]))) found.add(i);
    }
  }
  return found;
}

/** Directly painted graphics need not be images or Form XObjects. Keep
 * ownership local to diagram nodes or to an axis and its plotted panel. */
export function figureRegions<L extends Line>(lines: L[], turned: { region: Box }[],
  paths: Box[], whiteFills: Set<Box>, em: number) {
  const labels = new Set<L>(), axes = new Set<Box>(), backgrounds = new Set<Box>();
  const captions = lines.filter(l => figureTitle.test(l.raw));
  if (!captions.length) return { labels, axes, backgrounds };
  const small = lines.filter(l => l.size < em * .85 && !figureTitle.test(l.raw));

  // Look for a vertical sequence of text-bearing boxes terminating near
  // a caption. Only short labels close to a node are claimed, never the
  // entire column above a caption. Collapse coincident fill/stroke pairs.
  const boxes = paths.filter(b => b.h >= em * .45 && b.h < em * 2 &&
    b.w >= b.h * 2 && b.w < em * 15 && small.some(l => contains(b, l, em * .15)));
  for (const title of captions) {
    const near = boxes.filter(b => b.x >= title.x - em && right(b) <= right(title) + em && bottom(b) <= title.y)
      .sort((a, b) => b.y - a.y);
    const nodes: Box[] = [];
    for (const box of near) {
      if ((nodes.at(-1)?.y ?? title.y) - bottom(box) > em * 3) break;
      if (!nodes.length || nodes.at(-1)!.y - box.y > box.h * .5) nodes.push(box);
    }
    if (nodes.length < 4) continue;
    const group = near.filter(b => b.y >= nodes.at(-1)!.y - em);
    for (const l of small) {
      if (l.x < title.x - em || right(l) > right(title) + em || bottom(l) > title.y) continue;
      // A connector may span many other rows before reaching its next node.
      // Keep a short label between boxes in that lane even inside the gap.
      const lane = group.filter(b => l.w <= b.w * 1.5 && l.x <= right(b) + em && right(l) >= b.x - em);
      if (lane.some(b => bottom(l) >= b.y - em) && lane.some(b => l.y <= bottom(b) + em))
        labels.add(l);
    }
  }

  // A rotated side label must accompany a distinct framed plotting area.
  // Multiple panels may share a single caption below the group.
  for (const panel of whiteFills) {
    if (panel.w < em * 4 || panel.h < em * 3) continue;
    const adjacent = turned.map(t => t.region).filter(r => r.w < em && r.h > r.w &&
      contains(panel, r, em * .15) && r.x - panel.x < em * 2);
    if (!adjacent.length) continue;
    const plot = paths.find(p => !whiteFills.has(p) && p.w > panel.w * .55 && p.h > panel.h * .5 &&
      contains(panel, p, em * .2) && adjacent.some(r => right(r) <= p.x + em * .2));
    if (!plot) continue;
    for (const r of adjacent) if (right(r) <= plot.x + em * .2 && bottom(r) > plot.y && r.y < bottom(plot))
      axes.add(r);
    if (!adjacent.some(r => axes.has(r))) continue;
    backgrounds.add(panel);
    for (const l of small) if (contains(panel, l, em * .15)) labels.add(l);
  }
  return { labels, axes, backgrounds };
}

/** Nominal text descents and plot padding can touch the top of a caption.
 * Reserve both for the figure, retaining the original erase rectangle.
 * Any other obstacle still goes through the normal collision review. */
export function protectFigureEdges(blocks: LayoutBlock[], labels: ReadonlySet<Line>,
  backgrounds: Set<Box>, keep: Box[]) {
  for (const b of blocks) {
    if (b.role !== 'caption' || !figureTitle.test(b.text)) continue;
    const panels = [...backgrounds].filter(p => intersects(p,b) && p.y < b.y);
    if (!panels.length) continue;
    const edge = [...labels].filter(l => intersects(l,b) && l.base < b.y + l.size * .1 && panels.some(p => contains(p,l,b.font*.2)));
    const y = Math.max(...[...panels,...edge].map(bottom));
    if (y - b.y > b.font * .35 || keep.some(p => intersects(p,b) && !panels.includes(p) && !edge.some(l => p === l))) continue;
    const {x,w,h} = b;
    b.erase = {x,w,h,y:b.y};
    if (edge.length) b.figureEdge = edge.flatMap(l => l.runs);
    b.h -= y - b.y;
    b.y = y;
  }
}

/** At low DPI one raster row can contain both the axis and caption. Replay
 * just the affected strip, retaining the axis glyphs in their original CTM.
 * A failed or unsupported paint keeps the source edge instead of clipping it. */
export async function restoreFigureEdges(page: PDFPageProxy, layout: PageLayout, scale: number,
  ratio: number, target: CanvasRenderingContext2D, signal: AbortSignal, source: HTMLCanvasElement) {
  for (const {figureEdge: runs, erase, y} of layout.blocks) {
    if (!runs?.length || !erase || signal.aborted) continue;
    const left = Math.floor(Math.min(...runs.map(r => r.x)) * ratio) - 1;
    const top = Math.floor(erase.y * ratio) - 1;
    const width = Math.ceil(Math.max(...runs.map(right)) * ratio) - left + 1;
    const height = Math.ceil(y * ratio) - top;
    const strip = document.createElement('canvas');
    strip.width = width;
    strip.height = height;
    const ctx = strip.getContext('2d', {alpha:false})!;
    const fill = ctx.fillText.bind(ctx);
    const matched = new Set<GlyphRun>();
    ctx.fillText = (text, x, y, ...args) => {
      const m = ctx.getTransform();
      const px = (m.a*x + m.c*y + m.e + left) / ratio, py = (m.b*x + m.d*y + m.f + top) / ratio;
      const run = runs.find(r => Math.abs(py-r.base) < .65 && px >= r.x-.65 && px <= right(r)+.1);
      if (run) {
        matched.add(run);
        fill(text, x, y, ...args);
      }
    };
    let task: ReturnType<PDFPageProxy['render']> | undefined;
    const cancel = () => task?.cancel();
    try {
      const viewport = page.getViewport({scale,rotation:(page.rotate-layout.rotation+360)%360});
      const density = ratio / scale;
      task = page.render({canvas:strip,canvasContext:ctx,viewport,transform:[density,0,0,density,-left,-top]});
      signal.addEventListener('abort', cancel, {once:true});
      await task.promise;
      if (!signal.aborted && matched.size === runs.length) {
        target.drawImage(strip, left, top);
        continue;
      }
    } catch (error) {
      if (signal.aborted) return;
      console.warn('Failed to isolate figure edge', error);
    } finally {
      signal.removeEventListener('abort', cancel);
      strip.width = strip.height = 0;
    }
    if (!signal.aborted) {
      for (const run of runs) {
        const x = Math.floor(run.x * ratio) - 1, w = Math.ceil(right(run) * ratio) + 1 - x;
        target.drawImage(source, x, top, w, height, x, top, w, height);
      }
    }
  }
}
