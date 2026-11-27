import type { PDFDocumentProxy } from 'pdfjs-dist';
import type { AppSettings, PdfDocumentInfo, ServerStatus } from '../types';
import { pageReadingAtoms } from './excerptMath';
import { cleanSelectionText, findJoinedSpellings } from './pdfTextService';
import { translateReadingExcerpt } from './excerptTranslation';
import type { ReadingExcerpt } from './readingExcerpts';

type Atom = Awaited<ReturnType<typeof pageReadingAtoms>>['atoms'][number];
type Parts = NonNullable<ReadingExcerpt['parts']>;
export type Paragraph = ReadingExcerpt & { failed?: boolean };
const median = (values: number[]) => values.sort((a,b)=>a-b)[Math.floor(values.length/2)] || 10;
const hasWords = (a:Atom) => /[a-z]{3}/i.test(a.text) && !a.formula;

function lines(items: Atom[]) {
  const rows: Atom[][] = [];
  for (const item of items.slice().sort((a,b)=>a.y-b.y || a.x-b.x)) {
    const row = rows.at(-1);
    if (row && Math.abs(row[0].y-item.y) <= .42*Math.max(row[0].h,item.h)) row.push(item);
    else rows.push([item]);
  }
  return rows.map(row=>row.sort((a,b)=>a.x-b.x));
}

// Search for a persistent whitespace gutter, with actual body lines on both sides.
function columns(rows: Atom[][], width: number) {
  let best = 0, gutter = 0;
  for (let fraction=.40; fraction<=.60; fraction+=.01) {
    const x=width*fraction;
    let both=0, across=0;
    for (const row of rows) {
      const words=row.filter(hasWords);
      if (words.some(a=>a.x<x && a.right>x)) across++;
      else if (words.some(a=>a.right<x-2) && words.some(a=>a.x>x+2)) both++;
    }
    const score=both-across;
    if (both>=4 && score>best) { best=score; gutter=x; }
  }
  if (!gutter) return [rows];
  const groups: Atom[][][]=[];
  let left:Atom[][]=[], right:Atom[][]=[];
  const flush=()=>{groups.push(left,right);left=[];right=[];};
  for (const [index,row] of rows.entries()) {
    const spans=(line:Atom[])=>line.some(a=>a.x<gutter && a.right>gutter);
    // A row of authors between a full-width title and affiliation is also a header.
    if (index>0 && index+1<rows.length && spans(rows[index-1]) && spans(rows[index+1])) {
      flush();groups.push([row]);continue;
    }
    if (row.some(a=>a.x<gutter && a.right>gutter)) { flush();groups.push([row]);continue; }
    const l=row.filter(a=>a.right<=gutter), r=row.filter(a=>a.right>gutter);
    if(l.length)left.push(l);
    if(r.length)right.push(r);
  }
  flush();
  return groups;
}

