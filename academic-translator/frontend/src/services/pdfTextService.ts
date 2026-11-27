/**
 * 选区文本与上下文的提取。
 *
 * 这是「PDF 阅读 → 文本选择 → 翻译」链路里最容易出错的一环，因此单独成模块，
 * 并且所有核心逻辑都写成**纯函数**（输入 DOM/字符串，输出字符串），便于单元测试。
 *
 * 关键设计：不使用 `Selection.toString()` 作为唯一来源，而是优先从文本层 DOM
 * 的 `textDivs` 顺序拼接结果中定位选段 —— 这样能拿到可靠的上下文，
 * 并且在双栏 PDF 中保持正确的阅读顺序。
 */

/** 从文本层 DOM 提取纯文本（按 span 顺序拼接，不加分隔符）。 */
export function extractTextFromLayer(container: HTMLElement | null): string {
  if (!container) return '';
  const spans = container.querySelectorAll<HTMLElement>('.textLayer span');
  if (spans.length === 0) return container.textContent ?? '';
  let out = '';
  spans.forEach((span) => {
    out += span.textContent ?? '';
    // 文本层中的换行 span 会带 br，用换行表示
    if (span.querySelector('br')) out += '\n';
  });
  return out;
}

// ASCII line-final hyphens can be either punctuation or discretionary word breaks.
// Only discard a printed hyphen when the PDF supplies an unbroken spelling.
const hardLineBreak = /([A-Za-z]+)-[^\S\r\n]*\r?\n[^\S\r\n]*(?=([A-Za-z]+))/g;

export async function findJoinedSpellings(raw: string, pageNumber: number, pageCount: number,
  readPage: (page: number) => Promise<string>, isCurrent: () => boolean): Promise<Set<string>> {
  const candidates = new Map<string, string>();
  for (const [, left, right] of raw.toLowerCase().matchAll(hardLineBreak)) {
    candidates.set(left + '-' + right, left + right);
  }
  const joined = new Set<string>();
  // Search nearest pages first; bound first-use work on very large documents.
  let checked = 0;
  for (let distance = 0; candidates.size && checked < Math.min(pageCount, 32); distance++) {
    const pages = distance ? [pageNumber - distance, pageNumber + distance] : [pageNumber];
    for (const page of pages) {
      if (page < 1 || page > pageCount || checked >= 32) continue;
      if (!isCurrent()) return joined;
      const words = new Set((await readPage(page)).toLowerCase().match(/[a-z]+(?:-[a-z]+)*/g));
      checked++;
      for (const [hyphenated, whole] of candidates) {
        if (words.has(hyphenated)) candidates.delete(hyphenated);
        else if (words.has(whole)) {
          joined.add(hyphenated);
          candidates.delete(hyphenated);
        }
      }
      if (!candidates.size) break;
    }
  }
  return joined;
}

