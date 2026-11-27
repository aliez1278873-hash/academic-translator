/**
 * PDF 阅读器工具栏：页码导航、缩放、自适应宽度、全屏。
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ClipboardCopy,
  Scan,
  ChevronLeft,
  ChevronRight,
  Maximize2,
  Minimize2,
  MoveHorizontal,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';

import { useAppStore } from '../../stores/useAppStore';

import { readStoredHistory } from '../../services/historyService';
import { readNotes } from '../../services/readingNotes';
import { readMarks } from '../../services/readingMarks';
import { translateReadingExcerpt } from '../../services/excerptTranslation';
import { fetchStatus } from '../../services/apiClient';
import { collectReadingExcerpts, excerptsToHtml, excerptsToMarkdown } from '../../services/readingExcerpts';
import { startClipboardWrite } from '../../utils';
import { prepareExcerptMath } from '../../services/excerptMath';

async function prepareReadingExcerpts(signal: AbortSignal, progress: (message: string) => void) {
  const { pdfInfo, pdfDoc, settings, serverStatus, apiKeyStatus, pushToast } = useAppStore.getState();
  if (!pdfInfo || !pdfDoc) return;
  const id = pdfInfo.documentId;
  const [history, marks, notes, metadata] = await Promise.all([
    settings.exportExcerptTranslations ? readStoredHistory() : [], readMarks(id), readNotes(id),
    pdfDoc.getMetadata().catch(() => null),
  ]);
  signal.throwIfAborted();
  const entries = collectReadingExcerpts(id, history, marks, notes);
  if (!entries.length) {
    pushToast('info', '当前文献暂无阅读摘录');
    return;
  }
  let failed = 0;
  let unsaved = 0;
  await prepareExcerptMath(pdfDoc, entries, signal);
  const translatable = entries.filter(entry => !entry.parts || entry.parts.some(part => part.translate));
  if (settings.exportExcerptTranslations && translatable.length) {
    progress(`正在补译 0/${translatable.length}`);
    const status = await fetchStatus({ signal, maxRetries: 0, timeoutMs: 3000 }).catch(() => null);
    const configured = status?.api_key_configured ?? apiKeyStatus?.configured ?? serverStatus?.api_key_configured;
    for (const [index, entry] of translatable.entries()) {
      signal.throwIfAborted();
      try {
        const result = await translateReadingExcerpt(
          entry, pdfInfo, configured ? 'api' : 'local', settings, signal,
          status?.model ?? serverStatus?.model);
        entry.translation = result.value;
        if (!result.stored) unsaved++;
      } catch {
        signal.throwIfAborted();
        failed++;
      }
      progress(`正在补译 ${index + 1}/${translatable.length}`);
    }
  }
  signal.throwIfAborted();
  const title = (metadata?.info as { Title?: string } | undefined)?.Title;
  const summary = [`已复制 ${entries.length} 条阅读摘录。`];
  if (failed) summary.push(`${failed} 条未能补译，已保留原文和笔记。`);
  if (unsaved) summary.push(`${unsaved} 条译文未能缓存。`);
  return { html: excerptsToHtml(title?.trim() || pdfInfo.name,entries), markdown: excerptsToMarkdown(title?.trim() || pdfInfo.name, entries), summary: summary.join('') };
}

interface PdfToolbarProps {
  onPageReading: () => void;
  boxing: boolean;
  onToggleBox: () => void;
  onToggleFullscreen: () => void;
  onFitWidth: () => void;
}

export function PdfToolbar({ onPageReading, boxing, onToggleBox, onToggleFullscreen, onFitWidth }: PdfToolbarProps) {
  const [progress, setProgress] = useState('');
  const [pending, setPending] = useState<{ markdown: string; html: string; summary: string } | null>(null);
  const exporting = useRef<AbortController | null>(null);
  const includeTranslations = useAppStore(state => state.settings.exportExcerptTranslations);
  useEffect(() => {
    setPending(null);
    return () => exporting.current?.abort();
  }, [includeTranslations]);
  const report = useAppStore(state => state.pushToast);
  const copy = async () => {
    if (exporting.current) return;
    const controller = new AbortController();
    exporting.current = controller;
    setProgress('正在整理摘录…');
    setPending(null);
    try {
      const preparing = prepareReadingExcerpts(controller.signal, setProgress);
      const write = startClipboardWrite(preparing);
      const result = await preparing;
      const copied = await write;
      if (!result || controller.signal.aborted) return;
      if (copied) report('success', result.summary);
      else {
        setPending(result);
        report('error', '复制失败，摘录已保留，可手动复制或重试。');
      }
    } catch {
      if (!controller.signal.aborted) useAppStore.getState().pushToast('error', '无法读取当前文献的摘录，请重试。');
    } finally {
      exporting.current = null;
      setProgress('');
    }
  };

  const currentPage = useAppStore((state) => state.currentPage);
  const pageCount = useAppStore((state) => state.pageCount);
  const scale = useAppStore((state) => state.scale);
  const fitWidth = useAppStore((state) => state.fitWidth);
  const fullscreen = useAppStore((state) => state.fullscreen);
  const zoomIn = useAppStore((state) => state.zoomIn);
  const zoomOut = useAppStore((state) => state.zoomOut);
  const requestJumpToPage = useAppStore((state) => state.requestJumpToPage);

  const goTo = useCallback(
    (page: number) => {
      if (pageCount === 0) return;
      requestJumpToPage(Math.min(Math.max(1, page), pageCount));
    },
    [pageCount, requestJumpToPage],
  );

  return (
    <div className="reader-toolbar flex min-h-[54px] flex-wrap items-center gap-1 border-b border-line bg-surface px-4 py-2 text-sm">
      {/* 页码导航 */}
      <div className="flex items-center gap-1">
        <button
          type="button"
          className="btn-icon"
          onClick={() => goTo(currentPage - 1)}
          disabled={currentPage <= 1 || pageCount === 0}
          title="上一页"
          aria-label="上一页"
        >
          <ChevronLeft className="size-4" />
        </button>
        <input
          type="number"
          className="w-14 rounded border border-line bg-surface-2 px-1.5 py-0.5 text-center text-sm tabular-nums outline-none focus:border-accent"
          value={currentPage}
          min={1}
          max={pageCount || 1}
          onChange={(event) => {
            const value = Number(event.target.value);
            if (Number.isFinite(value) && value >= 1) goTo(value);
          }}
          aria-label="跳转到页码"
        />
        <span className="text-ink-faint tabular-nums">/ {pageCount || '-'}</span>
        <button
          type="button"
          className="btn-icon"
          onClick={() => goTo(currentPage + 1)}
          disabled={pageCount === 0 || currentPage >= pageCount}
          title="下一页"
          aria-label="下一页"
        >
          <ChevronRight className="size-4" />
        </button>
      </div>

      <div className="mx-1 h-4 w-px bg-line" />

      {/* 缩放 */}
      <div className="flex items-center gap-1">
        <button
          type="button"
          className="btn-icon"
          onClick={zoomOut}
          title="缩小"
          aria-label="缩小"
        >
          <ZoomOut className="size-4" />
        </button>
        <span className="w-12 text-center tabular-nums text-ink-muted">
          {fitWidth ? '自适应' : `${Math.round(scale * 100)}%`}
        </span>
        <button type="button" className="btn-icon" onClick={zoomIn} title="放大" aria-label="放大">
          <ZoomIn className="size-4" />
        </button>
        <button
          type="button"
          className={`btn-icon ${fitWidth ? 'text-accent' : ''}`}
          onClick={onFitWidth}
          title="自适应宽度"
          aria-label="自适应宽度"
        >
          <MoveHorizontal className="size-4" />
        </button>
      </div>

      <div className="mx-1 h-4 w-px bg-line" />

      <button
        type="button"
        className="btn-icon"
        onClick={onToggleFullscreen}
        title={fullscreen ? '退出全屏' : '全屏阅读'}
        aria-label={fullscreen ? '退出全屏' : '全屏阅读'}
      >
        {fullscreen ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
      </button>
      <button type="button" className="btn-secondary ml-auto shrink-0 text-xs" onClick={onPageReading}>本页双语</button>
      <button type="button" aria-pressed={boxing} title="在页内拖动框选，Esc 取消" onClick={onToggleBox}
        className={`btn-secondary shrink-0 text-xs ${boxing ? 'border-accent text-accent' : ''}`}>
        <Scan className="size-4"/>框选公式
      </button>
      <button type="button" className="btn-secondary shrink-0 text-xs" disabled={!!progress} onClick={() => void copy()}>
        <ClipboardCopy className="size-4" /><span aria-live="polite">{progress || '复制阅读摘录'}</span>
      </button>
      {pending && <section aria-label="手动复制阅读摘录" className="w-full space-y-2 py-2">
        <label className="block" htmlFor="excerpt-manual-copy">剪贴板写入失败。可选中下方摘录手动复制，或重试。</label>
        <textarea id="excerpt-manual-copy" aria-label="待复制的 Markdown" readOnly value={pending.markdown}
          onFocus={event => event.target.select()} className="w-full rounded border border-line bg-surface p-2" rows={5} />
        <div className="flex gap-2">
          <button type="button" className="btn-secondary" onClick={async () => {
            if (await startClipboardWrite(Promise.resolve(pending))) {
              report('success', pending.summary);
              setPending(null);
            } else report('error', '剪贴板仍不可用，请手动复制。');
          }}>重试复制</button>
          <button type="button" className="btn-secondary" onClick={() => setPending(null)}>关闭</button>
        </div>
      </section>}
    </div>
  );
}
