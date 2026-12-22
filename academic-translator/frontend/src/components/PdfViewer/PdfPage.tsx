/**
 * 单个 PDF 页面：canvas 位图 + pdf.js 文本层。
 *
 * 文本层是实现「选中文本 → 翻译」的关键：它是透明文字覆盖在 canvas 之上，
 * 用户选中的是真实 DOM 文本，因此可以可靠地取到选中内容与上下文。
 */

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { TextLayer, PDFPageProxy } from 'pdfjs-dist';
import { PageMarks } from './PageMarks';
import { NotePins } from './ReadingNotes';
import type { ReadingNote } from '../../services/readingNotes';
import type { ReadingMark } from '../../services/readingMarks';
import { TranslationPane } from './TranslationPane';
import { useAppStore } from '../../stores/useAppStore';
import type { Box } from '../../services/pageLayout';

interface PdfPageProps {
  page: PDFPageProxy | null;
  pageNumber: number;
  scale: number;
  parallel?: boolean;
  /** 由外部提供的容器 ref 回调，供滚动定位。 */
  onMount?: (pageNumber: number, element: HTMLDivElement | null) => void;
  marks: ReadingMark[];
  notes: ReadingNote[];
  onOpenNotes: (notes: ReadingNote[]) => void;
  onRemoveMark: (id: string) => Promise<void>;
}

