import type { HistoryEntry, MarkRegion } from '../types';
import type { ReadingMark } from './readingMarks';
import type { ReadingNote } from './readingNotes';
import { TARGET_LANGUAGE } from '../types';
import { markdownField } from './historyService';

interface Passage {
  area?: boolean;
  id: string;
  page: number;
  text: string;
  selectionKey?: string;
  regions?: MarkRegion[];
  top?: number;
  history?: HistoryEntry;
  note?: string;
}

export interface ExcerptTranslation {
  text: string;
  localFallback?: boolean;
  parts?: ReadingExcerpt["parts"];
}

export interface ReadingExcerpt {
  area?: boolean;
  key: string;
  page: number;
  top: number;
  left: number;
  text: string;
  notes: string[];
  history: HistoryEntry[];
  selectionKey?: string;
  regions?: MarkRegion[];
  parts?: { text: string; translate: boolean; formula?: boolean; raw?: string; image?: string; width?: number }[];
  translation?: ExcerptTranslation;
}

export function collectReadingExcerpts(documentId: string, history: HistoryEntry[],
  marks: ReadingMark[], notes: ReadingNote[]) {
  const passages: Passage[] = [];
  for (const mark of marks) {
    const first = mark.regions[0];
    if (first) passages.push({ id: mark.id, page: first.pageNumber, text: mark.excerpt, selectionKey: mark.selectionKey, regions: mark.regions });
  }
  for (const note of notes) {
    passages.push({ id: note.id, area: note.kind==='formula-area', page: note.page, text: note.excerpt, note: note.text, top: note.top,
      selectionKey: note.selectionKey, regions: note.regions });
  }

  for (const item of history) {
    if (item.documentId !== documentId || item.source !== 'pdf' || !item.pageNumber || !item.translation) continue;
    if ((item.targetLanguage ?? TARGET_LANGUAGE) !== TARGET_LANGUAGE) continue;
    passages.push({ id: item.id, page: item.pageNumber, text: item.sourceText, history: item,
      selectionKey: item.selectionKey, regions: item.markRegions });
  }

  // Older annotations contain page-relative rectangles but no text offsets.
  // Only link them to a modern range when their full geometry maps unambiguously.
  const geometry = passages.map(p => p.regions?.length ? JSON.stringify(p.regions.map(r =>
    [r.pageNumber, r.left, r.top, r.width, r.height])) : undefined);
  const matchingRanges = new Map<string, Set<string>>();
  passages.forEach((p, i) => {
    const rects = geometry[i];
    if (!p.selectionKey || !rects) return;
    const matches = matchingRanges.get(rects) ?? new Set<string>();
    matches.add(p.selectionKey);
    matchingRanges.set(rects, matches);
  });

  const groups = new Map<string, ReadingExcerpt>();
  passages.forEach((p, i) => {
    const rects = geometry[i];
    const matches = rects ? matchingRanges.get(rects) : undefined;
    const range = p.selectionKey ?? (matches?.size === 1 ? [...matches][0] : undefined);
    const key = p.page + '/' + (p.area ? 'area-'+p.id : range ?? rects ?? 'unlocated-' + p.id);
    // History may enrich an intentional annotation, but never creates an excerpt or supplies its quote.
    if (p.history) {
      const group = groups.get(key);
      if (group && group.text === p.text && (range || (rects && !matches?.size))) group.history.push(p.history);
      return;
    }
    const first = p.regions?.[0];
    const group: ReadingExcerpt = groups.get(key) ?? { key, area:p.area, selectionKey: range, regions: p.regions, page: p.page, top: first?.top ?? p.top ?? 1,
      left: first?.left ?? 0, text: p.text, history: [], notes: [] };
    // Earlier marks stored only the first 100 characters.
    if (p.text.length > group.text.length) group.text = p.text;
    if (p.note) group.notes.push(p.note);
    groups.set(key, group);
  });

  return [...groups.values()].sort((a, b) => a.page - b.page || a.top - b.top || a.left - b.left);
}

export function excerptsToMarkdown(title: string, entries: ReadingExcerpt[]) {
  const lines = ['# ' + title.replace(/\s+/g, ' ').trim(), ''];
  let page = 0;
  for (const entry of entries) {
    if (entry.page !== page) {
      page = entry.page;
      lines.push(`## 第 ${page} 页`, '');
    } else {
      lines.push('---', '');
    }
    lines.push(...markdownField('原文', entry.parts?.map(part => part.text).join('') ?? entry.text));
    if (entry.translation) {
      const label = entry.translation.localFallback ? '译文（本地模型翻译）' : '译文';
      lines.push(...markdownField(label, entry.translation.text));
    }
    for (const note of entry.notes) lines.push(...markdownField('笔记', note));
  }
  return lines.join('\n');
}

const escapeHtml = (text: string) => text.replace(/&/g,'&amp;').replace(/</g,'&lt;')
  .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
export function excerptsToHtml(title: string, entries: ReadingExcerpt[]) {
  const rich = (text: string, parts?: ReadingExcerpt['parts']) => parts
    ? parts.map(p=>p.image ? `<img src="${p.image}" width="${p.width}" alt="${escapeHtml(p.text)}" style="display:inline-block;max-width:100%;vertical-align:middle">` : escapeHtml(p.text)).join('')
    : escapeHtml(text);
  const blocks=['<h1>'+escapeHtml(title)+'</h1>'];
  let page=0;
  for (const e of entries) {
    if (e.page!==page) {page=e.page; blocks.push(`<h2>第 ${page} 页</h2>`);}
    blocks.push('<p><strong>原文</strong></p><p>'+rich(e.text,e.parts)+'</p>');
    if(e.translation) blocks.push('<p><strong>'+ (e.translation.localFallback?'译文（本地模型翻译）':'译文')+
      '</strong></p><p>'+rich(e.translation.text,e.translation.parts)+'</p>');
    for(const n of e.notes) blocks.push('<p><strong>笔记</strong></p><p>'+escapeHtml(n).replace(/\n/g,'<br>')+'</p>');
  }
  return blocks.join('');
}
