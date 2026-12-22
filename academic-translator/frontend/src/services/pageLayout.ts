import { OPS, Util, type PDFDocumentProxy, type PDFPageProxy } from 'pdfjs-dist';
import { ruledTableCells } from './tableRegions';
import { figureRegions, protectFigureEdges, whiteRectangles } from './figureRegions';

/** All measurements are in the displayed crop box, at PDF.js scale 1. */
export interface Box { x: number; y: number; w: number; h: number }
export interface GlyphRun extends Box { base: number; str: string }
export interface Formula extends Box {
  baseline: number; label: string;
  members?: GlyphRun[];
  exclude?: GlyphRun[];
  rules?: Box[];
}
export interface LayoutBlock extends Box {
  id: string;
  role: 'body' | 'heading' | 'caption' | 'footnote';
  font: number;
  text: string;
  formulas: Formula[];
  marker: string;
  /** Verbatim names found in both the author panel and its explanatory notes. */
  names?: string[];
  erase?: Box;
  figureEdge?: GlyphRun[];
  omitContext?: boolean;
  extraHeight?: number;
  /** Confirmed horizontal room for typesetting. Original bounds still locate and erase the source. */
  typesetWidth?: number;
}
export interface PageLayout {
  reviewReasons: {kind: string; text: string; region: Box; obstacle?: Box}[];
  displayEquations: (Box & { lines: string[]; rules: Box[]; number?: string; doubt?: string })[];
  width: number; height: number; blocks: LayoutBlock[];
  scanned: boolean; review: boolean; rotation: number;
}
interface Run extends Box { str: string; size: number; base: number; math: boolean; bold: boolean }
interface Line extends Box { base: number; size: number; runs: Run[]; raw: string }
const mathFont = /(?:\+|^)(?:CM(?:MI|SY|EX)|MS[AB]M)|math|symbol/i;
const footMarker = /^(?:\d+|[†‡*∗]+)$/;
// A bare link (including a hanging continuation) is a reference, not prose.
// Do not send a URL to translation or erase its ink. Sentences containing
// links still use the normal footnote/paragraph path.
function linkReference(line: Line) {
  const start = footMarker.test(line.runs[0].str) ? 1 : 0;
  const value = line.runs.slice(start).map(r => r.str).join(' ');
  return /^https?:\/\/\S+(?:\s+[.,;])?$/i.test(value);
}
const caption = /^(?:fig(?:ure)?\.?|table)\s*(?:\d+(?:\.\d+)*|[IVX]+)(?:\s*[.:]|\s+\w)/i;
// Keep broad caption anchors for graphic detection. A prose reference at
// the start of a line needs stronger evidence to start a caption block.
function captionStart(line: Line, bodySize: number, images: Box[], rules: Box[]) {
  if (/^(?:notes?|source)\s*:/i.test(line.raw)) return true;
  const label = /^(?:fig(?:ure)?\.?|table)\s*(?:\d+(?:\.\d+)*|[IVX]+)(?=[\s.:])/i.exec(line.raw);
  if (!label) return false;
  const rest = line.raw.slice(label[0].length).trimStart();
  if (/^[.:]/.test(rest)) return true;
  if (/^[\p{Lu}\d]/u.test(rest)) return true;
  if (!rest || line.size >= bodySize*.96 && !line.runs[0].bold) return false;
  return [...images,...rules].some(o => overlapsX(line,o) && o.w > bodySize*4 &&
    Math.min(Math.abs(o.y-line.y-line.h),Math.abs(line.y-o.y-o.h)) < bodySize*2);
}
const references = /^(?:\d+\.?\s*)?(?:references|bibliography)\s*$/i;
// A number alone is not prose. Only absorb a short, sentence-ending
// quantity or list in the same face as its unfinished parent.
function quantityTail(prev: Line, line: Line, fonts: Map<Run,string>) {
  if (!/[a-z,–—-]$/i.test(prev.raw) || line.w >= prev.w ||
      Math.abs(line.size-prev.size) > prev.size*.05 || line.base-prev.base < prev.size*.95) return false;
  const last = prev.runs.at(-1)!;
  if (line.runs.some(r => r.math || fonts.get(r) !== fonts.get(last) || r.size < line.size*.9)) return false;
  const value = line.raw.trim();
  return /^[+−-]?\d+(?:[.,]\d+)*(?:\s*[-–—]\s*\d+)*(?:\s*[%‰°a-zA-Zµ])?[.。]$/.test(value)
    && !/^\d+[.。]$/.test(value);
}
const authorInfo = /equal contribution|contributed equally|corresponding author|university of|department of|@\w+\./i;

function bounds(items: Box[]): Box {
  const x = Math.min(...items.map(v => v.x)), y = Math.min(...items.map(v => v.y));
  return {
    x, y, w: Math.max(...items.map(v => v.x + v.w)) - x,
    h: Math.max(...items.map(v => v.y + v.h)) - y
  };
}
function overlaps(a: Box, b: Box) {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}
function makeLine(runs: Run[]): Line {
  const main = runs.reduce((a, b) => a.str.length * a.size >= b.str.length * b.size ? a : b);
  return { ...bounds(runs), runs, size: main.size, base: main.base, raw: runs.map(r => r.str).join(' ').trim() };
}

