import type { PDFDocumentProxy, PDFPageProxy } from 'pdfjs-dist';
import type { TextItem } from 'pdfjs-dist/types/src/display/api';
import type { MarkRegion } from '../types';
import type { ReadingExcerpt } from './readingExcerpts';

interface Run {
  s: string; x: number; y: number; h: number; w: number;
  angle: number; dir: string; fontId: string; eol: boolean;
  font: string; mathFont: boolean; partial: boolean; start: number;
}
interface Rule { left: number; right: number; y: number }
interface Piece { start: number; end: number; expression?: string; page: number; runs?: Run[]; image?: string; width?: number }
const operator = /[=+√∑∫∏∂∈≤≥≈±∞∇∝×÷·−^_¹²³⁰⁴-⁹ⁿ₀-₉]|\b(?:[A-Za-z]|\d+)\s*[/−-]\s*(?:[A-Za-z]|\d+)\b/u;
const compact = (s: string) => s.replace(/\s/g, '');


async function pageLayout(page: PDFPageProxy) {
  const [{ OPS, Util }, content, ops] = await Promise.all([
    import('pdfjs-dist'), page.getTextContent(), page.getOperatorList(),
  ]);
  // Only horizontal stroked paths with zero vertical extent can be rules.
  // Ignore form XObjects, whose coordinates use a separate graphics context.
  const rules: Rule[] = [];
  let matrix = [1, 0, 0, 1, 0, 0], formDepth = 0;
  const stack: number[][] = [];
  ops.fnArray.forEach((op, i) => {
    const args = ops.argsArray[i];
    if (op === OPS.paintFormXObjectBegin) { formDepth++; return; }
    if (op === OPS.paintFormXObjectEnd) { formDepth--; return; }
    if (formDepth) return;
    if (op === OPS.save) stack.push(matrix);
    else if (op === OPS.restore) matrix = stack.pop() ?? matrix;
    else if (op === OPS.transform) matrix = Util.transform(matrix, args);
    else if (op === OPS.constructPath && args[0] === OPS.stroke && matrix[1] === 0 && matrix[2] === 0) {
      const b = args[2];
      if (b && b[1] === b[3] && b[2] > b[0] && matrix[0] > 0)
        rules.push({ left: matrix[0]*b[0]+matrix[4], right: matrix[0]*b[2]+matrix[4], y: matrix[3]*b[1]+matrix[5] });
    }
  });
  let offset = 0;
  const runs = content.items.filter((item): item is TextItem => 'str' in item).map(t => {
    const name: string = page.commonObjs.has(t.fontName) ? page.commonObjs.get(t.fontName)?.name ?? '' : '';
    const start = offset;
    offset += t.str.length;
    return { s: t.str, start, font: name, angle: Math.atan2(t.transform[1],t.transform[0]),
      dir:t.dir, fontId:t.fontName, eol:t.hasEOL, x: t.transform[4], y: t.transform[5], h: t.height,
      w: t.width, partial: !!(t.transform[1] || t.transform[2] || t.dir !== 'ltr'),
      mathFont: /(?:^|\+)(?:CM(?:MI|SY|EX|BX|R)\d+|MS[AB]M\d+)|Math/i.test(name) };
  });
  return { runs, rules };
}

// A line of plain Unicode is shared by text/plain and the rich image's alt.
function literal(run: Run) {
  const s = run.s.trim();
  if (!s || !/^[\p{L}0-9.,()|/+\-=\s·×∗−≤≥≈∈±∞÷¹²³⁰⁴-⁹ⁿ₀-₉]+$/u.test(s)) return null;
  return s.replace(/\|/g,' | ').replace(/[∗×·]/g,' * ').replace(/=/g,' = ');
}

