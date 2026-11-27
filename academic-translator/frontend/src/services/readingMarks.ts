import { createStore, get, update } from 'idb-keyval';
import type { MarkRegion } from '../types';
import { createId } from '../utils';

export interface ReadingMark {
  id: string;
  selectionKey?: string;
  color: string;
  excerpt: string;
  regions: MarkRegion[];
}

// A separate database lets users remove a recent PDF without losing its annotations.
const store = createStore('academic-reader-annotations', 'marks');

export async function readMarks(documentId: string): Promise<ReadingMark[]> {
  return (await get<ReadingMark[]>(documentId, store)) ?? [];
}

export function addMark(documentId: string, color: string, excerpt: string, regions: MarkRegion[], selectionKey?: string) {
  const mark: ReadingMark = { id: createId('mark'), color, excerpt, regions, selectionKey };
  return update<ReadingMark[]>(documentId, (marks = []) => [...marks, mark], store);
}

export function removeMark(documentId: string, id: string) {
  return update<ReadingMark[]>(documentId, (marks = []) => marks.filter(mark => mark.id !== id), store);
}

/** PDF text runs may have no selectable glyph for the word space between them.
 * Reconstruct a stroke per run of adjacent fragments in the same visual line. */
export function joinLineFragments(regions: MarkRegion[], pageAspect: number): MarkRegion[] {
  const strokes: MarkRegion[] = [];
  for (const rect of regions) {
    const last = strokes.at(-1);
    if (last && pageAspect > 0) {
      const lineHeight = Math.min(last.height, rect.height);
      const centerDistance = Math.abs(last.top + last.height / 2 - rect.top - rect.height / 2);
      const right = Math.max(last.left + last.width, rect.left + rect.width);
      const bottom = Math.max(last.top + last.height, rect.top + rect.height);
      const gap = Math.max(last.left - rect.left - rect.width, rect.left - last.left - last.width);
      if (centerDistance <= lineHeight * .32 && gap * pageAspect <= lineHeight * .85) {
        last.left = Math.min(last.left, rect.left);
        last.top = Math.min(last.top, rect.top);
        last.width = right - last.left;
        last.height = bottom - last.top;
        continue;
      }
    }
    strokes.push({ ...rect });
  }
  return strokes;
}

/** Use only text-node fragments. Range.getClientRects on a whole page also includes
 * its text-layer wrapper, canvas and page number, producing page-sized highlights. */
export function captureMarkRegions(range: Range, container: HTMLElement): MarkRegion[] {
  return capturePassage(range, container).regions;
}

export function capturePassage(range: Range, container: HTMLElement) {
  const regions: MarkRegion[] = [];
  let first = '';
  let last = '';
  for (const layer of container.querySelectorAll<HTMLElement>('.textLayer')) {
    if (!range.intersectsNode(layer)) continue;
    const page = layer.closest<HTMLElement>('[data-page-number]');
    if (!page) continue;
    const bounds = page.getBoundingClientRect();
    if (!bounds.width || !bounds.height) continue;
    const pageNumber = Number(page.dataset.pageNumber);
    const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
    const fragment = document.createRange();
    let offset = 0;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const start = offset;
      offset += (node as Text).length;
      if (!range.intersectsNode(node)) continue;
      fragment.selectNodeContents(node);
      if (node === range.startContainer) fragment.setStart(node, range.startOffset);
      if (node === range.endContainer) fragment.setEnd(node, range.endOffset);
      if (fragment.collapsed || !fragment.toString().trim()) continue;
      if (!first) first = pageNumber + ':' + (start + fragment.startOffset);
      last = pageNumber + ':' + (start + fragment.endOffset);
      for (const rect of fragment.getClientRects()) {
        const x1 = Math.max(bounds.left, rect.left);
        const y1 = Math.max(bounds.top, rect.top);
        const x2 = Math.min(bounds.right, rect.right);
        const y2 = Math.min(bounds.bottom, rect.bottom);
        if (x2 > x1 && y2 > y1) {
          regions.push({ pageNumber, left: (x1 - bounds.left) / bounds.width,
            top: (y1 - bounds.top) / bounds.height, width: (x2 - x1) / bounds.width,
            height: (y2 - y1) / bounds.height });
        }
      }
    }
  }
  return { regions, selectionKey: first ? first + '-' + last : undefined };
}
