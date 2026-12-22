/**
 * PDF 文本选择监听。
 *
 * 设计要点（对应需求「不要因为鼠标轻微拖动就直接调用 API」）：
 * - 同时监听 `mouseup` 与 `selectionchange`，但**只更新选区**，绝不自动发请求；
 * - 中文与短选区同样支持阅读标记；翻译按钮单独判断何时可用。
 *
 * 上下文来自页面文本层：当前页 + 相邻页，按字符数截断。
 */

import { useCallback, useEffect, useRef } from 'react';
import type { PDFDocumentProxy } from 'pdfjs-dist';

import { useAppStore } from '../stores/useAppStore';
import type { TextSelection } from '../types';
import {
  cleanSelectionText,
  findJoinedSpellings,
  computeSelectionAnchor,
  findPageElement,
  findTextLayerContainer,
  locateAcrossPages,
} from '../services/pdfTextService';
import { makeDocKey } from '../services/historyService';
import { capturePassage } from '../services/readingMarks';

interface UsePdfSelectionOptions {
  /** 阅读器容器（监听范围）。 */
  containerRef: React.RefObject<HTMLDivElement | null>;
  doc: PDFDocumentProxy | null;
  /** 单侧上下文最大字符数。 */
  contextChars: number;
  /**
   * 容器是否已挂载到 DOM。
   * 容器在「文档加载后」才被渲染出来，因此必须把它纳入依赖，
   * 否则 effect 会在容器为 null 时提前返回且不再重跑，监听器永远挂不上。
   */
  containerReady?: boolean;
}

/** 页面文本缓存：页码 -> 文本层拼接结果。 */
type PageTextCache = Map<number, string>;

/** 读取页面文本（带缓存）。pdf.js 的 text item 已按词切分，用空格拼接最接近阅读顺序。 */
async function getPageText(
  doc: PDFDocumentProxy,
  pageNumber: number,
  cache: PageTextCache,
): Promise<string> {
  const cached = cache.get(pageNumber);
  if (cached !== undefined) return cached;

  try {
    const page = await doc.getPage(pageNumber);
    const content = await page.getTextContent();
    const text = content.items
      .map((item) => ('str' in item ? item.str : ''))
      .filter((value) => value.length > 0)
      .join(' ');
    cache.set(pageNumber, text);
    return text;
  } catch {
    cache.set(pageNumber, '');
    return '';
  }
}

export function usePdfSelection({
  containerRef,
  doc,
  contextChars,
  containerReady = true,
}: UsePdfSelectionOptions): void {
  const setSelection = useAppStore((state) => state.setSelection);
  const dismissSelection = useAppStore((state) => state.dismissSelection);

  const pageTextCache = useRef<PageTextCache>(new Map());
  const lastMousePos = useRef<{ x: number; y: number }>({ x: 0, y: 0 });
  const requestSeq = useRef(0);

  // 换文档时清空缓存
  useEffect(() => {
    pageTextCache.current = new Map();
  }, [doc]);

  /**
   * 从当前浏览器 Selection 构造选区对象。
   */
  const buildSelection = useCallback(
    async (): Promise<TextSelection | null> => {
      const container = containerRef.current;
      if (!container || !doc) return null;

      const selection = window.getSelection();
      if (!selection || selection.isCollapsed || selection.rangeCount === 0) return null;

      const range = selection.getRangeAt(0).cloneRange();
      const textLayer = findTextLayerContainer(range);
      if (!textLayer || !container.contains(textLayer) || !container.contains(range.endContainer)) return null;
      const endElement=range.endContainer.nodeType===Node.ELEMENT_NODE
        ? range.endContainer as Element : range.endContainer.parentElement;
      if (endElement?.closest('.translation-slot')) return null;

      const rawText = selection.toString();
      if (!rawText.trim()) return null;

      const pageElement = findPageElement(textLayer);
      const pageNumber = Number(pageElement?.dataset.pageNumber ?? 1) || 1;

      const { pdfInfo, pdfDoc } = useAppStore.getState();
      if (!pdfInfo || doc !== pdfDoc) return null;
      const { regions: markRegions, selectionKey } = capturePassage(range, container);

      // 异步取上下文。用序号防止过期结果覆盖新选区。
      const seq = (requestSeq.current += 1);
      const pagesToLoad = [pageNumber - 1, pageNumber, pageNumber + 1].filter(
        (value) => value >= 1 && value <= doc.numPages,
      );
      const readPage = (value: number) => getPageText(doc, value, pageTextCache.current);
      const joined = await findJoinedSpellings(rawText, pageNumber, doc.numPages, readPage,
        () => seq === requestSeq.current);
      if (seq !== requestSeq.current) return null;
      const text = cleanSelectionText(rawText, joined);
      if (!text) return null;
      const loaded = contextChars > 0 ? await Promise.all(
        pagesToLoad.map(async (value) => ({
          pageNumber: value,
          text: await readPage(value),
        })),
      ) : [];

      if (seq !== requestSeq.current) return null;
      // 选区在等待期间可能已经变化
      const currentSelection = window.getSelection();
      if (!currentSelection || currentSelection.isCollapsed || currentSelection.rangeCount === 0) return null;
      const current = currentSelection.getRangeAt(0);
      if (current.compareBoundaryPoints(Range.START_TO_START, range) !== 0 ||
          current.compareBoundaryPoints(Range.END_TO_END, range) !== 0) return null;

      const located = locateAcrossPages(loaded, text, contextChars);

      return {
        text,
        rawText,
        markRegions,
        selectionKey,
        documentId: pdfInfo.documentId,
        docName: pdfInfo.name,
        docKey: makeDocKey(pdfInfo.name, pdfInfo.size),
        contextBefore: located.contextBefore,
        contextAfter: located.contextAfter,
        pageNumber,
        anchor: computeSelectionAnchor(range, lastMousePos.current),
      };
    },
    [containerRef, contextChars, doc],
  );

  useEffect(() => {
    const container = containerRef.current;
    if (!container || !doc) return;

    let timer = 0;
    const onMouseDown = (event: PointerEvent) => {
      requestSeq.current++;
      window.clearTimeout(timer);
      dismissSelection();
      lastMousePos.current = { x: event.clientX, y: event.clientY };
    };

    const onMouseUp = () => {
      // 稍等一拍，确保 Selection 已经更新
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        void buildSelection().then((result) => {
          if (result) setSelection(result);
        });
      }, 0);
    };

    const onSelectionChange = () => {
      const selection = window.getSelection();
      if (!selection || selection.isCollapsed) {
        // 选区被清空时收起翻译按钮
        dismissSelection();
      }
    };

    const onKeyUp = (event: KeyboardEvent) => {
      if (event.key === 'Shift' || (event.shiftKey && event.key.startsWith('Arrow'))) onMouseUp();
    };
    container.addEventListener('pointerdown', onMouseDown);
    container.addEventListener('pointerup', onMouseUp);
    document.addEventListener('keyup', onKeyUp);
    document.addEventListener('selectionchange', onSelectionChange);

    return () => {
      window.clearTimeout(timer);
      requestSeq.current++;
      container.removeEventListener('pointerdown', onMouseDown);
      container.removeEventListener('pointerup', onMouseUp);
      document.removeEventListener('keyup', onKeyUp);
      document.removeEventListener('selectionchange', onSelectionChange);
    };
  }, [buildSelection, containerReady, containerRef, dismissSelection, doc, setSelection]);

}
