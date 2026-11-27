import { useEffect, useRef, useState } from 'react';
import type { PDFDocumentProxy } from 'pdfjs-dist';
import type { PdfDocumentInfo } from '../../types';
import { useAppStore } from '../../stores/useAppStore';
import { extractPageDraft, translateParagraph, type Paragraph } from '../../services/pageReading';
import { excerptsToHtml } from '../../services/readingExcerpts';
import { startClipboardWrite } from '../../utils';

function Passage({parts}: {parts: Paragraph['parts']}) {
  return <>{parts?.map((p,i)=>p.image ? <img key={i} className="inline-block max-w-full align-middle" src={p.image} width={p.width} alt={p.text}/> : p.text)}</>;
}

export function PageReading({doc,info,page,close}:{doc:PDFDocumentProxy;info:PdfDocumentInfo;page:number;close:()=>void}) {
  const [rows,setRows]=useState<Paragraph[]>([]);
  const [busy,setBusy]=useState(true);
  const [message,setMessage]=useState('');
  const job=useRef<AbortController|null>(null);
  const [snapshot]=useState(()=>useAppStore.getState());
  const closeButton=useRef<HTMLButtonElement>(null);
  const needed=(row:Paragraph)=>row.parts?.some(p=>p.translate);
  async function run(source:Paragraph[], only?:string) {
    job.current?.abort();
    const controller=new AbortController();
    job.current=controller;
    const {signal}=controller;
    setBusy(true);setMessage('');
    try {
      const list=source.length ? [...source] : await extractPageDraft(doc,page,signal);
      signal.throwIfAborted();
      setRows([...list]);
      if(!list.length)setMessage('本页没有可提取文字，可能是扫描页。');
      for(const [i,row] of list.entries()) {
        if(row.translation || !needed(row) || (only && only!==row.key))continue;
        try {
          const translation=await translateParagraph(row,info,snapshot.settings,snapshot.serverStatus,signal);
          signal.throwIfAborted();
          list[i]={...row,translation,failed:false};
        } catch {
          signal.throwIfAborted();
          list[i]={...row,failed:true};
        }
        setRows([...list]);
      }
    } catch {
      if(job.current===controller)setMessage(signal.aborted?'生成已停止':'读取本页失败，请重试。');
    } finally { if(job.current===controller){job.current=null;setBusy(false);} }
  }
  useEffect(()=>{
    closeButton.current?.focus({preventScroll:true});
    void run([]);
    return ()=>{job.current?.abort();job.current=null;};
  },[doc,page]);
  const pending=rows.filter(r=>needed(r)&&!r.translation);
  async function copy() {
    const title=info.name+' · 第 '+page+' 页';
    const markdown=['# '+title,...rows.map(row=>[row.text,row.translation?.localFallback?'本地模型翻译':'',row.translation?.text].filter(Boolean).join('\n\n'))].join('\n\n');
    const ok=await startClipboardWrite(Promise.resolve({markdown,html:excerptsToHtml(info.name,rows)}));
    snapshot.pushToast(ok?'success':'error',ok?'已复制本页双语稿':'复制失败，请重试。');
  }
  return <section role="region" aria-label="本页双语稿" className="absolute inset-0 z-40 flex flex-col bg-surface text-ink" onKeyDown={e=>{if(e.key==='Escape')close();}}>
    <header className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-3">
      <div className="mr-auto min-w-0"><strong className="break-all">{info.name}</strong>
        <div className="text-xs text-ink-muted" aria-live="polite">第 {page} 页 · {rows.length ? '已译 '+rows.filter(r=>r.translation).length+'/'+rows.filter(needed).length+' 段' : busy?'正在提取原文…':message}</div></div>
      {busy ? <button className="btn-secondary" onClick={()=>job.current?.abort()}>停止生成</button> :
        (pending.some(r=>!r.failed) || !rows.length && !message.startsWith('本页没有')) && <button className="btn-secondary" onClick={()=>void run(rows)}>继续生成</button>}
      <button className="btn-secondary" disabled={!rows.length} onClick={()=>void copy()}>复制本页双语稿</button>
      <button ref={closeButton} className="btn-secondary" onClick={close}>返回 PDF</button>
    </header>
    <div className="flex-1 overflow-auto px-6 py-5"><div className="mx-auto max-w-3xl">
      {message && <p role="status">{message}</p>}
      {rows.map(row=><article key={row.key} className="border-b border-line py-4">
        <p lang="en" className="leading-relaxed"><Passage parts={row.parts}/></p>
        {row.translation && <p lang="zh-CN" className="mt-2 leading-relaxed text-ink-muted"><Passage parts={row.translation.parts}/>
          {row.translation.localFallback && <small>（本地模型翻译）</small>}</p>}
        {row.failed && <button className="mt-2 text-sm text-accent" disabled={busy} onClick={()=>void run(rows,row.key)}>翻译失败 · 重试此段</button>}
      </article>)}
    </div></div>
  </section>;
}