export function cleanSelectionText(raw: string, joined?: ReadonlySet<string>): string {
  if (!raw) return '';
  let text = raw.replace(/\r\n?/g, '\n');
  // U+00AD is explicitly discretionary; U+2011 is explicitly non-breaking.
  text = text.replace(/\u00ad(?:[ \t]*\n[ \t]*)?/g, '')
    .replace(/([\u2010\u2011])[ \t]*\n[ \t]*(?=[A-Za-z])/g, '$1')
    .replace(hardLineBreak, (_, left: string, right: string) =>
      joined?.has((left + '-' + right).toLowerCase()) ? left : left + '-');
  // 中文断行
  text = text.replace(/([\u4e00-\u9fff])\s*\n\s*([\u4e00-\u9fff])/g, '$1$2');
  // 段落边界保留
  const PARA = '\u0000P\u0000';
  text = text.replace(/\n[ \t]*\n/g, PARA);
  text = text.replace(/[ \t]*\n[ \t]*/g, ' ');
  text = text.split(PARA).join('\n\n');
  text = text.replace(/[ \t]{2,}/g, ' ');
  text = text.replace(/\n{3,}/g, '\n\n');
  // 清理数学符号周围的异常空格
  text = text.replace(/\s+([,.;:!?)\]])/g, '$1');
  text = text.replace(/([([{])\s+/g, '$1');
  return text.trim();
}

/** 归一化用于「定位选段」的比对：去掉所有空白。 */
function stripSpaces(text: string): string {
  return text.replace(/\s+/g, '');
}

export interface LocatedContext {
  contextBefore: string;
  contextAfter: string;
  /** 是否成功在页面文本中定位到选段。 */
  matched: boolean;
}

/**
 * 在页面文本中定位选段，返回其前后上下文。
 *
 * 算法：
 * 1. 把页面文本与选段都去掉空白，做一次「宽松匹配」找到选段的位置；
 * 2. 用匹配到的比例映射回原文索引，从而兼顾空白差异；
 * 3. 按字符数上限截断上下文（只取靠近选段的部分）。
 *
 * 宽松匹配的必要性：PDF 文本层中一个词可能被拆成多个 span，取到的选段
 * 与页面文本在空白上经常不一致。
 */
export function locateSelectionContext(
  pageText: string,
  selectionText: string,
  limit: number,
): LocatedContext {
  const empty: LocatedContext = { contextBefore: '', contextAfter: '', matched: false };
  if (!pageText || !selectionText || limit <= 0) return empty;

  const compactPage = stripSpaces(pageText);
  const compactSel = stripSpaces(selectionText);
  if (!compactSel) return empty;

  // 页面文本 -> 压缩文本 的索引映射
  const indexMap: number[] = [];
  for (let i = 0; i < pageText.length; i += 1) {
    if (!/\s/.test(pageText[i])) indexMap.push(i);
  }

  let compactIndex = compactPage.indexOf(compactSel);

  // 选段可能跨页或跨栏被 OCR/文本层切碎，退化为「取前缀」匹配
  let usedLength = compactSel.length;
  if (compactIndex === -1 && compactSel.length > 24) {
    const probe = compactSel.slice(0, Math.min(64, Math.floor(compactSel.length / 2)));
    compactIndex = compactPage.indexOf(probe);
    usedLength = probe.length;
  }
  if (compactIndex === -1) return empty;

  const startRaw = indexMap[compactIndex] ?? 0;
  // indexMap 存的是「字符索引」，而压缩串长度是「字符个数」，
  // 因此比较用的尾部下标需要 -1 才能落到最后一个字符上。
  const lastCompactIndex = Math.min(compactIndex + usedLength, indexMap.length) - 1;
  const endRaw = (indexMap[lastCompactIndex] ?? pageText.length - 1) + 1;

  const before = pageText.slice(Math.max(0, startRaw - limit), startRaw);
  const after = pageText.slice(endRaw, endRaw + limit);

  return {
    contextBefore: cleanSelectionText(before),
    contextAfter: cleanSelectionText(after),
    matched: true,
  };
}

/**
 * 在多个页面的文本中定位选段（用于选段跨页的情况）。
 *
 * @param pages 形如 [{ pageNumber, text }]，按页码升序。
 */
export function locateAcrossPages(
  pages: Array<{ pageNumber: number; text: string }>,
  selectionText: string,
  limit: number,
): { pageNumber: number } & LocatedContext {
  for (const page of pages) {
    const located = locateSelectionContext(page.text, selectionText, limit);
    if (located.matched) {
      return { pageNumber: page.pageNumber, ...located };
    }
  }
  // 完全定位不到：退化为整页前后文
  const first = pages[0];
  if (first) {
    return {
      pageNumber: first.pageNumber,
      contextBefore: cleanSelectionText(first.text.slice(-limit)),
      contextAfter: '',
      matched: false,
    };
  }
  return { pageNumber: 1, contextBefore: '', contextAfter: '', matched: false };
}

/**
 * 从 Range 计算用于浮窗定位的锚点矩形。
 *
 * 选择**首行**的位置而不是整个选区：短选段定位更准，长选段也不会把浮窗
 * 推到很远处。若拿不到矩形则回退到鼠标位置。
 */
export function computeSelectionAnchor(
  range: Range | null,
  fallback: { x: number; y: number },
): { top: number; bottom: number; left: number; right: number; width: number; height: number } {
  if (range) {
    const rects = Array.from(range.getClientRects()).filter(
      (rect) => rect.width > 0 && rect.height > 0,
    );
    if (rects.length > 0) {
      const first = rects[0];
      const last = rects[rects.length - 1];
      return {
        top: first.top,
        bottom: last.bottom,
        left: first.left,
        right: first.right,
        width: last.right - first.left,
        height: last.bottom - first.top,
      };
    }
    const rect = range.getBoundingClientRect();
    if (rect.width > 0 || rect.height > 0) {
      return {
        top: rect.top,
        bottom: rect.bottom,
        left: rect.left,
        right: rect.right,
        width: rect.width,
        height: rect.height,
      };
    }
  }
  return {
    top: fallback.y,
    bottom: fallback.y,
    left: fallback.x,
    right: fallback.x,
    width: 0,
    height: 0,
  };
}

/** 判断选区是否落在给定的文本层容器内。 */
export function selectionInside(container: HTMLElement | null, range: Range | null): boolean {
  if (!container || !range) return false;
  const node = range.commonAncestorContainer;
  const element = node.nodeType === Node.ELEMENT_NODE ? (node as Element) : node.parentElement;
  return element ? container.contains(element) : false;
}

/** 从选区第一个文本节点出发，找到它所属的文本层容器。 */
export function findTextLayerContainer(range: Range | null): HTMLElement | null {
  if (!range) return null;
  const node = range.startContainer;
  const element = node.nodeType === Node.ELEMENT_NODE ? (node as Element) : node.parentElement;
  return (element?.closest('.textLayer') as HTMLElement | null) ?? null;
}

/** 从文本层容器反查所属页码容器（.pdf-page[data-page-number]）。 */
export function findPageElement(element: HTMLElement | null): HTMLElement | null {
  return (element?.closest('[data-page-number]') as HTMLElement | null) ?? null;
}