export async function extractPageDraft(doc: PDFDocumentProxy, page: number, signal: AbortSignal) {
  const {atoms,width,height}=await pageReadingAtoms(await doc.getPage(page),signal);
  const groups=columns(lines(atoms.filter(a=>!(a.y>.92*height && /^[\d\s]+$/.test(a.text.trim())))),width);
  const hyphenated = groups.flatMap(rows=>rows.map(row=>row.map(a=>a.text).join(''))).join('\n');
  const joined=await findJoinedSpellings(hyphenated,page,doc.numPages,async n=>{
    const content=await (await doc.getPage(n)).getTextContent();
    return content.items.map(item=>'str' in item?item.str:'').join(' ');
  },()=>!signal.aborted);
  signal.throwIfAborted();
  const entries: Paragraph[]=[];
  for(const rows of groups) {
    if(!rows.length) continue;
    const left=Math.min(...rows.map(r=>r[0].x));
    const right=Math.max(...rows.map(r=>r.at(-1)!.right));
    let paragraph:Atom[][]=[];
    function flush() {
      if(!paragraph.length)return;
      const formulas:Parts=[];
      const raw=paragraph.map(row=>row.map((a,i)=>{
        const space=i && a.x-row[i-1].right>.13*a.h ? ' ' : '';
        return space+(a.formula ? '\uE000'+(formulas.push(a.formula)-1)+'\uE001' : a.text);
      }).join('')).join('\n');
      const parts=cleanSelectionText(raw,joined).split(/(\uE000\d+\uE001)/).filter(Boolean).map(s=>
        s.startsWith('\uE000') ? formulas[Number(s.slice(1,-1))] : {text:s,translate:/[\p{L}]/u.test(s)});
      entries.push({ key:'page-reading/v1/'+page+'/'+entries.length,page,text:parts.map(p=>p.text).join(''),
        parts,top:paragraph[0][0].y/height,left:paragraph[0][0].x/width,notes:[],history:[] });
      paragraph=[];
    }
    const body=median(rows.map(row=>Math.max(...row.map(a=>a.h))));
    const captionStart=(row:Atom[])=>/^(?:Figure|Fig\.|Table)\s*\d/i.test(row.map(a=>a.text).join(' '));
    const chartLabels=new Set<Atom[]>();
    for(const [i,row] of rows.entries()) {
      if(!captionStart(row))continue;
      const labels:Atom[][]=[];
      for(let j=i-1;j>=0;j--) {
        const line=rows[j];
        if(rows[j+1][0].y-line[0].y>3.5*body || line.some(a=>a.h>.85*body || a.text.trim().length>22))break;
        labels.push(line);
      }
      if(labels.filter(line=>line.some(a=>/^\d+$/.test(a.text.trim()))).length>=2)
        labels.forEach(line=>chartLabels.add(line));
    }
    for(const row of rows) {
      if(chartLabels.has(row))continue;
      // Two widely spaced panel titles immediately above a figure caption.
      const next=rows[rows.indexOf(row)+1];
      if(next && captionStart(next) && row.length===2 && row.every(hasWords) && row[1].x-row[0].right>5*body) {
        flush();
        for(const label of row){paragraph=[[label]];flush();}
        continue;
      }
      const prev=paragraph.at(-1);
      const first=row[0], prevFirst=prev?.[0];
      const size=(r:Atom[])=>Math.max(...r.map(a=>a.h));
      const caption=captionStart(row);
      const standalone=row.some(a=>a.formula) && !row.some(hasWords);
      if(prev && prevFirst && (standalone || caption || first.y-prevFirst.y>1.53*body ||
        Math.abs(size(prev)-size(row))>.13*body || first.x-left>.8*body && first.x-prevFirst.x>.7*body ||
        (right-prev.at(-1)!.right>2*body && /[.!?:]$/.test(prev.at(-1)!.text.trim())) ||
        /bold/i.test(first.font)!==/bold/i.test(prevFirst.font))) flush();
      paragraph.push(row);
      if(standalone) flush();
    }
    flush();
  }
  return entries;
}

export async function translateParagraph(entry:Paragraph, info:PdfDocumentInfo, settings:AppSettings,
  status:ServerStatus|null, signal:AbortSignal) {
  const engine=settings.translationEngine;
  const identity=JSON.stringify([engine,status?.model,status?.local_model,status?.prompt_version,
    status?.translation_profile,status?.local_profile,settings.protectFormulas,entry.text]);
  // Split only between sentences, keeping each math token intact and every result in its paragraph.
  const batches:Parts[]=[];
  let batch:Parts=[], length=0;
  for(const part of entry.parts!) {
    const sentences=part.formula ? [part.text] : part.text.split(/(?<=[.!?]\s)(?=[A-Z0-9“"'])/);
    for(const text of sentences) {
      if(length>1200 && /[.!?]\s*$/.test(batch.at(-1)?.text || '')) { batches.push(batch); batch=[];length=0; }
      batch.push({...part,text});length+=text.length;
    }
  }
  if(batch.length)batches.push(batch);
  const translated:Parts=[];
  let localFallback=false;
  for(const [i,parts] of batches.entries()) {
    const text=parts.map(p=>p.text).join('');
    const {value}=await translateReadingExcerpt({...entry,key:entry.key+'/'+identity+'/'+i,text,parts},info,engine,settings,signal,status?.model);
    translated.push(...value.parts ?? [{text:value.text,translate:false}]);
    localFallback ||= !!value.localFallback;
  }
  return {text:translated.map(p=>p.text).join(''),parts:translated,localFallback};
}
