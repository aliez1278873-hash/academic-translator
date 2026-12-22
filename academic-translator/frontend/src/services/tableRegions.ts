import type { Box } from './pageLayout';

interface TextLine extends Box { base: number; size: number; raw: string }

const title = /^table\s+(?:\d+(?:\.\d+)*|[IVX]+)\s*(?:[.:]|$)/i;
const figure = /^fig(?:ure)?\.?\s+(?:\d+(?:\.\d+)*|[IVX]+)\s*[.:]/i;

/** Supplement text alignment with a ruled table's physical footprint.
 * A single PDF line can span multiple columns, including in the header.
 * Use a shared baseline within the rails, not the cell's left edge. */
export function ruledTableCells<T extends TextLine>(lines: T[], paths: Box[], width: number, em: number) {
  const cells = new Set<T>();
  const tolerance = em * .2;
  const rails = paths.filter(p => p.h <= 1.4 && p.w >= width * .15).sort((a, b) => a.y - b.y);
  const dividers = paths.filter(p => p.w <= 1.4 && p.h >= em * .5);
  const titles = lines.filter(l => title.test(l.raw));

  // Group by both endpoints. Collapse double rules, retaining the first
  // stroke. Partial-width lines inside a merged row need not match.
  const groups: Box[][] = [];
  for (const rail of rails) {
    const group = groups.find(([first]) => Math.abs(first.x - rail.x) <= tolerance &&
      Math.abs(first.x + first.w - rail.x - rail.w) <= tolerance);
    if (!group) groups.push([rail]);
    else if (rail.y - group.at(-1)!.y > em * .35) group.push(rail);
  }

  for (const group of groups) {
    if (group.length < 3) continue;
    const { x, w } = group[0];
    const inside = lines.filter(l => l.x >= x - tolerance && l.x + l.w <= x + w + tolerance)
      .sort((a, b) => a.base - b.base);
    const vertical = dividers.filter(p => p.x > x + tolerance && p.x < x + w - tolerance);
    let first = 0;
    let members: T[] = [];
    function finish(last: number) {
      if (last - first < 2) return;
      const top = group[first].y, bottom = group[last].y;
      // Interior vertical rules may be split into one path per row. Look
      // for a divider continuing through a horizontal rule on both sides.
      const grid = group.slice(first + 1, last).some(({ y }) => {
        const above = vertical.filter(p => p.y < y - tolerance && p.y + p.h >= y - tolerance);
        return vertical.some(p => p.y <= y + tolerance && p.y + p.h > y + tolerance &&
          above.some(a => Math.abs(a.x - p.x) <= tolerance));
      });
      const caption = titles.some(l => l.x < x + w && l.x + l.w > x &&
        ((l.base < top && top - l.base < l.size * 8) ||
         (l.base > bottom && l.base - bottom < l.size * 3)));
      // Without a grid, require corroboration from both a caption and
      // multiple split rows. Parallel rules around prose are insufficient.
      let splitRows = 0, lastRow = -Infinity;
      for (let i = 1; i < members.length; i++) {
        const a = members[i - 1], b = members[i];
        if (b.base - a.base <= tolerance && b.base - lastRow > tolerance &&
            (a.x + a.w < b.x || b.x + b.w < a.x)) {
          splitRows++;
          lastRow = b.base;
        }
      }
      if ((grid && splitRows >= 1) || (caption && splitRows >= 2)) {
        for (const l of members) cells.add(l);
      }
    }
    // An unrelated rule elsewhere in the same column must not extend the
    // table across a caption or a wide gap above/below the data.
    for (let i = 1; i < group.length; i++) {
      const top = group[i - 1].y, bottom = group[i].y;
      const band = inside.filter(l => l.base > top && l.base < bottom);
      // A footer rule can share the table's width. A flush-left paragraph
      // without any column dividers is not another row of that grid.
      const prose = band.some(l => l.x <= x + tolerance && l.w > w * .7 &&
        l.raw.split(/\s+/).length >= 4 && /\p{L}[.!?]$/u.test(l.raw)) &&
        !vertical.some(p => p.y < bottom - tolerance && p.y + p.h > top + tolerance);
      if (!band.length || band[0].base - top > em * 2.5 || bottom - band.at(-1)!.base > em * 2.5 ||
          prose || band.some(l => title.test(l.raw) || figure.test(l.raw))) {
        finish(i - 1);
        first = i;
        members = [];
      } else {
        members.push(...band);
      }
    }
    finish(group.length - 1);
  }
  return cells;
}