function linear(runs: Run[], rules: Rule[], level = 0): string | null {
  if (!runs.length || level > 4 || runs.some(r => r.partial || !r.h)) return null;
  const base = runs[0];
  let expression = '', last: Run | undefined;
  for (let i = 0; i < runs.length; i++) {
    const r = runs[i];
    const rule = rules.find(line => Math.abs(line.left-r.x) < .12*r.h &&
      line.y < r.y && r.y-line.y < r.h && line.right >= r.x+r.w-.1*r.h);
    if (rule) {
      const inside: Run[] = [];
      for (const next of runs.slice(i)) {
        if (next.x < rule.left-.14*r.h || next.x+next.w > rule.right+.14*r.h ||
            Math.abs(next.y-rule.y) > 1.8*r.h) break;
        inside.push(next);
      }
      const split = inside.findIndex(t => t.y < rule.y);
      if (split < 1 || inside.slice(split).some(t => t.y >= rule.y)) return null;
      const other = rules.filter(l => l !== rule);
      const top = linear(inside.slice(0, split), other, level+1);
      const bottom = linear(inside.slice(split), other, level+1);
      if (!top || !bottom) return null;
      expression += `(${top}) / (${bottom})`;
      i += inside.length-1;
      last = undefined;
      continue;
    }
    if (r.s === '√') {
      const bar = rules.find(l => Math.abs(l.left-r.x-r.w) < .16*r.h && Math.abs(l.y-r.y) < .2*r.h);
      if (!bar) return null;
      const under: Run[] = [];
      for (const next of runs.slice(i+1)) {
        if (next.x < bar.left-.15*r.h || next.x+next.w > bar.right+.15*r.h ||
            next.y >= bar.y || bar.y-next.y > 1.6*r.h) break;
        under.push(next);
      }
      const inner = linear(under, rules.filter(l => l !== bar), level+1);
      if (!inner) return null;
      expression += `sqrt(${inner})`;
      i += under.length;
      last = undefined;
      continue;
    }
    const val = literal(r);
    if (!val) return null;
    const dy = (r.y-base.y)/base.h;
    if (r.h < .86*base.h && Math.abs(dy) >= .09 && Math.abs(dy) < .85) {
      if (!last || last.h < .86*base.h || !/[A-Za-z0-9)}]$/.test(expression) || Math.abs(r.x-last.x-last.w) > .35*base.h) return null;
      const label = val.trim();
      expression += (dy > 0 ? '^' : '_') + (/^\w+$/.test(label) ? label : '('+label+')');
    } else {
      if (Math.abs(dy) > .09 || Math.abs(r.h/base.h-1) > .18 ||
          (last && (r.x < last.x+last.w-.3*base.h || r.x-last.x-last.w > 1.6*base.h))) return null;
      expression += val;
    }
    last = r;
  }
  return expression.replace(/\s+/g,' ').trim();
}