// PDF text items often represent whole lines, but a fraction may contain four
// separate items at three baselines. Keep these with their surrounding sentence.
function collectLines(runs: Run[]) {
  const lines: Line[] = [];
  let row: Run[] = [];
  for (const run of runs) {
    const last = row.at(-1);
    if (last) {
      const em = Math.max(row[0].size, last.size, run.size);
      const gap = run.x - (last.x + last.w);
      const newNote = /^[†‡*∗]+$/.test(run.str) && run.base > last.base + 1 && run.size < last.size * .85;
      if (newNote || Math.abs(last.base - run.base) > em * (last.math && run.math ? 1.7 : 1.22) || gap > em * 1.65 ||
        run.x < last.x - em * 1.5 || (gap < -em && Math.abs(last.base - run.base) > em * .8 &&
          !last.math && (!run.math || (last.w > em*4 && run.size >= em*.85)))) {
        lines.push(makeLine(row));
        row = [];
      }
    }
    row.push(run);
  }
  if (row.length) lines.push(makeLine(row));
  return lines;
}

function readingOrder(lines: Line[], width: number) {
  // Some generators emit the left and right line alternately. Infer a gutter
  // from repeated full-length lines; spanning captions divide the page into bands.
  const starts = lines.filter(l => l.x > width * .4 && l.x < width * .65 && l.w > width * .22);
  if (starts.length < 3) return lines;
  const gutter = starts.map(l => l.x).sort((a, b) => a - b)[Math.floor(starts.length / 2)] - 2;
  if (lines.filter(l => l.x < width * .23 && l.w > width * .22 && l.x + l.w <= gutter).length < 3) return lines;
  const ordered: Line[] = [], left: Line[] = [], right: Line[] = [];
  for (const l of [...lines].sort((a, b) => a.base - b.base || a.x - b.x)) {
    if (l.x < gutter && l.x + l.w > gutter + width * .07) {
      ordered.push(...left.splice(0), ...right.splice(0), l);
    } else (l.x < gutter ? left : right).push(l);
  }
  return [...ordered, ...left, ...right];
}

function makeBlock(lines: Line[], role: LayoutBlock['role'], id: string, rules: Box[]): LayoutBlock {
  const box = bounds(lines);
  const formulas: Formula[] = [];
  const marker = role === 'footnote' && footMarker.test(lines[0].runs[0].str) ? lines[0].runs[0].str : '';
  const texts = lines.map((line, lineIndex) => {
    const chunks: string[] = [];
    let group: Run[] = [];
    function finishFormula() {
      if (!group.length) return;
      const glyphs = bounds(group);
      const bars = rules.filter(r => r.y >= glyphs.y && r.y <= glyphs.y+glyphs.h &&
        r.x >= glyphs.x-.6 && r.x+r.w <= glyphs.x+glyphs.w+.6);
      const rect = bounds([...group,...bars]);
      // Include ink overhangs and the fraction rule between numerator and denominator.
      formulas.push({
        x: rect.x - .45, y: rect.y - .45, w: rect.w + .9, h: rect.h + .9,
        baseline: line.base, label: group.map(r => r.str).join(''), members:group, rules:bars
      });
      chunks.push('[[F' + (formulas.length - 1) + ']]');
      group = [];
    }
    for (const [i, run] of line.runs.entries()) {
      if (marker && !lineIndex && !i) continue;
      const previous = group.at(-1);
      const connected = previous && run.x-previous.x-previous.w < line.size*.65 &&
        Math.abs(run.base-line.base)<line.size*.4;
      const join = connected && ((run.str==='_' && line.runs[i+1]?.math) ||
        /^[=<>≤≥]\s*[-+−]?\d+(?:\.\d+)?$/.test(run.str) ||
        (/^\d+$/.test(run.str) && previous.str==='.' && group.length>1));
      if (run.math || join || (run.size < line.size * .85 && Math.abs(run.base - line.base) > .7)) group.push(run);
      else { finishFormula(); chunks.push(run.str); }
    }
    finishFormula();
    return chunks.join(' ').replace(/\s+([.,;)])/g, '$1');
  });
  return { ...box, id, role, font: lines[0].size, formulas, marker, text: texts.join('\n').trim() };
}