export function PdfPage({ page, pageNumber, scale, parallel, onMount, marks, notes, onOpenNotes, onRemoveMark }: PdfPageProps) {
  const doc=useAppStore(s=>s.pdfDoc);
  const documentId=useAppStore(s=>s.pdfInfo?.documentId);
  const [located,setLocated]=useState<Box|null>(null);
  const [painted,setPainted]=useState<{page:PDFPageProxy;scale:number}|null>(null);
  useEffect(()=>{
    if (!located) return;
    const timer=window.setTimeout(()=>setLocated(null),1400);
    return ()=>window.clearTimeout(timer);
  },[located]);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const textLayerRef = useRef<HTMLDivElement | null>(null);
  const textLayerInstance = useRef<TextLayer | null>(null);
  const renderTaskRef = useRef<{ cancel: () => void } | null>(null);
  const size = page?.getViewport({ scale }) ?? {width:0,height:0};
  const [ready, setReady] = useState(false);
  const [renderError, setRenderError] = useState<string | null>(null);
  const [renderAttempt,setRenderAttempt]=useState(0);

  useLayoutEffect(() => {
    onMount?.(pageNumber, containerRef.current);
    return () => onMount?.(pageNumber, null);
  }, [onMount, pageNumber]);

  useEffect(() => {
    if (!page) return;
    let cancelled = false;

    const viewport = page.getViewport({ scale });

    const canvas = canvasRef.current;
    const textLayerDiv = textLayerRef.current;
    if (!canvas || !textLayerDiv) return;

    // 取消上一轮渲染，避免旧任务覆盖新画面
    renderTaskRef.current?.cancel();
    textLayerInstance.current?.cancel();
    textLayerInstance.current = null;

    setReady(false);
    setRenderError(null);

    const outputScale = window.devicePixelRatio || 1;
    const context = canvas.getContext('2d', { alpha: false });
    if (!context) {
      setRenderError('浏览器不支持 Canvas 2D，无法渲染 PDF。');
      return;
    }

    canvas.width = Math.floor(viewport.width * outputScale);
    canvas.height = Math.floor(viewport.height * outputScale);
    canvas.style.width = `${Math.floor(viewport.width)}px`;
    canvas.style.height = `${Math.floor(viewport.height)}px`;

    // 清空文本层，准备重新写入
    textLayerDiv.replaceChildren();
    textLayerDiv.style.setProperty('--scale-factor', String(viewport.scale));
    textLayerDiv.style.setProperty('--total-scale-factor', String(viewport.scale));
    textLayerDiv.style.width = `${Math.floor(viewport.width)}px`;
    textLayerDiv.style.height = `${Math.floor(viewport.height)}px`;

    const renderTask = page.render({
      canvas,
      canvasContext: context,
      recordOperations: !!parallel,
      viewport,
      ...(outputScale !== 1
        ? { transform: [outputScale, 0, 0, outputScale, 0, 0] }
        : {}),
    });
    renderTaskRef.current = renderTask;

    const run = async () => {
      try {
        await renderTask.promise;
        if (cancelled) return;
        setPainted({page,scale});

        // 文本层：用 pdf.js 官方 TextLayer 渲染，保证选中行为与官方阅读器一致
        const textContent = await page.getTextContent();
        if (cancelled) return;

        const { TextLayer } = await import('pdfjs-dist');
        if (cancelled) return;
        const layer = new TextLayer({
          textContentSource: textContent,
          container: textLayerDiv,
          viewport,
        });
        textLayerInstance.current = layer;
        await layer.render();
        if (!cancelled) setReady(true);
      } catch (error) {
        // 渲染被取消是正常流程（缩放/翻页），不当作错误
        const name = error instanceof Error ? error.name : '';
        if (name === 'RenderingCancelledException' || cancelled) return;
        setRenderError('该页面渲染失败。');
      }
    };

    void run();

    return () => {
      cancelled = true;
      try {
        renderTaskRef.current?.cancel();
      } catch {
        // ignore
      }
      textLayerInstance.current?.cancel();
      textLayerInstance.current = null;
    };
  }, [page, scale,renderAttempt]);

  return (
    <><div
      ref={containerRef}
      data-page-number={pageNumber}
      className="pdf-page relative mx-auto bg-white shadow-[0_1px_3px_rgba(0,0,0,0.18)]"
      style={{
        width: size.width ? `${Math.floor(size.width)}px` : undefined,
        height: size.height ? `${Math.floor(size.height)}px` : undefined,
      }}
    >
      <canvas ref={canvasRef} className="block" />
      {parallel && located && <div className="source-location" style={{left:located.x*scale,top:located.y*scale,
        width:located.w*scale,height:located.h*scale}}/>}

      {/* pdf.js 文本层：透明文字覆盖层，负责文本选择 */}
      <div
        ref={textLayerRef}
        className="textLayer"
        style={{
          position: 'absolute',
          inset: 0,
          overflow: 'hidden',
          // 渲染完成前不显示，避免出现未定位的文字
          opacity: ready ? 1 : 0,
        }}
      />

      {/* 页码角标 */}
      <div className="pointer-events-none absolute -bottom-6 left-1/2 -translate-x-1/2 text-xs text-ink-faint">
        {pageNumber}
      </div>

      <PageMarks marks={marks} aspect={size.height ? size.width / size.height : 0} pageRef={containerRef} pageNumber={pageNumber} onRemove={onRemoveMark} />
      {ready && <NotePins notes={notes} width={size.width} height={size.height} pageNumber={pageNumber}
        layer={textLayerRef.current} onOpen={onOpenNotes} />}


      {renderError && (
        <div className="absolute inset-0 flex items-center justify-center bg-surface/80 text-sm text-danger">
          {renderError}
        </div>
      )}

      {!ready && !renderError && (
        <div className="absolute inset-0 flex items-center justify-center">
          <div className="flex items-center gap-2 text-sm text-ink-faint">
            <span className="size-4 animate-spin rounded-full border-2 border-line border-t-accent" />
            正在渲染第 {pageNumber} 页…
          </div>
        </div>
      )}
    </div>
    {parallel && renderError ? <div className="translation-slot paper-status" style={{width:size.width,height:size.height}}>
      第 {pageNumber} 页渲染失败。<button className="paper-action" onClick={()=>setRenderAttempt(n=>n+1)}>重试本页</button>
    </div> : parallel && page && doc && documentId && <TranslationPane key={documentId+':'+page.pageNumber} doc={doc} documentId={documentId} page={page}
      scale={scale} onLocate={b=>setLocated({...b})} layer={textLayerRef.current}
      source={ready && painted?.page===page && painted.scale===scale ? canvasRef.current : null}/>}</>
  );
}