function detect(runs: Run[], rules: Rule[], page: number, pieces: Piece[], layout: Run[], pageDraft = false) {
  // A PDF fraction rule can start at the wider denominator. Confirm both
  // entire rows on the source page before interpreting the bar as division.
  const completeRules: Rule[] = [];
  const fractions = new Map<Run, { end: Run; expression: string }>();
  const nestedFractions = new Map<Run, {end:Run;expression:string}>();
  const ink = runs.filter(r=>r.s.trim());
  for (const rule of rules) {
    const rows = layout.filter(r=>r.s.trim() && r.x>=rule.left-.8 && r.x+r.w<=rule.right+.8 &&
      Math.abs(r.y-rule.y)<(pageDraft ? 2 : 1.25)*r.h);
    const complete = rows.length && rows.every(r=>ink.some(t=>!t.partial && r.s===t.s && r.x===t.x && r.y===t.y));
    if (!complete) continue;
    completeRules.push(rule);
    const upper=rows.filter(r=>r.y>rule.y), lower=rows.filter(r=>r.y<rule.y);
    if (!upper.length || !lower.length || (!pageDraft && (upper.some(r=>Math.abs(r.y-upper[0].y)>.3) ||
        lower.some(r=>Math.abs(r.y-lower[0].y)>.3))) || rows.some((r,i)=>i<upper.length ? r.y<=rule.y : r.y>=rule.y)) continue;
    const left = Math.min(...rows.map(r=>r.x));
    const right = Math.max(...rows.map(r=>r.x+r.w));
    const tolerance = .4 * Math.min(upper[0].h,lower[0].h);
    const center = (line: Run[]) => (Math.min(...line.map(r=>r.x))+Math.max(...line.map(r=>r.x+r.w)))/2;
    if (Math.abs(left-rule.left)>tolerance || Math.abs(right-rule.right)>tolerance ||
        Math.abs(center(upper)-center(lower))>tolerance) continue;
    const first=ink.findIndex(r=>r.x===rows[0].x && r.y===rows[0].y);
    if(first<0 || !rows.every((r,i)=>{const t=ink[first+i];return t && !t.partial && t.s===r.s && t.x===r.x && t.y===r.y})) continue;
    const nested = pageDraft ? rules.filter(other=>other!==rule && other.left>=rule.left-.5 && other.right<=rule.right+.5) : [];
    const numerator=linear(upper,nested), denominator=linear(lower,nested);
    if(numerator && denominator) {
      const side=(value: string) => /^[\p{L}\p{N}_^]+(?:\([^()]*\))?$/u.test(value) ? value : '('+value+')';
      // Stacked scripts or roots can also sit inside a larger display equation.
      // Only replace that complex fraction when it fills the entire math group.
      const stackedRows = [...upper].some(r=>Math.abs(r.y-upper[0].y)>.3) ||
        lower.some(r=>Math.abs(r.y-lower[0].y)>.3);
      (stackedRows ? nestedFractions : fractions).set(ink[first],{end:ink[first+rows.length-1],expression:side(numerator)+' / '+side(denominator)});
    }
  }
  let group: Run[] = [];
  function flush() {
    if (!group.length) return;
    const joined = group.map(r => r.s).join('');
    const hasScript = group.some((r,i) => i && r.h < group[0].h*.86 && Math.abs(r.y-group[0].y) > .09*group[0].h);
    const stacked = group.some((r,i) => i > 0 && r.x < group[i-1].x+group[i-1].w-.2*r.h &&
      Math.abs(r.y-group[i-1].y) > .2*r.h);
    if (operator.test(joined) || hasScript || stacked || group.some(r => /CMMI|CMSY|Math/i.test(r.font))) {
      const tag = group.length > 1 && /^\(\d+\)$/.test(group.at(-1)!.s) &&
        group.at(-1)!.x-group.at(-2)!.x-group.at(-2)!.w > 2*group[0].h ? group.at(-1) : undefined;
      const body = tag ? group.slice(0,-1) : group;
      const nested=nestedFractions.get(body[0]);
      const expression = nested && nested.end===body.at(-1) ? nested.expression : linear(body,completeRules);
      pieces.push({ start: group[0].start, end: group.at(-1)!.start+group.at(-1)!.s.length,
        runs: group, expression: expression ? expression+(tag ? ' '+tag.s : '') : undefined, page });
    }
    group = [];
  }
  for (let i=0;i<ink.length;i++) {
    const run=ink[i];
    const fraction=fractions.get(run);
    if(fraction) {
      flush();
      const end=ink.indexOf(fraction.end,i);
      pieces.push({start:run.start,end:fraction.end.start+fraction.end.s.length,
        expression:fraction.expression,runs:ink.slice(i,end+1),page});
      i=end;
      continue;
    }
    // Citation suffixes and author-footnote signs belong to surrounding text.
    if ((run.s==='+' && /\[[\w-]+$/.test(ink[i-1]?.s ?? '') && /^\d+\]/.test(ink[i+1]?.s ?? '')) ||
        (/^[∗†‡]$/.test(run.s) && !group.length && !ink[i+1]?.mathFont)) { flush(); continue; }
    if (pageDraft && /^(?:and|or|for|where|of|in|by|the|is)$/i.test(run.s.trim())) { flush(); continue; }
    const words = /\b[A-Za-z]{2,}\s+[A-Za-z]{2,}\b/.test(run.s);
    const last = group.at(-1);
    if (last && !run.mathFont && Math.abs(run.y-last.y) > 1.9*Math.max(last.h,run.h)) flush();
    const script = group.length && last && /^[A-Za-z0-9]+$/.test(run.s) &&
      run.h < .86*last.h && Math.abs(run.y-last.y) >= .09*last.h &&
      Math.abs(run.x-last.x-last.w) <= .35*last.h;
    const equationNumber = group.length && /^\(\d+\)$/.test(run.s);
    // PDF producers also use ordinary text fonts for variables and scripts.
    // A short operand alone is insufficient: flush() requires separate math evidence.
    const operand = /^(?:[A-Za-z]|[A-Z]{2,3}|[0-9]+|[(),·−/-])$/.test(run.s.trim());
    const embeddedLabel = last && ink[i+1]?.mathFont && /^[A-Za-z][\w-]*$/.test(run.s) &&
      (Math.abs(run.y-last.y) > .09*last.h || run.s.endsWith('-'));
    if ((run.mathFont && (!words || /^(?:arg|lim)\s+(?:min|max|inf|sup)$/.test(run.s.trim()))) || (!words && (operator.test(run.s) || operand)) || embeddedLabel || script || equationNumber) group.push(run);
    else flush();
  }
  flush();
}

