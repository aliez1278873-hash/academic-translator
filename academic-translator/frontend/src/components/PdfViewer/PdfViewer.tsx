import { PageReading } from './PageReading';
/**
 * PDF 阅读器主组件。
 *
 * 功能：连续滚动多页、页码同步、缩放/自适应宽度、全屏、拖拽导入、文本选择。
 *
 * 性能策略（对应需求「避免明显布局跳动」「加载 Loading 状态」）：
 * - 先取回所有页面的基准尺寸，为**未渲染的页面预留精确高度**，因此滚动条不会跳动；
 * - 只渲染当前页附近窗口内的页面，其余用占位块代替，避免一次性渲染上百页导致卡死。
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useShallow } from 'zustand/react/shallow';
import type { PDFDocumentProxy, PDFPageProxy } from 'pdfjs-dist';

import { useAppStore } from '../../stores/useAppStore';
import { usePdfSelection } from '../../hooks/usePdfSelection';
import { useFullscreenSync } from '../../hooks/useAppBootstrap';
import { PdfPage } from './PdfPage';
import { NoteDialog } from './ReadingNotes';
import { createNote, readNotes, writeNote, type ReadingNote } from '../../services/readingNotes';
import { PdfToolbar } from './PdfToolbar';
import { PdfDropzone } from './PdfDropzone';
import type { UsePdfLoaderResult } from '../../hooks/usePdfLoader';
import { SelectionActionButton } from '../TranslationPopup/SelectionActionButton';
import { addMark, readMarks, removeMark, type ReadingMark } from '../../services/readingMarks';
import type { TextSelection } from '../../types';

/** 前后各多渲染多少页，滚动时保证有内容可看。 */
const RENDER_WINDOW = 3;

interface PdfViewerProps {
  loader: UsePdfLoaderResult;
  containerRef: React.RefObject<HTMLDivElement | null>;
  onOpenPdf: () => void;
  onOpenSettings: () => void;
}

