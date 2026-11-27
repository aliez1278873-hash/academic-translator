import { captureMarkRegions } from '../../services/readingMarks';
import type { ReadingNote } from '../../services/readingNotes';

/** Version 1.3.0 kept the excerpt and its starting height. Only restore an
 * exact match on that line when it identifies a single passage. */
export function recoverNoteRegions(note: ReadingNote, layer: HTMLElement) {
  const page = layer.parentElement;
  if (!page) return [];
  const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
  let text = '';
  const offsets: { node: Node; offset: number }[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const value = node.nodeValue ?? '';
    for (let offset = 0; offset < value.length; offset++) {
      if (/\s/.test(value[offset])) continue;
      text += value[offset];
      offsets.push({ node, offset });
    }
  }
  const needle = note.excerpt.replace(/\s/g, '');
  if (!needle) return [];
  const matches = [];
  for (let start = text.indexOf(needle); start >= 0; start = text.indexOf(needle, start + 1)) {
    const first = offsets[start], last = offsets[start + needle.length - 1];
    const range = document.createRange();
    range.setStart(first.node, first.offset);
    range.setEnd(last.node, last.offset + 1);
    const regions = captureMarkRegions(range, page);
    if (regions.length && Math.abs(regions[0].top - note.top) <= regions[0].height * .55) matches.push(regions);
  }
  return matches.length === 1 ? matches[0] : [];
}

export const pinSize = 22;
type Box = { left: number; right: number; top: number; bottom: number };

/** Pick the closest space on the same line that fits the whole button. Include
 * both page gutters so even a densely set line keeps all its words readable. */
export function nearestPinLeft(anchor: number, top: number, width: number, ink: Box[]) {
  const row = ink.filter(r => r.top < top + pinSize && r.bottom > top)
    .sort((a,b) => a.left - b.left);
  let best = -pinSize - 2;
  let edge = best;
  const consider = (end: number) => {
    if (end - edge < pinSize) return;
    const left = Math.max(edge, Math.min(anchor - pinSize - 3, end - pinSize));
    if (Math.abs(left + pinSize / 2 - anchor) < Math.abs(best + pinSize / 2 - anchor)) best = left;
  };
  for (const rect of row) {
    consider(rect.left - 2);
    edge = Math.max(edge, rect.right + 2);
  }
  consider(width + pinSize + 2);
  return best;
}