// Reconcile the anchored PDF text with the saved quote before replacing any
// characters. Spaces/newlines can differ between PDF.js and DOM Selection.
function applyPieces(entry: ReadingExcerpt, extracted: string, pieces: Piece[]) {
  if (!pieces.length) return false;
  // Selection cleanup can join a hyphenated word across PDF text lines.
  // Align actual characters; preserve the user's saved spelling in prose.
  const quote=compact(entry.text);
  const indices=[0];
  let matched=0;
  for (let i=0;i<extracted.length;i++) {
    const c=extracted[i];
    if (!/\s/.test(c)) {
      if (c===quote[matched]) matched++;
      else if (!(c==='-' && /[a-z]/i.test(extracted[i-1] ?? '') && /[a-z]/i.test(quote[matched] ?? ''))) return false;
    }
    indices.push(matched);
  }
  if (matched!==quote.length) return false;
  const offsets: number[] = [];
  for (let i=0; i<entry.text.length; i++) if (/\S/.test(entry.text[i])) offsets.push(i);
  let cursor = 0;
  const parts: NonNullable<ReadingExcerpt['parts']> = [];
  const addProse = (text: string) => {
    if (text) parts.push({ text, translate: /[\p{L}\p{N}]/u.test(text) });
  };

  for (const p of pieces) {
    const start = offsets[indices[p.start]];
    const end = offsets[indices[p.end]-1]+1;
    addProse(entry.text.slice(cursor,start));
    const raw = entry.text.slice(start,end);
    const formula = p.expression ?? raw.replace(/\s+/g,' ').trim();
    parts.push({ text: formula, raw, translate: false, formula: true, image: p.image, width: p.width });
    cursor = end;
  }
  addProse(entry.text.slice(cursor));
  entry.parts = parts;
  return true;
}

