import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { openPdf } from '../src/services/pdfService';
import { analyzePage } from '../src/services/pageLayout';
import { TranslationPaper, type SegmentResult } from '../src/components/PdfViewer/TranslationPaper';

async function analyze(data: string) {
  const input=await openPdf(Uint8Array.from(atob(data), c=>c.charCodeAt(0)).buffer);
  if (!input.ok) throw Error(input.error.message);
  const page=await input.doc.getPage(1);
  const source=document.createElement('canvas'), viewport=page.getViewport({scale:1});
  source.width=viewport.width;
  source.height=viewport.height;
  await page.render({canvas:source,viewport,recordOperations:true}).promise;
  const layout=await analyzePage(input.doc,page,null,source);
  return {page,source,layout};
}

// Hold the React root across content replacement and real PDF reanalysis, so a
// stale reason cannot be hidden by remounting the entire test between assertions.
export async function noticeProof(clean: string, conflict: string) {
  const papers=await Promise.all([analyze(clean),analyze(conflict)]);
  const host=document.createElement('main');
  document.body.replaceChildren(host);
  const root=createRoot(host);
  const short='简短译文。', long='用于测量当前段落是否仍能在本栏直接完整显示。'.repeat(30);
  const ids=papers[0].layout.blocks.map(b=>b.id);
  if (ids.length!==3 || papers[1].layout.blocks.length!==2) throw Error('Unexpected fixture regions');
  const rows=[];
  async function check(name:string, index:number, values:SegmentResult[], overflow:number[], review:boolean) {
    const model=papers[index];
    const results=Object.fromEntries(values.map((value,i)=>[ids[i],value]));
    flushSync(()=>root.render(<TranslationPaper {...model} scale={1} results={results} onRetry={()=>{}} onLocate={()=>{}} />));
    await document.fonts.ready;
    for(let i=0;i<12;i++) await new Promise(requestAnimationFrame);
    const note=host.querySelector<HTMLElement>('.paper-notice');
    const reasons=JSON.parse(note?.dataset.overflows || '[]') as {id:string;contentHeight:number;availableHeight:number}[];
    const buttons=Array.from(host.querySelectorAll('section')).filter(s=>s.querySelector(':scope > button')?.textContent==='展开全文').map(s=>s.dataset.block);
    const expected=overflow.map(i=>ids[i]).sort().join();
    const text=[overflow.length?'本页有段落无法完全对齐':'',review?'部分版面保留原貌，待核对':''].filter(Boolean).join(' · ');
    if ((note?.textContent||'')!==text || reasons.map(r=>r.id).sort().join()!==expected ||
      buttons.sort().join()!==expected || reasons.some(r=>r.contentHeight<=r.availableHeight) ||
      Boolean(model.layout.reviewReasons.length)!==review) throw Error(name+': '+JSON.stringify({text:note?.textContent,reasons,buttons}));
    rows.push({name,notice:text,overflow:reasons,review:model.layout.reviewReasons,buttons});
  }
  const a={text:short}, b={text:long};
  await check('fits',0,[a,a,a],[],false);
  await check('two-overflows',0,[b,b,a],[0,1],false);
  await check('add-conflict',1,[b,b],[0,1],true);
  await check('fix-first',1,[a,b],[1],true);
  await check('fix-last',1,[a,a],[],true);
  await check('overflow-again',1,[a,b],[1],true);
  await check('resolve-conflict-only',0,[a,b,a],[1],false);
  await check('retry-error',0,[a,{error:'受控失败'},a],[],false);
  await check('retry-pending',0,[a,{},a],[],false);
  await check('retry-success',0,[a,a,a],[],false);
  await check('last-block-overflows',0,[a,a,b],[2],false);
  await check('reanalyze-removes-last-block',1,[a,a],[],true);
  await check('document-restored',0,[a,a,a],[],false);
  root.unmount();
  return rows;
}