// A PDF producer can draw prose and an entire expression with one text operator.
// PDF.js positions the selectable span with the original font and horizontal scale.
const embeddedMath = /\b[A-Za-z](?:_\w+)?\s*[=≤≥<>]\s*[-+−]?[\wα-ω.]+(?:\s*(?:[+×/^*−]|\blog\b|\bln\b)\s*[\wα-ω.]+|\s+[A-Za-z]_\w+)*/g;
function splitEmbedded(run: Run, rotation: number, span?: HTMLElement): Run[] | null {
  const matches = [...run.str.matchAll(embeddedMath)];
  if (!matches.length || run.math) return [run];
  const node = span?.firstChild;
  if (!span || node?.nodeType !== Node.TEXT_NODE || span.textContent?.trim() !== run.str) return null;
  const full = span.getBoundingClientRect();
  const vertical = rotation === 90 || rotation === 270;
  const extent = vertical ? full.height : full.width;
  if (extent <= 0) return null;
  const offset = node.textContent!.indexOf(run.str);
  const parts: Run[] = [];
  function slice(start: number, end: number, math: boolean) {
    if (start >= end || !run.str.slice(start, end).trim()) return;
    const range = document.createRange();
    range.setStart(node!, offset + start);
    range.setEnd(node!, offset + end);
    const r = range.getBoundingClientRect(), ratio = run.w / extent;
    const advance = rotation === 90 ? r.top - full.top : rotation === 180 ? full.right - r.right :
      rotation === 270 ? full.bottom - r.bottom : r.left - full.left;
    parts.push({ ...run, str: run.str.slice(start, end).trim(), x: run.x + advance * ratio, w: (vertical ? r.height : r.width) * ratio, math });
  }
  let from = 0;
  for (const m of matches) {
    slice(from, m.index!, false);
    from = m.index! + m[0].replace(/[.]$/, '').length;
    slice(m.index!, from, true);
  }
  slice(from, run.str.length, false);
  return parts;
}

function tableCells(lines: Line[], width: number, rules: Box[]) {
  // Repeated short, separated cells on a shared baseline distinguish a grid
  // from prose in two columns. Include its text header as well as numeric rows.
  const rows: Line[][] = [];
  for (const l of [...lines].sort((a, b) => a.base - b.base || a.x - b.x)) {
    if (l.w > width * .30 || l.raw.length > 42) continue;
    let row = rows.at(-1);
    if (!row || Math.abs(row[0].base - l.base) > 1.5) rows.push(row = []);
    row.push(l);
  }
  const cells = new Set<Line>();
  for (let i = 1; i < rows.length; i++) {
    const [a, b] = [rows[i - 1], rows[i]];
    if (a.length < 2 || b.length < 2 || b[0].base - a[0].base > 2.4 * b[0].size) continue;
    if (!b.some(l => /[\d%]/.test(l.raw)) && !a.some(l => cells.has(l))) continue;
    if (b.filter(l => a.some(prev => Math.abs(prev.x - l.x) < l.size)).length >= 2) {
      for (const line of [...a, ...b]) cells.add(line);
    }
  }
  // A multi-column header can be emitted as one long PDF text item. Locate
  // its band from the caption and matching top, header and body rules.
  for (const title of lines.filter(l => /^table\s/i.test(l.raw) && caption.test(l.raw))) {
    const rails = rules.filter(r => r.w > width * .25 && overlapsX(r,title) && r.y > title.base)
      .sort((a,b) => a.y-b.y);
    const top = rails[0];
    if (!top || top.y-title.base > title.size*8) continue;
    const aligned = rails.filter(r => Math.abs(r.x-top.x)<2 && Math.abs(r.w-top.w)<2 && r.y>top.y+2);
    if (aligned.length<2 || aligned[0].y-top.y>title.size*4) continue;
    for (const l of lines) {
      if (l.base>top.y && l.base<aligned[0].y && l.x>=top.x-2 && l.x+l.w<=top.x+top.w+2) cells.add(l);
    }
    // Sparse rows may share only one column with the next row. Check their
    // columns against the established grid inside the same ruled body band.
    const body = rows.map(row => row.filter(l => l.base > aligned[0].y && l.base < aligned[1].y &&
      l.x >= top.x-2 && l.x+l.w <= top.x+top.w+2));
    const grid = body.flat().filter(l => cells.has(l));
    for (const row of body) {
      if (row.length < 2 || !row.some(l => /^[-+]?\d/.test(l.raw))) continue;
      if (row.every(l => grid.some(c => Math.abs(c.x-l.x) < l.size))) {
        for (const cell of row) cells.add(cell);
      }
    }
  }
  return cells;
}

