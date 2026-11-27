import { useEffect, useMemo, useRef, useState } from 'react';
import { NotebookPen, X } from 'lucide-react';
import { noteFonts, type ReadingNote } from '../../services/readingNotes';
import './readingNotes.css';
import { joinLineFragments } from '../../services/readingMarks';
import { nearestPinLeft, pinSize, recoverNoteRegions } from './noteGeometry';

interface PinGroup { left: number; top: number; items: ReadingNote[] }

export function NotePins({ notes, width, height, pageNumber, layer, onOpen }: {
  notes: ReadingNote[]; width: number; height: number; pageNumber: number;
  layer: HTMLDivElement | null; onOpen: (notes: ReadingNote[]) => void;
}) {
  const hasNotes = notes.length > 0;
  const ink = useMemo(() => {
    if (!layer || !hasNotes) return [];
    const bounds = layer.getBoundingClientRect();
    return Array.from(layer.querySelectorAll('span[role="presentation"]'))
      .filter(span => span.textContent?.trim())
      .map(span => {
        const r = span.getBoundingClientRect();
        return { left: r.left - bounds.left, right: r.right - bounds.left,
          top: r.top - bounds.top, bottom: r.bottom - bounds.top };
      });
  }, [width, height, layer, hasNotes]);
  const passages = useMemo(() => notes.map(note => {
    const regions = note.regions ?? (layer ? recoverNoteRegions(note, layer) : []);
    return { note, strokes: joinLineFragments(regions.filter(r => r.pageNumber === pageNumber), width / height) };
  }), [notes, layer, width, height, pageNumber]);
  const groups: PinGroup[] = [];
  for (const { note, strokes } of passages) {
    if (note.page !== pageNumber) continue;
    const anchor = strokes[0];
    const center = anchor ? (anchor.top + anchor.height / 2) * height : note.top * height;
    const top = Math.max(0, Math.min(center - pinSize / 2, height - pinSize));
    const left = anchor ? nearestPinLeft(anchor.left * width, top, width, ink) : width + 2;
    const overlap = groups.find(g => Math.abs(g.left - left) < pinSize && Math.abs(g.top - top) < pinSize);
    if (overlap) overlap.items.push(note);
    else groups.push({ left, top, items: [note] });
  }
  return <><div className="note-passage-layer" aria-hidden="true">
    {passages.flatMap(({note, strokes}) => strokes.map((r,i) => <span key={note.id + ':' + i} className={note.kind==='formula-area'?'note-passage formula-area':'note-passage'}
      style={{left: r.left * 100 + '%', top: r.top * 100 + '%', width: r.width * 100 + '%', height: r.height * 100 + '%'}} />))}
  </div>{groups.map(group => <button type="button" className="note-pin" key={group.items[0].id}
    style={{ top: group.top, left: group.left }} title={group.items[0].text.slice(0, 60)}
    aria-label={'打开笔记：' + (group.items[0].excerpt || '框选公式').slice(0, 50)}
    onClick={() => onOpen(group.items)}>
    <NotebookPen size={15} strokeWidth={2} />{group.items.length > 1 && <small>{group.items.length}</small>}
  </button>)}</>;
}

export function NoteDialog({ savedIds, items, onCommit, onClose }: {
  savedIds: string[]; items: ReadingNote[]; onCommit: (note: ReadingNote, remove: boolean) => Promise<void>; onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState(items[0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const initial = items.find(item => item.id === draft.id)!;
  const dirty = draft.text !== initial.text || draft.font !== initial.font || draft.size !== initial.size;
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  async function commit(remove: boolean) {
    if (busy) return;
    setBusy(true);
    try { await onCommit(draft, remove); onClose(); }
    catch { setError('未能写入本机存储，请重试。'); setBusy(false); }
  }
  return <dialog ref={ref} aria-label="选段笔记" className="reading-note-dialog"
    onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
    <header><strong>选段笔记</strong><span>第 {draft.page} 页</span>
      <button type="button" className="btn-icon-xs ml-auto" aria-label="取消编辑" disabled={busy} onClick={onClose}><X size={16}/></button>
    </header>
    {items.length > 1 && <label>此处笔记 <select value={draft.id} disabled={busy || dirty}
      onChange={e => setDraft(items.find(item => item.id === e.target.value)!)}>{items.map((item,i) =>
      <option key={item.id} value={item.id}>{i+1}. {item.text.slice(0,30)}</option>)}</select></label>}
    <blockquote>{draft.excerpt || '框选公式'}</blockquote>
    <div className="note-format">
      <label>字体 <select aria-label="笔记字体" value={draft.font} onChange={e => setDraft({...draft, font:e.target.value as ReadingNote['font']})}>
        {Object.entries(noteFonts).map(([key,font]) => <option key={key} value={key}>{font.name}</option>)}
      </select></label>
      <label>字号 <select aria-label="笔记字号" value={draft.size} onChange={e => setDraft({...draft, size:Number(e.target.value)})}>
        {[12,14,16,18,20,24,28,32].map(size => <option key={size} value={size}>{size} px</option>)}
      </select></label>
    </div>
    <textarea autoFocus aria-label="笔记内容" placeholder="写下你的笔记…" value={draft.text}
      style={{fontFamily:noteFonts[draft.font].family,fontSize:draft.size}} onChange={e => setDraft({...draft,text:e.target.value})}/>
    {error && <p role="alert">{error}</p>}
    <footer>{savedIds.includes(draft.id) && <button type="button" className="text-danger" disabled={busy} onClick={() => void commit(true)}>删除笔记</button>}
      <button type="button" className="btn-secondary ml-auto" disabled={busy} onClick={onClose}>{dirty ? '取消修改' : '收起'}</button>
      <button type="button" className="btn-primary" disabled={busy || (!draft.text.trim() && draft.kind !== 'formula-area')} onClick={() => void commit(false)}>保存笔记</button>
    </footer>
  </dialog>;
}