// Render only the selected rectangle. PNG data travels in text/html, never
// in Markdown or IndexedDB. PDF.js applies the page rotation and crop box.
async function illustrate(page: PDFPageProxy, piece: Piece, regions: ReadingExcerpt['regions'], rules: Rule[] = []) {
  const viewport = page.getViewport({ scale: 2 });
  const points: number[][] = [];
  for (const r of piece.runs ?? []) {
    // CMEX extensible operators are drawn below the PDF text baseline.
    const bottom = r.y - r.h * (/CMEX/.test(r.font) ? 1.25 : .22);
    const top = r.y + r.h * (/CMEX/.test(r.font) ? .05 : .74);
    points.push(viewport.convertToViewportPoint(r.x,bottom), viewport.convertToViewportPoint(r.x+r.w,top));
  }
  for (const r of regions ?? []) {
    if (r.pageNumber !== page.pageNumber) continue;
    points.push([r.left*viewport.width,r.top*viewport.height],
      [(r.left+r.width)*viewport.width,(r.top+r.height)*viewport.height]);
  }
  if (!points.length) return;
  const xs = points.map(p=>p[0]), ys = points.map(p=>p[1]);
  const x = Math.max(0,Math.floor(Math.min(...xs))-2), y = Math.max(0,Math.floor(Math.min(...ys))-2);
  const w = Math.min(viewport.width,Math.ceil(Math.max(...xs))+2)-x;
  const h = Math.min(viewport.height,Math.ceil(Math.max(...ys))+2)-y;

  if (w<=0 || h<=0 || w*h>12000000) return;
  const canvas = document.createElement('canvas');
  canvas.width=w; canvas.height=h;
  try {
    await page.render({canvas,viewport,transform:[1,0,0,1,-x,-y],background:'white'}).promise;
    // In dense inline math the bounding rectangle can touch the preceding
    // line above short glyphs. Clip to selected glyphs plus any vector rules.
    // Display equations retain their entire annotated rectangle.
    if (!regions?.length && points.length && !viewport.rotation && piece.runs?.every(r=>!r.partial)) {
      const mask = document.createElement('canvas');
      mask.width=canvas.width; mask.height=canvas.height;
      const ctx=mask.getContext('2d')!;
      ctx.fillStyle='white'; ctx.fillRect(0,0,mask.width,mask.height);
      ctx.beginPath();
      const ink = (a:number[], b:number[], pad:number) => ctx.rect(Math.min(a[0],b[0])-x-pad,
        Math.min(a[1],b[1])-y-pad,Math.abs(a[0]-b[0])+2*pad,Math.abs(a[1]-b[1])+2*pad);
      for(let i=0;i<points.length;i+=2) ink(points[i],points[i+1],.8);
      for(const rule of rules) ink(viewport.convertToViewportPoint(rule.left,rule.y),
        viewport.convertToViewportPoint(rule.right,rule.y),1.5);
      ctx.clip(); ctx.drawImage(canvas,0,0);
      piece.image=mask.toDataURL('image/png');
      mask.width=mask.height=0;
    } else piece.image=canvas.toDataURL('image/png');
    piece.width=Math.ceil(w*2/3);
  } finally { canvas.width=canvas.height=0; }
}

function legacyRange(entry: ReadingExcerpt, runs: Run[], page: PDFPageProxy) {
  const positions: number[] = [];
  const source=runs.map(r=>r.s).join('');
  for(let i=0;i<source.length;i++) if (/\S/.test(source[i])) positions.push(i);
  const quote=compact(entry.text), flat=compact(source);
  if (!quote) return;
  const viewport=page.getViewport({scale:1});
  const matches=[];
  for(let i=flat.indexOf(quote); i>=0; i=flat.indexOf(quote,i+1)) {
    const start=positions[i], end=positions[i+quote.length-1]+1;
    const first=runs.find(r=>r.start<=start && r.start+r.s.length>start);
    if (!first) continue;
    const [,y]=viewport.convertToViewportPoint(first.x,first.y);
    if (entry.regions?.length && !entry.regions.some(r=>r.pageNumber===entry.page &&
      y/viewport.height>=r.top-.015 && y/viewport.height<=r.top+r.height+.015)) continue;
    matches.push(`${entry.page}:${start}-${entry.page}:${end}`);
  }
  return matches.length===1 ? matches[0] : undefined;
}

function selectRuns(runs: Run[], from: number, to: number, offset: number) {
  const selected: Run[]=[];
  let extracted='';
  for (const r of runs) {
    const a=Math.max(0,from-r.start), b=Math.min(r.s.length,to-r.start);
    if (a>=b) continue;
    const s=r.s.slice(a,b);
    selected.push({...r,s,start:offset+extracted.length,partial:r.partial || a>0 || b<r.s.length});
    extracted+=s;
  }
  return {selected,extracted};
}