// Resolve displayed math while the individual baselines (including equation
// numbers) are still available. Work inside the surrounding column, in the
// upright CropBox coordinates used by all other layout obstacles.
function displayMath(lines: Line[], cells: Set<Line>, horizontalRules: Box[], width: number, em: number) {
  const claimed = new Set<Line>();
  const regions: PageLayout['displayEquations'] = [];
  const number = /^\(\s*\d+(?:[.\-]\d+)*[a-z]?\s*\)$/i;
  const prose = (line: Line) => /[a-z]{2,}(?:\s+[a-z]{2,}){3}/i.test(line.raw);
  const paragraphs = lines.filter(l => l.w > width * .22 && prose(l));
  for (const seed of lines) {
    if (claimed.has(seed) || cells.has(seed) || prose(seed) || !seed.runs.some(r => r.math)) continue;
    const fraction = horizontalRules.some(rule => rule.x >= seed.x-em*.25 &&
      rule.x+rule.w <= seed.x+seed.w+em*.25 && rule.y > seed.y && rule.y < seed.y+seed.h &&
      seed.runs.some(r => r.base < rule.y && overlapsX(r,rule)) &&
      seed.runs.some(r => r.base > rule.y && overlapsX(r,rule)));
    if (!/[=≈≡≤≥∫∑]/.test(seed.raw) && !fraction) continue;
    const center = seed.x + seed.w / 2;
    const local = paragraphs.filter(p => p.x <= center && center <= p.x+p.w && Math.abs(p.base-seed.base) < em*14)
      .sort((a,b) => Math.abs(a.base-seed.base)-Math.abs(b.base-seed.base));
    if (!local.length) continue;
    const left = local[0].x;
    const right = Math.max(...local.filter(p => Math.abs(p.x-left)<em).map(p => p.x+p.w));
    const inColumn = (l: Line) => l.x >= left-em*.4 && l.x+l.w <= right+em*.6;
    const tag = lines.find(l => number.test(l.raw) && inColumn(l) && l.x >= seed.x+seed.w-em &&
      Math.abs(l.base-seed.base) <= em*1.2);
    if (!inColumn(seed) || (seed.x < left+em && !tag)) continue;
    const adjacent = lines.filter(l => inColumn(l) && !cells.has(l) && !claimed.has(l));
    const members = new Set([seed]);
    if (tag) members.add(tag);
    let size = 0;
    while (size !== members.size) {
      size = members.size;
      const box = bounds([...members]);
      for (const line of adjacent) {
        if (line.x <= left+em || prose(line) || caption.test(line.raw) ||
            line.y > box.y+box.h+em*.85 || line.y+line.h < box.y-em*.85) continue;
        // Text labels of braces can sit just below the equation, in a smaller font.
        const annotation = tag && line.size < em*.85 && line.x < box.x+box.w && line.x+line.w > box.x;
        if (line.runs.some(r => r.math) || /^[\d\s.,()]+$/.test(line.raw) || annotation) members.add(line);
      }
    }
    const ordered = [...members].sort((a,b) => a.y-b.y || a.x-b.x);
    const glyphs = bounds(ordered);
    // Only include bars local to the math body. The whitespace between the
    // expression and its number is not evidence that a page rule belongs to it.
    const body = ordered.filter(l => !number.test(l.raw));
    const rules = horizontalRules.filter(rule => rule.y >= glyphs.y-em*.15 &&
      rule.y <= glyphs.y+glyphs.h+em*.15 && body.some(l => overlapsX(l,rule) &&
        rule.x >= l.x-em*.6 && rule.x+rule.w <= l.x+l.w+em*.6));
    const box = bounds([...ordered,...rules]);
    const doubt = lines.some(l => !members.has(l) && overlaps(l,box)) ? '公式外框与未归属行相交' : undefined;
    for (const line of members) claimed.add(line);
    regions.push({...box, lines:ordered.map(l => l.raw), rules, number:tag?.raw, doubt});
  }
  return {claimed, regions};
}

function overlapsX(a: Box, b: Box) {
  return a.x < b.x+b.w && b.x < a.x+a.w;
}

const imageOps = new Set<number>([OPS.paintImageXObject, OPS.paintInlineImageXObject, OPS.paintImageMaskXObject,
OPS.paintImageXObjectRepeat, OPS.paintInlineImageXObjectGroup, OPS.paintImageMaskXObjectGroup]);

const pageTextCache = new WeakMap<PDFDocumentProxy, Map<number, Promise<string[]>>>();
function textLines(doc: PDFDocumentProxy, n: number): Promise<string[]> {
  let cache = pageTextCache.get(doc);
  if (!cache) pageTextCache.set(doc, cache = new Map());
  let result = cache.get(n);
  if (!result) {
    result = doc.getPage(n).then(p => p.getTextContent()).then(t =>
      t.items.flatMap(v => 'str' in v && v.str.trim() ? [v.str.trim()] : []));
    cache.set(n, result);
    result.catch(() => cache.delete(n));
  }
  return result;
}

