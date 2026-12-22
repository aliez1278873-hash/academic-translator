/**
 * PDF 阅读器工具栏：页码导航、缩放、自适应宽度、全屏。
 */

import { useCallback } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  Maximize2,
  Minimize2,
  MoveHorizontal,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';

import { useAppStore } from '../../stores/useAppStore';

interface PdfToolbarProps {
  onToggleFullscreen: () => void;
  onFitWidth: () => void;
}

export function PdfToolbar({ onToggleFullscreen, onFitWidth }: PdfToolbarProps) {
  const currentPage = useAppStore((state) => state.currentPage);
  const pageCount = useAppStore((state) => state.pageCount);
  const scale = useAppStore((state) => state.scale);
  const fitWidth = useAppStore((state) => state.fitWidth);
  const parallel = useAppStore(s=>s.activeTab==='parallel');
  const setTab = useAppStore(s=>s.setActiveTab);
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
          title={parallel ? '适合双栏' : '自适应宽度'}
          aria-label={parallel ? '适合双栏' : '自适应宽度'}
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
      {parallel && <><span className="text-xs text-ink-muted">左侧原文　右侧译文</span>
        <button className="btn-secondary" onClick={()=>setTab('reader')}>退出对照</button></>}
    </div>
  );
}