// Project the PDF's own positioned text onto the saved viewport rectangle.
// DOM text-layer boxes can drift with font substitution and zoom.
function areaText(page: PDFPageProxy, box: MarkRegion, runs: Run[], rules: Rule[], entry: ReadingExcerpt) {
  const viewport = page.getViewport({scale:1});
  const context = document.createElement('canvas').getContext('2d')!;
  const left=box.left*viewport.width, right=(box.left+box.width)*viewport.width;
  const top=box.top*viewport.height, bottom=(box.top+box.height)*viewport.height;
  const selected: Run[]=[];
  let extracted='', lineBreak=false;
  for (const r of runs) {
    if (!r.s) { lineBreak ||= r.eol; continue; }
    const dx=Math.cos(r.angle), dy=Math.sin(r.angle);
    const inside=(distance: number)=>{
      const [x,y]=viewport.convertToViewportPoint(r.x+dx*distance-dy*.25*r.h, r.y+dy*distance+dx*.25*r.h);
      return x>=left && x<=right && y>=top && y<=bottom;
    };
    const startInside=inside(0), endInside=inside(r.w);
    let s=r.s;
    if (!startInside || !endInside) {
      const a=viewport.convertToViewportPoint(r.x-dy*.25*r.h,r.y+dx*.25*r.h);
      const b=viewport.convertToViewportPoint(r.x+dx*r.w-dy*.25*r.h,r.y+dy*r.w+dx*.25*r.h);
      if (Math.max(a[0],b[0])<left || Math.min(a[0],b[0])>right ||
          Math.max(a[1],b[1])<top || Math.min(a[1],b[1])>bottom || !r.w || r.dir==='ttb') continue;
      context.font=`100px "${r.fontId}"`;
      const chars=Array.from(r.s);
      const widths=chars.map(c=>context.measureText(c).width);
      const total=widths.reduce((sum,v)=>sum+v,0);
      if (!total) continue;
      let advance=0;
      s=chars.filter((_,i)=>{
        const center=(advance+widths[i]/2)/total;
        advance+=widths[i];
        return inside((r.dir==='rtl'?1-center:center)*r.w);
      }).join('');
      if (!s) continue;
    }
    if (lineBreak && extracted && !extracted.endsWith(' ')) extracted+=' ';
    selected.push({...r,s,start:extracted.length,partial:r.partial || s!==r.s});
    extracted+=s;
    lineBreak=r.eol;
  }
  const raw=extracted.replace(/\s+/g,' ').trim();
  const pieces: Piece[]=[];
  detect(selected,rules,entry.page,pieces,runs);
  const quote={...entry,text:raw};
  const text=applyPieces(quote,extracted,pieces) ? quote.parts!.map(p=>p.text).join('') : raw;
  return {raw,text};
}

// Region notes use the original page as their authority. The PDF text layer is
// optional: a scanned formula can be saved and copied without any recognition.
async function exportArea(page: PDFPageProxy, box: MarkRegion, text: string, signal: AbortSignal) {
  const base = page.getViewport({ scale: 1 });
  const width = box.width * base.width, height = box.height * base.height;
  if (!(width > 0 && height > 0)) throw new Error('公式区域无效');
  const scale = Math.min(3, Math.sqrt(12000000/(width*height)), 8192/Math.max(width,height));
  const viewport = page.getViewport({ scale });
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1,Math.ceil(width*scale));
  canvas.height = Math.max(1,Math.ceil(height*scale));
  signal.throwIfAborted();
  const task = page.render({canvas,viewport,background:'white',
    transform:[1,0,0,1,-box.left*viewport.width,-box.top*viewport.height]});
  const cancel = () => task.cancel();
  signal.addEventListener('abort',cancel,{once:true});
  try {
    await task.promise;
    return { text:text || '图像公式，请回看原页', translate:false, formula:true,
      image:canvas.toDataURL('image/png'), width:Math.ceil(width*96/72) };
  } finally {
    signal.removeEventListener('abort',cancel);
    canvas.width=canvas.height=0;
  }
}

