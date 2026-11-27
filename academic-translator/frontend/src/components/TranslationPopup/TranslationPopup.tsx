/**
 * 翻译结果浮窗。
 *
 * 必须支持（对应需求第五节）：
 * 自动定位到选段附近、尽量不遮挡原文、根据可视区域调整位置、拖拽、关闭、
 * 复制、字号调整、重新翻译、Loading、错误提示、重试，且不得超出可视区域。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Copy,
  GripHorizontal,
  Loader2,
  Minus,
  Plus,
  RefreshCw,
  RotateCcw,
  X,
} from 'lucide-react';

import { useAppStore, type TranslationPopup as PopupState } from '../../stores/useAppStore';
import { useDraggable } from '../../hooks/useDraggable';
import { copyToClipboard, cx, formatDuration, summarize } from '../../utils';

interface TranslationPopupProps {
  popup: PopupState;
}

export function TranslationPopup({ popup }: TranslationPopupProps) {
  const closePopup = useAppStore((state) => state.closePopup);
  const retryPopup = useAppStore((state) => state.retryPopup);
  const updateGeometry = useAppStore((state) => state.updatePopupGeometry);
  const setPopupFontSize = useAppStore((state) => state.setPopupFontSize);
  const pushToast = useAppStore((state) => state.pushToast);
  const requestJumpToPage = useAppStore((state) => state.requestJumpToPage);

  const elementRef = useRef<HTMLDivElement | null>(null);
  const [size, setSize] = useState({ width: popup.geometry.width, height: 260 });
  const [copied, setCopied] = useState(false);
  const [showSource, setShowSource] = useState(false);
  const zIndexRef = useRef(40);
  const [zIndex, setZIndex] = useState(40);

  // 测量真实尺寸，供边界夹取与初始定位使用
  useEffect(() => {
    const element = elementRef.current;
    if (!element) return;
    const observer = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (rect) {
        setSize({ width: Math.round(rect.width), height: Math.round(rect.height) });
      }
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const { onPointerDown, dragging } = useDraggable({
    position: { x: popup.geometry.x, y: popup.geometry.y },
    size,
    onPositionChange: (position) =>
      updateGeometry(popup.id, { ...position, userPositioned: true }),
    onDragStart: () => {
      zIndexRef.current += 1;
      setZIndex(zIndexRef.current);
    },
  });

  const handleCopy = useCallback(async () => {
    const text = popup.result?.translation ?? popup.streamingText;
    if (!text) return;
    const ok = await copyToClipboard(text);
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } else {
      pushToast('error', '复制失败：浏览器拒绝了剪贴板访问，请手动选择文本复制。');
    }
  }, [popup.result, popup.streamingText, pushToast]);

  const changeFontSize = useCallback(
    (delta: number) => setPopupFontSize(popup.id, popup.fontSize + delta),
    [popup.fontSize, popup.id, setPopupFontSize],
  );

  const statusLabel = useMemo(() => {
    if (popup.status === 'loading') {
      if (popup.phase === 'checking-cache') return '检查缓存…';
      if (popup.phase === 'streaming') return '正在生成译文…';
      return '正在翻译…';
    }
    if (popup.status === 'success') {
      if (popup.result?.fallbackReason) return '网络异常 · 已回退';
      if (popup.result?.engine === 'local') return popup.result.cached ? '本地译文 · 来自缓存' : '本地译文';
      if (popup.result?.cached) return '来自缓存';
      if (popup.result?.engine === 'api') return `API 译文 · ${formatDuration(popup.result.durationMs)}`;
      return `完成 · ${formatDuration(popup.result?.durationMs ?? 0)}`;
    }
    if (popup.status === 'cancelled') return '已取消';
    if (popup.status === 'error') return '翻译失败';
    return '待翻译';
  }, [popup.phase, popup.result, popup.status]);

  const displayText = popup.streamingText || popup.result?.translation || '';
  const isStreaming = popup.status === 'loading' && popup.streamingText.length > 0;

  return (
    <div
      ref={elementRef}
      className={cx(
        'fixed flex flex-col overflow-hidden rounded-lg border border-line bg-surface shadow-2xl',
        dragging && 'select-none',
      )}
      style={{
        left: popup.geometry.x,
        top: popup.geometry.y,
        width: popup.geometry.width,
        maxHeight: 'min(72vh, 640px)',
        zIndex,
      }}
      role="dialog"
      aria-label="翻译结果"
    >
      {/* 标题栏（拖拽手柄） */}
      <div
        className={cx(
          'flex touch-none select-none shrink-0 items-center gap-2 border-b border-line bg-surface-2/70 px-2 py-1.5',
          dragging ? 'cursor-grabbing' : 'cursor-grab',
        )}
        onPointerDown={onPointerDown}
      >
        <GripHorizontal className="size-4 shrink-0 text-ink-faint" />

        {/* 来源信息：论文名 + 页码，可点击跳回原文 */}
        <button
          type="button"
          data-drag-page
          className="cursor-inherit min-w-0 flex-1 truncate text-left text-xs text-ink-muted hover:text-accent"
          onClick={() => {
            if (popup.selection.pageNumber) {
              requestJumpToPage(popup.selection.pageNumber);
            }
          }}
          title={
            popup.selection.pageNumber
              ? `点击跳回第 ${popup.selection.pageNumber} 页`
              : '无页码信息'
          }
        >
          {popup.selection.pageNumber ? `第 ${popup.selection.pageNumber} 页` : '翻译'}
          <span className="mx-1.5 text-ink-faint">·</span>
          <span className="text-ink-faint">{statusLabel}</span>
        </button>

        {/* 字号 */}
        <div className="flex shrink-0 items-center gap-0.5">
          <button
            type="button"
            className="btn-icon-xs"
            onClick={() => changeFontSize(-1)}
            title="减小字号"
            aria-label="减小字号"
            disabled={popup.fontSize <= 11}
          >
            <Minus className="size-3.5" />
          </button>
          <span className="w-6 text-center text-[11px] tabular-nums text-ink-faint">
            {popup.fontSize}
          </span>
          <button
            type="button"
            className="btn-icon-xs"
            onClick={() => changeFontSize(1)}
            title="增大字号"
            aria-label="增大字号"
            disabled={popup.fontSize >= 30}
          >
            <Plus className="size-3.5" />
          </button>
        </div>

        <div className="mx-0.5 h-4 w-px shrink-0 bg-line" />

        <button
          type="button"
          className="btn-icon-xs"
          onClick={() => void handleCopy()}
          title="复制译文"
          aria-label="复制译文"
          disabled={!displayText}
        >
          {copied ? <Check className="size-3.5 text-success" /> : <Copy className="size-3.5" />}
        </button>

        <button
          type="button"
          className="btn-icon-xs"
          onClick={() => retryPopup(popup.id)}
          title="重新翻译（忽略缓存）"
          aria-label="重新翻译"
          disabled={popup.status === 'loading'}
        >
          <RefreshCw className="size-3.5" />
        </button>

        <button
          type="button"
          className="btn-icon-xs hover:text-danger"
          onClick={() => closePopup(popup.id)}
          title="关闭"
          aria-label="关闭"
        >
          <X className="size-3.5" />
        </button>
      </div>

      {/* 内容区 */}
      <div className="min-h-0 flex-1 overflow-auto px-3 py-2">
        {/* 原文（可折叠，方便对照） */}
        <button
          type="button"
          className="mb-1.5 flex w-full items-center gap-1 text-left text-[11px] text-ink-faint hover:text-ink-muted"
          onClick={() => setShowSource((value) => !value)}
        >
          <span>{showSource ? '隐藏原文' : '显示原文'}</span>
          <span className="truncate">
            {!showSource && `· ${summarize(popup.selection.text, 48)}`}
          </span>
        </button>

        {showSource && (
          <div
            className="mb-2 max-h-32 overflow-auto rounded border border-line bg-surface-2/50 p-2 leading-relaxed text-ink-muted"
            style={{ fontSize: `${Math.max(11, popup.fontSize - 2)}px` }}
            data-no-drag
          >
            {popup.selection.text}
          </div>
        )}

        {/* 状态：Loading */}
        {popup.status === 'loading' && !displayText && (
          <div className="flex items-center gap-2 py-4 text-sm text-ink-muted">
            <Loader2 className="size-4 animate-spin text-accent" />
            {statusLabel}
          </div>
        )}

        {/* 状态：错误 */}
        {popup.status === 'error' && popup.error && (
          <div className="py-1">
            <div className="flex gap-2 rounded border border-danger/40 bg-danger/5 p-2.5 text-sm">
              <AlertTriangle className="mt-0.5 size-4 shrink-0 text-danger" />
              <div className="min-w-0 flex-1">
                <p className="text-danger">{popup.error.message}</p>
                {popup.error.code === 'api_key_missing' || popup.error.code === 'api_key_invalid' ? (
                  <p className="mt-1 text-xs text-ink-muted">
                    可在「设置」中填写密钥，也可切换到免费本地模型。
                  </p>
                ) : null}
              </div>
            </div>
            <div className="mt-2 flex gap-2">
              <button type="button" className="btn-secondary text-xs" onClick={() => retryPopup(popup.id)}>
                <RotateCcw className="size-3.5" />
                重试
              </button>
            </div>
          </div>
        )}

        {/* 状态：已取消 */}
        {popup.status === 'cancelled' && (
          <div className="flex items-center justify-between py-2 text-sm text-ink-muted">
            <span>请求已取消。</span>
            <button type="button" className="btn-secondary text-xs" onClick={() => retryPopup(popup.id)}>
              <RotateCcw className="size-3.5" />
              重新翻译
            </button>
          </div>
        )}

        {/* 译文 */}
        {popup.result?.fallbackReason && popup.result.engine === 'local' && (
          <p className="mb-1 text-xs font-medium text-ink-muted" role="status">本地模型翻译</p>
        )}
        {displayText && (
          <div
            className="whitespace-pre-wrap break-words leading-relaxed text-ink"
            style={{ fontSize: `${popup.fontSize}px` }}
            data-no-drag
          >
            {displayText}
            {isStreaming && <span className="ml-0.5 inline-block h-4 w-1 animate-pulse bg-accent align-middle" />}
          </div>
        )}

        {/* 完成后的操作行 */}
        {popup.status === 'success' && popup.result && (
          <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-line pt-2 text-[11px] text-ink-faint">
            <button
              type="button"
              className="hover:text-accent"
              onClick={() => void handleCopy()}
            >
              {copied ? '已复制' : '复制译文'}
            </button>
            <button type="button" className="hover:text-accent" onClick={() => retryPopup(popup.id)}>
              重新翻译
            </button>
            {popup.result.model ? <span>模型 {popup.result.model}</span> : null}
            {popup.result.protectedCount > 0 || popup.protectedCount > 0 ? (
              <span title="公式、代码、引用编号等已被保护，不会被模型改写">
                已保护 {popup.protectedCount || popup.result.protectedCount} 处公式/代码
              </span>
            ) : null}
            {popup.result.usage.total_tokens > 0 ? (
              <span>{popup.result.usage.total_tokens} tokens</span>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}