export async function analyzePage(doc: PDFDocumentProxy, page: PDFPageProxy, layer?: HTMLElement | null, source?: HTMLCanvasElement): Promise<PageLayout> {
  const displayed = page.getViewport({ scale: 1 });
  const [content, ops] = await Promise.all([page.getTextContent(), page.getOperatorList()]);
  const angles = [0, 0, 0, 0];
  const proseAngles = [0, 0, 0, 0];
  for (const item of content.items) {
    if (!('str' in item)) continue;
    const [a, b] = Util.transform(displayed.transform, item.transform);
    const quarter = Math.round(Math.atan2(b, a) / (Math.PI / 2));
    angles[(quarter + 4) % 4] += item.str.length;
    // A diagram may repeat hundreds of rotated, single-word axis labels.
    if (item.str.trim().split(/\s+/).length >= 5) proseAngles[(quarter + 4) % 4] += item.str.length;
  }
  const votes = Math.max(...proseAngles) >= 60 ? proseAngles : angles;
  const rotation = 90 * votes.indexOf(Math.max(...votes));
  const view = page.getViewport({ scale: 1, rotation: (page.rotate - rotation + 360) % 360 });
  const { width, height } = view;
  const images: Box[] = [];
  const keep: Box[] = [];
  const horizontalRules: Box[] = [];
  const paintedPaths: Box[] = [];
  const whiteOps = whiteRectangles(ops), whiteFills = new Set<Box>();
  const labelKeys = new Set<string>();
  const exteriorKeys = new Set<string>();
  const keyOf = (font: string, value: string) => font + ':' + value.normalize('NFKC').replace(/\s/g, '');
  const captionBases = content.items.flatMap(item => {
    if (!('str' in item) || !caption.test(item.str)) return [];
    const [a, b, , , x, y] = Util.transform(view.transform, item.transform);
    return a > 0 && Math.abs(b) < .03 * a ? [{ x, y, size: item.height * view.userUnit }] : [];
  });
  const boxes = page.recordedBBoxes;
  const labeledDiagrams = new Set<number>();
  const graphicForms = new Set<number>();
  const forms: {start: number; turned: boolean; graphic: boolean}[] = [];
  if (captionBases.length) for (const [i, op] of ops.fnArray.entries()) {
    if (op === OPS.paintFormXObjectBegin) forms.push({start:i, turned:false, graphic:false});
    const form = forms.at(-1);
    if (!form) continue;
    if (op === OPS.setTextMatrix) {
      const m = ops.argsArray[i][0];
      if (Math.abs(m[1]) > Math.abs(m[0])) form.turned = true;
    }
    if ((op === OPS.constructPath && ops.argsArray[i][0] !== OPS.endPath) || imageOps.has(op)) form.graphic = true;
    if (op === OPS.paintFormXObjectEnd) {
      forms.pop();
      if (form.turned && form.graphic) labeledDiagrams.add(form.start);
      if (form.graphic) graphicForms.add(form.start);
      const parent = forms.at(-1);
      if (parent) { parent.turned ||= form.turned; parent.graphic ||= form.graphic; }
    }
  }
  let matrix = view.transform.slice();
  const stack: number[][] = [];
  let formDepth = 0, figureDepth = 0, font = '';
  const fontStack: string[] = [];
  for (let i = 0; i < ops.fnArray.length; i++) {
    const op = ops.fnArray[i], args = ops.argsArray[i];
    if (op === OPS.save || op === OPS.paintFormXObjectBegin) { stack.push(matrix); fontStack.push(font); }
    if (op === OPS.restore || op === OPS.paintFormXObjectEnd) {
      matrix = stack.pop() ?? view.transform;
      font = fontStack.pop() ?? '';
    }
    if (op === OPS.transform) matrix = Util.transform(matrix, args);
    if (op === OPS.paintFormXObjectBegin && args[0]) matrix = Util.transform(matrix, args[0]);
    if (op === OPS.paintFormXObjectBegin) {
      formDepth++;
      if (!figureDepth && args[1] && graphicForms.has(i)) {
        const [l, t, r, b] = args[1];
        const region = bounds([[l,t],[r,t],[l,b],[r,b]].map(([px,py]) => ({
          x: matrix[0]*px + matrix[2]*py + matrix[4], y: matrix[1]*px + matrix[3]*py + matrix[5], w: 0, h: 0
        })));
        if (region.h > 20 && region.h < height*.85 && (labeledDiagrams.has(i) || captionBases.some(c => c.x >= region.x-c.size*2 && c.x < region.x+region.w &&
          ((c.y >= region.y+region.h && c.y-region.y-region.h < c.size*4) ||
           (c.y < region.y && region.y-c.y < c.size*3))))) {
          figureDepth = formDepth;
          images.push(region);
        }
      }
    }
    if (op === OPS.paintFormXObjectEnd) {
      if (formDepth === figureDepth) figureDepth = 0;
      formDepth--;
    }
    if (op === OPS.setFont) font = args[0];
    if (op === OPS.showText && captionBases.length) {
      const value = args[0].map((g: {unicode?: string} | number) => typeof g === 'number' ? '' : g.unicode).join('');
      (figureDepth ? labelKeys : exteriorKeys).add(keyOf(font, value));
    }
    if (figureDepth) continue; // The form's clips also apply to hidden text outside its BBox.
    if (op === OPS.constructPath && args[2] && args[0] !== OPS.endPath) {
      const [x0, y0, x1, y1] = args[2];
      const points = [[x0, y0], [x0, y1], [x1, y0], [x1, y1]].map(([x, y]) => ({
        x: matrix[0] * x + matrix[2] * y + matrix[4], y: matrix[1] * x + matrix[3] * y + matrix[5], w: .2, h: .2
      }));
      const shape = bounds(points);
      paintedPaths.push(shape);
      if (whiteOps.has(i)) whiteFills.add(shape);
      if (shape.h <= 1.4 && shape.w >= 2 && shape.w > shape.h*4) horizontalRules.push(shape);
      if (shape.w > width * .15 || shape.h > height * .04) keep.push(shape);
    }
    if (op === OPS.paintImageXObject || op === OPS.paintInlineImageXObject) {
      const [a, b, c, d, e, f] = matrix;
      const xs = [e, e + a, e + c, e + a + c], ys = [f, f + b, f + d, f + b + d];
      images.push({ x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) });
    } else if (!rotation && boxes && imageOps.has(op) && !boxes.isEmpty(i)) {
      images.push({
        x: boxes.minX(i) * width, y: boxes.minY(i) * height,
        w: (boxes.maxX(i) - boxes.minX(i)) * width, h: (boxes.maxY(i) - boxes.minY(i)) * height
      });
    }
  }
  const runs: Run[] = [];
  const weights = new Map<number, number>();
  const fonts = new Map<Run,string>();
  const reviewReasons: PageLayout['reviewReasons'] = [];
  const turned: {region: Box; text: string}[] = [];
  const region = ({x,y,w,h}: Box): Box => ({x,y,w,h});
  const spans = new Map<string, HTMLElement[]>();
  for (const span of layer?.querySelectorAll<HTMLElement>('span[role="presentation"]') ?? []) {
    const str = span.textContent?.trim();
    if (!str) continue;
    const list = spans.get(str) ?? [];
    list.push(span);
    spans.set(str, list);
  }
  for (const item of content.items) {
    if (!('str' in item) || !item.str.trim()) continue;
    const textKey = keyOf(item.fontName, item.str);
    if (labelKeys.has(textKey) && !exteriorKeys.has(textKey)) continue;
    const [a, b, , , x, base] = Util.transform(view.transform, item.transform);
    if (Math.abs(b) > .03 * Math.abs(a) || a <= 0) {
      const length = Math.hypot(a,b);
      if (!length) continue;
      const dx=a/length, dy=b/length, size=item.height*view.userUnit, advance=item.width*view.userUnit;
      const area=bounds([0,advance].flatMap(along=>[-.88,.25].map(across=>({
        x:x+along*dx-dy*across*size, y:base+along*dy+dx*across*size, w:0,h:0
      }))));
      turned.push({region:area,text:item.str});
      continue;
    }
    const face = page.commonObjs.has(item.fontName) ? page.commonObjs.get(item.fontName) : null;
    const size = item.height * view.userUnit;
    const run = {
      x, y: base - size * .88, w: item.width * view.userUnit, h: size * 1.13,
      size, base, str: item.str.trim(), math: mathFont.test(face?.name ?? '') ||
        (/^[\d=+−×÷()→←∑∂∈≥≤α-ω]+$/u.test(item.str.trim()) && !/^\d+$/.test(item.str.trim())) ||
        (!!face?.italic && /^[a-zA-Z]$/.test(item.str.trim())),
      bold: !!face?.bold || /bold|medi/i.test(face?.name ?? '')
    };
    const span = spans.get(run.str)?.shift();
    if (images.some(img => overlaps(img, run))) continue;
    const parts = splitEmbedded(run, rotation, span);
    if (!parts) {
      keep.push(run);
      reviewReasons.push({kind:'embedded-expression',text:run.str,region:region(run)});
      continue;
    }
    runs.push(...parts);
    for (const part of parts) fonts.set(part, item.fontName);
    const key = Math.round(size * 2) / 2;
    if (!run.math) weights.set(key, (weights.get(key) ?? 0) + run.str.length);
  }
  const bodySize = [...weights].sort((a, b) => b[1] - a[1])[0]?.[0] ?? 10;
  const ordered = readingOrder(collectLines(runs), width);
  const figures = figureRegions(ordered, turned, paintedPaths, whiteFills, bodySize);
  for (const label of figures.labels) keep.push(label);
  const lines = ordered.filter(l => !figures.labels.has(l));
  const neighbors = new Set<string>();
  for (const n of [page.pageNumber - 1, page.pageNumber + 1]) {
    if (n > 0 && n <= doc.numPages) for (const s of await textLines(doc, n)) neighbors.add(s);
  }
  const anchors = lines.filter(l => l.w > width * .19 && /[A-Za-z]{3}/.test(l.raw) && l.size >= bodySize * .85);
  const blocks: LayoutBlock[] = [];
  const footRuns = new Map<LayoutBlock, Run[]>();
  for (const item of turned) {
    const r=item.region;
    if (images.some(img=>r.x>=img.x-1 && r.y>=img.y-1 && r.x+r.w<=img.x+img.w+1 && r.y+r.h<=img.y+img.h+1)) continue;
    keep.push(r);
    if (figures.axes.has(r)) continue;
    // Isolated marginal writing can stay in the original margin. Keep a
    // warning for rotated text inside a column or intersecting its contents.
    const marginal = r.x+r.w<width*.1 || r.x>width*.9;
    if (marginal && anchors.length && !anchors.some(l=>overlapsX(l,r))) continue;
    reviewReasons.push({kind:'unassigned-direction',...item});
  }
  const cells = tableCells(lines, width, horizontalRules);
  for (const line of ruledTableCells(lines, paintedPaths, width, bodySize)) cells.add(line);
  const equations = displayMath(lines, cells, horizontalRules, width, bodySize);
  keep.push(...equations.regions);
  for (const eq of equations.regions) if (eq.doubt)
    reviewReasons.push({kind:'equation-overlap',text:eq.lines.join(' '),region:region(eq)});
  const abstract = lines.find(l => /^abstract\b/i.test(l.raw));
  const titleEnd = lines.filter(l => abstract && l.y < abstract.y && l.size > bodySize * 1.25)
    .reduce((bottom, l) => Math.max(bottom, l.y + l.h), 0);
  // A centered title can have very different line widths. Only use its
  // bounding rectangle if the added whitespace is free of other content.
  function centeredTitle(group: Line[], next: Line) {
    const first = group[0];
    if (!first || next.y > height*.32 || first.size <= bodySize*1.25 ||
        next.base - group[group.length-1].base < first.size ||
        Math.abs(first.x + first.w/2 - width/2) > first.size) return false;
    const title = [...group,next];
    if (title.some(l => Math.abs(l.x + l.w/2 - first.x - first.w/2) > first.size*.5 ||
        Math.abs(l.size-first.size) > first.size*.03 || authorInfo.test(l.raw) ||
        l.runs.some(r => r.math || fonts.get(r) !== fonts.get(first.runs[0])))) return false;
    const area = bounds(title);
    const members = new Set(title.flatMap(l => l.runs));
    return !runs.some(r => !members.has(r) && overlaps(area,r)) &&
      ![...images,...keep,...paintedPaths].some(o => overlaps(area,o));
  }
  let pending: Line[] = [], role: LayoutBlock['role'] = 'body', inReferences = false;
  if (lines.some(l => /^\[\d+\]\s+[A-Z]|^\d+\.\s+[A-Z]|\b(?:19|20)\d{2}[a-z]?[.,)]/.test(l.raw))) {
    for (let n = page.pageNumber - 1; n > 0; n--) {
      const section = (await textLines(doc, n)).slice().reverse().find(s => references.test(s) || /^appendix\b|^supplementary material$/i.test(s));
      if (section) { inReferences = references.test(section); break; }
    }
  }
  function flush() {
    if (pending.length) {
      const block = makeBlock(pending, role, 'p' + page.pageNumber + 'b' + blocks.length, horizontalRules);
      if (role === 'footnote') footRuns.set(block, pending.flatMap(line => line.runs));
      if (role === 'heading' && images.some(img => img.y >= block.y+block.h &&
          img.y-block.y-block.h < block.font*3 && block.x < img.x+img.w && img.x < block.x+block.w)) block.omitContext = true;
      blocks.push(block);
    }
    pending = [];
  }
  for (const line of lines) {
    if (equations.claimed.has(line)) { flush(); continue; }
    const prev = pending.at(-1);
    const atMargin = line.y < height * .12 || line.y + line.h > height * .93;
    const atAnchor = anchors.some(l => Math.abs(l.x - line.x) < bodySize * .8);
    if (references.test(line.raw)) inReferences = true;
    if (/^(appendix\b|supplementary material$)/i.test(line.raw)) inReferences = false;
    const isCaption = captionStart(line, bodySize, images, horizontalRules);
    const marker = line.runs[0];
    const isFoot = line.y > height * .62 && line.size < bodySize * .94 && footMarker.test(marker.str)
      && runs.some(r => r !== marker && r.str.split(/\s+/).includes(marker.str) && r.size < bodySize * .85);
    const heading = line.runs.every(r => r.bold) || line.size > bodySize * 1.14;
    // Changing a label's role must not join a fresh sentence to the
    // preceding paragraph. References within a caption can still continue it.
    const startsReference: boolean = !isCaption && caption.test(line.raw) && !!prev &&
      /[.!?]$/.test(prev.raw) && !captionStart(pending[0], bodySize, images, horizontalRules);
    const continuation = prev && !startsReference && line.base > prev.base &&
      line.base - prev.base < prev.size * 1.46 && Math.abs(line.size - prev.size) < 1 &&
      (Math.abs(prev.x - line.x) < bodySize * 1.5 || (heading && centeredTitle(pending,line)));
    const nextRole: LayoutBlock['role'] = isCaption ? 'caption' : isFoot ? 'footnote' : continuation ? role : heading ? 'heading' : 'body';
    const prose = /[A-Za-z]{2,}/.test(line.raw) && line.runs.some(r => !r.math && r.str.length >= 2);
    // A wrapped citation can finish the previous sentence without containing
    // any prose. Claim its whole line, keeping the normal obstacle checks.
    const citationTail = /^\[\s*\d{1,4}(?:\s*[-–]\s*\d{1,4})?(?:\s*,\s*\d{1,4})*\s*\][.。]?$/.test(line.raw);
    const frontMatter = page.pageNumber === 1 && !isFoot && !(continuation && role === 'footnote') && (authorInfo.test(line.raw) ||
      (abstract && titleEnd > 0 && line.y >= titleEnd && line.y < abstract.y));
    const numericTail = !!continuation && !prose && !isFoot && role !== 'heading' && quantityTail(prev, line, fonts);
    if (inReferences || cells.has(line) || linkReference(line) || (atMargin && line.runs.every(r => neighbors.has(r.str) || /^\d+$/.test(r.str)))
      || frontMatter
      || (!prose && !numericTail && !(continuation && role === 'body' && (citationTail || line.runs.some(r => r.math)) &&
        !/[.!?:]$/.test(prev.raw))) || (!atAnchor && !continuation && !isCaption && !isFoot && !heading)) {
      flush();
      keep.push(line);
      continue;
    }
    if (!continuation || isFoot || isCaption || nextRole !== role) flush();
    role = nextRole;
    pending.push(line);
  }
  flush();
  if (abstract && titleEnd) {
    const panel = runs.filter(r => r.y >= titleEnd && r.y < abstract.y);
    const words = new Intl.Collator('en', { sensitivity: 'base' });
    for (const block of blocks.filter(b => b.role === 'footnote')) {
      const terms = new Set<string>();
      for (const r of panel) {
        if (!/^\p{Lu}/u.test(r.str)) continue;
        if (block.text.includes(r.str)) terms.add(r.str);
        for (const word of block.text.match(/\b[A-Z][a-z]{2,}\b/g) ?? []) {
          if (r.str.split(/\s+/).some(part => words.compare(part, word) === 0)) terms.add(word);
        }
      }
      if (terms.size) block.names = [...terms].sort((a,b) => b.length-a.length);
    }
  }
  // Never paint a paragraph across an unassigned object or another column.
  // The ascent of a new superscript can overlap the previous note's nominal
  // descent. Resolve only small edge intersections at a verified blank raster row.
  if (source && !rotation) {
    const ctx = source.getContext('2d');
    const sx = source.width / width, sy = source.height / height;
    const notes = blocks.filter(b => b.role === 'footnote').sort((a,b) => a.y-b.y);
    for (let i=1; ctx && i<notes.length; i++) {
      const above=notes[i-1], below=notes[i], bottom=above.y+above.h;
      if (!overlaps(above,below) || bottom-below.y > Math.min(above.font,below.font)*.35) continue;
      const x = Math.max(0, Math.floor(Math.min(above.x,below.x)*sx));
      const w = Math.min(source.width, Math.ceil(Math.max(above.x+above.w,below.x+below.w)*sx))-x;
      const center = Math.round((below.y+bottom)*sy/2);
      const radius = Math.ceil(Math.min(above.font,below.font)*sy*.25);
      const rows = [center];
      for (let offset=1; offset<=radius; offset++) rows.push(center-offset, center+offset);
      let split: number | undefined;
      for (const row of rows) {
        if (w <= 0 || row < 0 || row >= source.height) continue;
        const data = ctx.getImageData(x,row,w,1).data;
        if (data.some((v,k) => k%4!==3 && v<245 && data[k-k%4+3]>0)) continue;
        split=(row+.5)/sy;
        break;
      }
      // A raised marker and the preceding sentence may occupy the same raster
      // row at different x positions. Their individual PDF runs still disambiguate it.
      if (split === undefined && !footRuns.get(above)!.some(a => footRuns.get(below)!.some(b => overlaps(a,b)))) {
        split = (below.y + bottom)/2;
      }
      if (split !== undefined) {
        for (const b of [above,below]) b.erase ??= {x:b.x,y:b.y,w:b.w,h:b.h};
        below.h += below.y-split;
        below.y=split;
        above.h=split-above.y;
      }
    }
  }
  protectFigureEdges(blocks, figures.labels, figures.backgrounds, keep);
  const accepted = blocks.filter(block => {
    const collision = [...images, ...keep, ...blocks].find(other => other !== block && overlaps(other, block));
    if (collision) reviewReasons.push({kind:'erase-overlap',text:block.text,region:region(block),obstacle:region(collision)});
    return !collision;
  });
  for (const block of accepted) {
    for (const f of block.formulas) {
      const adjacent = runs.filter(r => !f.members!.includes(r) && overlaps(f,r) &&
        Math.abs(r.base-f.baseline)>block.font*.65);
      if (adjacent.length) f.exclude = adjacent;
    }
    if (block.role !== 'body' && block.role !== 'heading') continue;
    const bottom = block.y + block.h;
    const limits = [...images, ...keep, ...blocks].filter(o => o !== block && o.y >= bottom && o.x < block.x + block.w && o.x + o.w > block.x);
    block.extraHeight = Math.max(0, Math.min(block.font * 1.15, height - bottom - 2, ...limits.map(o => o.y - bottom - 2)));
  }
  // Include the reserved space below neighboring translations, including
  // blocks later in reading order, before allocating horizontal space.
  const occupied = [...images, ...keep, ...paintedPaths, ...blocks.map(b => ({
    x: b.x, y: b.y, w: b.w, h: b.h + (b.extraHeight ?? 0)
  }))];
  for (const block of accepted) {
    if (block.role !== 'heading') continue;
    const bottom = block.y + block.h;
    // A nearby paragraph with the same left margin supplies the column edge.
    // Do not infer a column for a centered title or from a paragraph across a gutter.
    const column = accepted.filter(b => b.role === 'body' && Math.abs(b.x - block.x) <= block.font * .35
      && b.y >= bottom && b.y - bottom <= block.font * 3).sort((a,b) => a.y-b.y)[0];
    if (!column || column.w <= block.w) continue;
    const bandBottom = bottom + (block.extraHeight ?? 0);
    let right = Math.min(column.x + column.w, width);
    for (const b of occupied) {
      if (b.x < right && b.x + b.w > block.x + block.w && b.y < bandBottom && b.y + b.h > block.y)
        right = Math.min(right, b.x - 2);
    }
    if (right > block.x + block.w) block.typesetWidth = right - block.x;
  }
  const scanned = !runs.some(r => /\p{L}{2}/u.test(r.str) && r.y > height * .1 && r.y < height * .9)
    && (!reviewReasons.length || images.some(img => img.w * img.h > width * height * .5));
  return { width, height, rotation, blocks: accepted, displayEquations: equations.regions, scanned,
    reviewReasons, review: reviewReasons.length > 0 };
}