export async function prepareExcerptMath(pdf: PDFDocumentProxy, entries: ReadingExcerpt[], signal: AbortSignal) {
  const pages = new Map<number, ReturnType<typeof pageLayout>>();
  for (const entry of entries) {
    signal.throwIfAborted();
    // Footnote marks are raised glyphs in the PDF, often touching the next
    // word in Selection.toString(). Keep them as text, with a readable gap.
    entry.text = entry.text.replace(/(^|\s)([∗†‡])(?=[\p{L}])/gu,'$1$2 ');
    // Some older image selections also consist of a single box with no text.
    const single = entry.regions?.length === 1 ? entry.regions[0] : undefined;
    const box = single?.pageNumber === entry.page && (entry.area || !entry.text.trim()) ? single : undefined;
    if (box) {
      const page=await pdf.getPage(entry.page);
      let expression={raw:entry.text,text:entry.text};
      try {
        if (!pages.has(entry.page)) pages.set(entry.page,pageLayout(page));
        const {runs,rules}=await pages.get(entry.page)!;
        expression=areaText(page,box,runs,rules,entry);
      } catch { signal.throwIfAborted(); }
      const part = {text:expression.text || '图像公式，请回看原页',raw:expression.raw,translate:false,formula:true};
      try {
        entry.parts=[{...part,...await exportArea(page,box,part.text,signal)}];
      } catch {
        signal.throwIfAborted();
        entry.parts=[part];
      }
      continue;
    }
    if (!entry.text.trim() && entry.regions?.length) {
      const page=await pdf.getPage(entry.page);
      const content=await page.getTextContent();
      if (!content.items.some(item=>'str' in item && item.str.trim())) {
        const piece: Piece={start:0,end:0,page:entry.page};
        await illustrate(page,piece,entry.regions).catch(()=>{});
        entry.parts=[{text:'图像公式，请回看原页',raw:'',translate:false,formula:true,image:piece.image,width:piece.width}];
      }
      continue;
    }
    let key=entry.selectionKey;
    if (!key && entry.page>=1 && entry.page<=pdf.numPages) {
      try {
      const page=await pdf.getPage(entry.page);
      if (!pages.has(entry.page)) pages.set(entry.page,pageLayout(page));
      key=legacyRange(entry,(await pages.get(entry.page)!).runs,page);
      } catch { signal.throwIfAborted(); }
    }
    const anchor = /^(\d+):(\d+)-(\d+):(\d+)$/.exec(key ?? '');
    if (anchor && +anchor[1] === entry.page && +anchor[3] <= pdf.numPages) {
      let extracted = '';
      const pieces: Piece[] = [];
      try {
        for (let n=+anchor[1]; n<=+anchor[3]; n++) {
          signal.throwIfAborted();
          if (!pages.has(n)) pages.set(n,pdf.getPage(n).then(pageLayout));
          const { runs, rules } = await pages.get(n)!;
          const from = n===+anchor[1] ? +anchor[2] : 0, to = n===+anchor[3] ? +anchor[4] : Infinity;
          const slice=selectRuns(runs,from,to,extracted.length);
          const selected=slice.selected;
          extracted+=slice.extracted;
          const found: Piece[]=[];
          detect(selected,rules,n,found,runs);
          const pure = found.length===1 && selected.filter(r=>r.s.trim()).every(r=>
            r.start>=found[0].start && r.start+r.s.length<=found[0].end);
          const page=await pdf.getPage(n);
          for (const piece of found) {
            if (!piece.runs?.some(r=>r.partial)) {
              // For verified runs, the DOM selection rectangles can extend into
              // surrounding lines. Draw only glyphs and rules used by this expression.
              const region = pure && !piece.expression ? entry.regions : undefined;
              const strokes = !piece.expression || / \/ |sqrt\(/.test(piece.expression) ? rules : [];
              await illustrate(page,piece,region,strokes).catch(()=>{});
            } else if (pure && single?.pageNumber === n) {
              // A partial glyph run cannot justify rendering the whole run.
              // The original selection box still bounds the visible excerpt.
              const crop = await exportArea(page,single,entry.text,signal);
              piece.image=crop.image;
              piece.width=crop.width;
            }
            pieces.push(piece);
          }
        }
        if (applyPieces(entry,extracted,pieces) || (!pieces.length && compact(extracted)===compact(entry.text))) continue;
      } catch { signal.throwIfAborted(); }
    }
    // Unanchored, unrecognized or mismatched math has no trustworthy layout.
    // Keep identifiable prose on either side and never feed a flattened equation to translation.
    if (operator.test(entry.text)) {
      const piece: Piece = { start:0, end:entry.text.length, page:entry.page };
      // Without a matched text range, the saved selection itself is the only
      // verified region. Keep the entire passage together.
      await pdf.getPage(entry.page).then(page=>illustrate(page,piece,entry.regions)).catch(()=>{});
      applyPieces(entry,entry.text,[piece]);
    }
  }
}

/** Supply layout with indivisible formula boxes, using the same PDF evidence as excerpts. */
export async function pageReadingAtoms(page: PDFPageProxy, signal: AbortSignal) {
  const { runs, rules } = await pageLayout(page);
  const pieces: Piece[] = [];
  detect(runs, rules, page.pageNumber, pieces, runs, true);
  const source=runs.map(r=>r.s).join('');
  const citations=[...source.matchAll(/\[[\w+,\s.\-]*\d[\w+,\s.\-]*\]/g)];
  const starts = new Map(pieces.filter(piece=>!citations.some(c=>
    c.index!<=piece.start && piece.end<=c.index!+c[0].length)).map(piece => [piece.start, piece]));
  const viewport = page.getViewport({ scale: 1 });
  const atoms = [];
  let consumed = -1;
  const ink=runs.filter(r=>r.s.trim());
  for (const [index,run] of ink.entries()) {
    if (!run.s.trim() || run.start < consumed || Math.abs(run.angle) > .2) continue;
    signal.throwIfAborted();
    const piece = starts.get(run.start);
    const group = piece?.runs ?? [run];
    const raw = group.map(r => r.s).join('');
    const text = piece?.expression || (piece ? source.slice(piece.start,piece.end).replace(/\s+/g,' ') : raw);
    if (piece) consumed = piece.end;
    const points = group.flatMap(r => [viewport.convertToViewportPoint(r.x,r.y),
      viewport.convertToViewportPoint(r.x+r.w,r.y)]);
    const base = group.reduce((a,b) => a.h >= b.h ? a : b);
    // A radical's PDF baseline can be a full line above its operands. Anchor
    // it (and raised footnote signs) to adjacent prose in PDF text order.
    let baseline=base;
    if(piece || /^\d+$/.test(text)) {
      const before=ink[index-1], after=ink[index+group.length];
      const neighbours=[{r:before,gap:base.x-(before?.x+before?.w)},
        {r:after,gap:after?.x-Math.max(...group.map(r=>r.x+r.w))}];
      const near=neighbours.find(({r,gap})=>r && !r.mathFont && /[A-Za-z]/.test(r.s) &&
        gap>=-.3*r.h && gap<=.9*r.h && Math.abs(base.y-r.y)<1.35*r.h);
      if(near)baseline=near.r;
    }
    // Inline expressions with verified structure remain readable at the text's
    // normal size. Display equations and ambiguous notation keep the PDF image.
    if(piece && (!piece.expression || baseline===base)) {
      await illustrate(page,piece,undefined,rules).catch(()=>{});
    }
    atoms.push({ text, x:Math.min(...points.map(p=>p[0])), right:Math.max(...points.map(p=>p[0])),
      y:viewport.convertToViewportPoint(baseline.x,baseline.y)[1], h:baseline.h, font:base.font,
      formula:piece ? {text, formula:true, translate:false, image:piece.image, width:piece.width} : undefined });
  }
  return {atoms, width:viewport.width, height:viewport.height};
}