export function PdfViewer({ loader, containerRef, onOpenPdf, onOpenSettings }: PdfViewerProps) {
  const doc = useAppStore((state) => state.pdfDoc);
  const info = useAppStore((state) => state.pdfInfo);
  const documentId = info?.documentId;
  const needsPassword = useAppStore((state) => state.pdfNeedsPassword);
  const pushToast = useAppStore((state) => state.pushToast);
  const [draft, setDraft] = useState<{doc:PDFDocumentProxy;page:number}|null>(null);
  useEffect(()=>setDraft(null),[doc]);
  const [boxing, setBoxing] = useState(false);
  useEffect(() => {
    if (!boxing) return;
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setBoxing(false); };
    window.addEventListener('keydown',escape);
    return () => window.removeEventListener('keydown',escape);
  }, [boxing]);
  const [notes, setNotes] = useState<ReadingNote[]>([]);
  const [editingNotes, setEditingNotes] = useState<ReadingNote[] | null>(null);
  const [noteVersion, setNoteVersion] = useState(0);
  useEffect(() => {
    if (!documentId) return;
    let current = true;
    readNotes(documentId).then(items => { if (current) setNotes(items); })
      .catch(() => { if (current) pushToast('error', '无法读取这份文献的笔记。'); });
    return () => { current = false; };
  }, [documentId, noteVersion, pushToast]);
  const [savedMarks, setSavedMarks] = useState<{ docId: string; items: ReadingMark[] } | null>(null);
  const [marksVersion, setMarksVersion] = useState(0);
  useEffect(() => {
    if (!documentId) return;
    let current = true;
    readMarks(documentId).then(items => {
      if (current) setSavedMarks({ docId: documentId, items });
    }).catch(() => { if (current) pushToast('error', '无法读取这份文献的阅读标记。'); });
    return () => { current = false; };
  }, [documentId, marksVersion, pushToast]);

  const saveMark = async (selection: TextSelection, color: string) => {
    if (!documentId || !selection.markRegions?.length) return false;
    try {
      await addMark(documentId, color, selection.text, selection.markRegions, selection.selectionKey);
      setMarksVersion(version => version + 1);
      return true;
    } catch {
      pushToast('error', '未能保存标记，请检查本机可用存储空间后重试。');
      return false;
    }
  };
  const deleteMark = async (id: string) => {
    if (!documentId) return;
    try {
      await removeMark(documentId, id);
      setMarksVersion(version => version + 1);
    } catch {
      pushToast('error', '未能删除标记，请重试。');
    }
  };
  const scale = useAppStore((state) => state.scale);
  const fitWidth = useAppStore((state) => state.fitWidth);
  const setScale = useAppStore((state) => state.setScale);
  const setFitWidth = useAppStore((state) => state.setFitWidth);
  const currentPage = useAppStore((state) => state.currentPage);
  const setCurrentPage = useAppStore((state) => state.setCurrentPage);
  const setPageCount = useAppStore((state) => state.setPageCount);
  const jumpToPage = useAppStore((state) => state.jumpToPage);
  const clearJumpRequest = useAppStore((state) => state.clearJumpRequest);
  const fullscreen = useAppStore((state) => state.fullscreen);
  const setFullscreen = useAppStore((state) => state.setFullscreen);
  useFullscreenSync(setFullscreen);
  const settings = useAppStore(
    useShallow((state) => ({
      sendContext: state.settings.sendContext,
      contextChars: state.settings.contextChars,
      autoTranslate: state.settings.autoTranslateOnSelect,
    })),
  );

  const scrollRef = useRef<HTMLDivElement | null>(null);
  /**
   * 标记滚动容器已挂载。
   *
   * 为什么需要：无文档时 PdfViewer 渲染的是导入区，滚动容器尚不存在；
   * 文档加载后容器才出现。若只依赖普通 ref + effect，选区监听的 effect 可能
   * 在容器挂载前执行并提前返回，之后不再重跑，导致「拖选没反应」。
   * 用 state 触发一次重渲染，保证容器就绪后监听一定挂得上。
   */
  const [containerReady, setContainerReady] = useState(false);
  const pageElements = useRef<Map<number, HTMLDivElement>>(new Map());
  const [dragging, setDragging] = useState(false);

  /** 回调 ref：同时写入外部 containerRef（选区监听用）与内部 scrollRef。 */
  const attachContainer = useCallback(
    (element: HTMLDivElement | null) => {
      scrollRef.current = element;
      containerRef.current = element;
      setContainerReady(element !== null);
    },
    [containerRef],
  );

  /** 页面代理缓存：页码 -> PDFPageProxy（避免重复 getPage）。 */
  const [pageWindow, setPageWindow] = useState<{ doc: PDFDocumentProxy; pages: Map<number, PDFPageProxy> } | null>(null);
  /** 每页在 scale=1 时的尺寸，用于占位高度。 */
  const [baseSizes, setBaseSizes] = useState<Map<number, { width: number; height: number }>>(
    new Map(),
  );

  /* ---------------------------------------------------------------- */
  /* 文档变化：预取页面尺寸与当前页附近页面                            */
  /* ---------------------------------------------------------------- */
  useEffect(() => {
    if (!doc) {
      setPageWindow(null);
      setBaseSizes(new Map());
      return;
    }

    let cancelled = false;

    const loadAllSizes = async () => {
      const sizes = new Map<number, { width: number; height: number }>();
      // 逐页读取，避免瞬间发起大量 worker 请求
      for (let pageNumber = 1; pageNumber <= doc.numPages; pageNumber += 1) {
        if (cancelled) return;
        try {
          const page = await doc.getPage(pageNumber);
          const viewport = page.getViewport({ scale: 1 });
          sizes.set(pageNumber, { width: viewport.width, height: viewport.height });
        } catch {
          sizes.set(pageNumber, { width: 612, height: 792 });
        }
        // 分批更新，让首屏尽快可用
        if (pageNumber % 5 === 0) setBaseSizes(new Map(sizes));
      }
      if (!cancelled) setBaseSizes(new Map(sizes));
    };

    void loadAllSizes();
    setPageCount(doc.numPages);
    setCurrentPage(1);

    return () => {
      cancelled = true;
    };
  }, [doc, setCurrentPage, setPageCount]);

  /** 加载渲染窗口内的页面代理。 */
  useEffect(() => {
    if (!doc) return;
    let cancelled = false;

    const loadWindow = async () => {
      const start = Math.max(1, currentPage - RENDER_WINDOW);
      const end = Math.min(doc.numPages, currentPage + RENDER_WINDOW);

      const next = new Map<number, PDFPageProxy>();
      for (let pageNumber = start; pageNumber <= end; pageNumber += 1) {
        if (cancelled) return;
        try {
          next.set(pageNumber, await doc.getPage(pageNumber));
        } catch {
          // 单页失败跳过
        }
      }
      if (!cancelled) setPageWindow({ doc, pages: next });
    };

    void loadWindow();
    return () => {
      cancelled = true;
    };
  }, [doc, currentPage]);

  /* ---------------------------------------------------------------- */
  /* 自适应宽度                                                        */
  /* ---------------------------------------------------------------- */
  const computeFitScale = useCallback(() => {
    const container = scrollRef.current;
    if (!container || baseSizes.size === 0) return;
    const firstSize = baseSizes.get(1);
    if (!firstSize || firstSize.width === 0) return;
    // 预留滚动条与页面外边距
    const available = container.clientWidth - 48;
    if (available <= 0) return;
    const next = Math.min(Math.max(available / firstSize.width, 0.25), 5);
    setScale(Number(next.toFixed(3)));
    setFitWidth(true);
  }, [baseSizes, setFitWidth, setScale]);

  useLayoutEffect(() => {
    if (!fitWidth) return;
    computeFitScale();
  }, [fitWidth, computeFitScale, fullscreen]);

  // 窗口尺寸变化时重新计算自适应宽度
  useEffect(() => {
    if (!fitWidth) return;
    const container = scrollRef.current;
    if (!container) return;
    const observer = new ResizeObserver(() => computeFitScale());
    observer.observe(container);
    return () => observer.disconnect();
  }, [computeFitScale, fitWidth]);

  /* ---------------------------------------------------------------- */
  /* 滚动时同步当前页码                                                */
  /* ---------------------------------------------------------------- */
  useEffect(() => {
    const container = scrollRef.current;
    if (!container || !doc) return;

    let frame = 0;
    const onScroll = () => {
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        const containerRect = container.getBoundingClientRect();
        // 视口上方三分之一处作为「当前页」判定线，滚动时更符合直觉
        const probe = containerRect.top + containerRect.height * 0.33;

        let best = currentPage;
        let bestDistance = Number.POSITIVE_INFINITY;
        pageElements.current.forEach((element, pageNumber) => {
          const rect = element.getBoundingClientRect();
          const distance = Math.abs(rect.top - probe);
          if (rect.bottom > containerRect.top && rect.top < containerRect.bottom && distance < bestDistance) {
            bestDistance = distance;
            best = pageNumber;
          }
        });
        if (best !== currentPage) setCurrentPage(best);
      });
    };

    container.addEventListener('scroll', onScroll, { passive: true });
    return () => {
      container.removeEventListener('scroll', onScroll);
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, [currentPage, doc, setCurrentPage]);

  /* ---------------------------------------------------------------- */
  /* 跳页                                                              */
  /* ---------------------------------------------------------------- */
  useEffect(() => {
    if (jumpToPage == null) return;
    const element = pageElements.current.get(jumpToPage);
    const container = scrollRef.current;
    if (element && container) {
      container.scrollTo({
        top: element.offsetTop - container.offsetTop - 8,
        behavior: 'smooth',
      });
    }
    setCurrentPage(jumpToPage);
    clearJumpRequest();
  }, [clearJumpRequest, jumpToPage, setCurrentPage]);

  /* ---------------------------------------------------------------- */
  /* 文本选择                                                          */
  /* ---------------------------------------------------------------- */
  usePdfSelection({
    containerRef,
    doc,
    contextChars: settings.sendContext ? settings.contextChars : 0,
    // 容器挂载后才挂载事件监听；否则监听会挂在 null 上而完全失效
    containerReady,
  });

  /* ---------------------------------------------------------------- */
  /* 全屏                                                              */
  /* ---------------------------------------------------------------- */
  const toggleFullscreen = useCallback(() => {
    const element = containerRef.current?.closest('[data-reader-root]') ?? document.documentElement;
    void (async () => {
      try {
        if (document.fullscreenElement) {
          await document.exitFullscreen();
          setFullscreen(false);
        } else {
          await (element as HTMLElement).requestFullscreen();
          setFullscreen(true);
        }
      } catch {
        // 某些浏览器可能拒绝全屏请求（例如非用户手势触发）
      }
    })();
  }, [containerRef, setFullscreen]);

  /* ---------------------------------------------------------------- */
  /* 渲染                                                              */
  /* ---------------------------------------------------------------- */
  const pageNumbers = useMemo(
    () => Array.from({ length: doc?.numPages ?? 0 }, (_, index) => index + 1),
    [doc],
  );

  if (!doc || !info || needsPassword) {
    return <PdfDropzone loader={loader} onOpenPdf={onOpenPdf} onOpenSettings={onOpenSettings} />;
  }

  return (
    <div
      data-reader-root
      className="relative flex h-full min-h-0 flex-col bg-canvas"
      onDragOver={(event) => {
        if (!event.dataTransfer.types.includes('Files')) return;
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        const file = event.dataTransfer.files?.[0];
        if (file) void loader.openFile(file);
      }}
    >
      <PdfToolbar onPageReading={()=>setDraft({doc,page:currentPage})} boxing={boxing} onToggleBox={()=>{window.getSelection()?.removeAllRanges(); setBoxing(!boxing);}} onToggleFullscreen={toggleFullscreen} onFitWidth={computeFitScale} />

      <div className="relative min-h-0 flex-1">
        <div ref={attachContainer} className="h-full overflow-auto px-6 py-5">
          <div className="mx-auto flex w-fit flex-col gap-8 pb-16">
            {pageNumbers.map((pageNumber) => {
              const page = pageWindow?.doc === doc ? pageWindow.pages.get(pageNumber) : null;
              if (page) {
                return (
                  <PdfPage
                    key={info.documentId + ':' + pageNumber}
                    page={page}
                    pageNumber={pageNumber}
                    scale={scale}
                    onBox={boxing ? note=>{setBoxing(false);setEditingNotes([note]);} : undefined}
                    marks={savedMarks?.docId === info.documentId ? savedMarks.items : []}
                    onRemoveMark={deleteMark}
                    notes={notes.filter(note => note.page === pageNumber || note.regions?.some(r => r.pageNumber === pageNumber))}
                    onOpenNotes={setEditingNotes}
                    onMount={(number, element) => {
                      if (element) pageElements.current.set(number, element);
                      else pageElements.current.delete(number);
                    }}
                  />
                );
              }
              // 占位块：使用精确的缩放后尺寸，避免滚动条跳动
              const base = baseSizes.get(pageNumber);
              const width = base ? Math.floor(base.width * scale) : 612 * scale;
              const height = base ? Math.floor(base.height * scale) : 792 * scale;
              return (
                <div
                  key={pageNumber}
                  data-page-number={pageNumber}
                  ref={(element) => {
                    if (element) pageElements.current.set(pageNumber, element);
                    else pageElements.current.delete(pageNumber);
                  }}
                  className="pdf-page relative mx-auto flex items-center justify-center bg-white/70 shadow-sm"
                  style={{ width: `${width}px`, height: `${height}px` }}
                >
                  <span className="text-xs text-ink-faint">第 {pageNumber} 页</span>
                </div>
              );
            })}
          </div>
        </div>

        <SelectionActionButton key={info.documentId} onMark={saveMark} onNote={s => setEditingNotes([createNote(s)])} />
        {editingNotes && <NoteDialog savedIds={notes.map(n=>n.id)} items={editingNotes} onClose={() => setEditingNotes(null)}
          onCommit={async (note, remove) => {
            await writeNote(info.documentId, note, remove);
            setNoteVersion(v => v + 1);
          }} />}
      </div>

      {draft?.doc===doc && <PageReading doc={doc} info={info} page={draft.page} close={()=>setDraft(null)}/>}
      {dragging && (
        <div className="pointer-events-none absolute inset-0 z-30 flex items-center justify-center bg-accent/10">
          <div className="rounded-lg border-2 border-dashed border-accent bg-surface px-6 py-4 text-sm text-ink shadow-lg">
            松开鼠标以导入新的 PDF
          </div>
        </div>
      )}
    </div>
  );
}

/** 供类型检查：确认导入的 PDFDocumentProxy 被使用。 */
export type { PDFDocumentProxy };
