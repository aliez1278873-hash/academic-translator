import { createStore, get, update } from 'idb-keyval';
import type { MarkRegion, TextSelection } from '../types';
import { createId } from '../utils';

export const noteFonts = {
  sans: { name: '无衬线', family: '"Segoe UI", "Microsoft YaHei", sans-serif' },
  serif: { name: '衬线', family: 'Georgia, "SimSun", serif' },
  kai: { name: '楷体', family: 'KaiTi, STKaiti, cursive' },
  mono: { name: '等宽', family: 'Consolas, "Microsoft YaHei", monospace' },
};
export interface ReadingNote {
  kind?: 'formula-area';
  id: string;
  page: number;
  top: number;
  regions?: MarkRegion[];
  selectionKey?: string;
  excerpt: string;
  text: string;
  font: keyof typeof noteFonts;
  size: number;
}
const store = createStore('academic-reader-notes', 'notes');
export function createNote(selection: TextSelection): ReadingNote {
  const anchor = selection.markRegions![0];
  return { id: createId('note'), page: anchor.pageNumber, top: anchor.top, regions: selection.markRegions,
    selectionKey: selection.selectionKey, excerpt: selection.text, text: '', font: 'sans', size: 16 };
}
export function createAreaNote(region: MarkRegion): ReadingNote {
  return { id: createId('note'), kind: 'formula-area', page: region.pageNumber, top: region.top,
    regions: [region], excerpt: '', text: '', font: 'sans', size: 16 };
}
export async function readNotes(doc: string): Promise<ReadingNote[]> {
  return (await get<ReadingNote[]>(doc, store)) ?? [];
}
export function writeNote(doc: string, note: ReadingNote, remove: boolean) {
  return update<ReadingNote[]>(doc, (existing = []) => {
    const others = existing.filter(item => item.id !== note.id);
    return remove ? others : [...others, note];
  }, store);
}
