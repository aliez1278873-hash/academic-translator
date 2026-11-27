import { useMemo, useState } from 'react';
import { AlertTriangle, ArrowRight, Check, Copy, Languages, Loader2, RefreshCw, Square, X } from 'lucide-react';

import { useAppStore } from '../../stores/useAppStore';
import { analyzeText, copyToClipboard, formatDuration } from '../../utils';

export function TranslationPanel() {
  const manual = useAppStore((state) => state.manual);
  const setManualInput = useAppStore((state) => state.setManualInput);
  const translateManual = useAppStore((state) => state.translateManual);
  const cancelManual = useAppStore((state) => state.cancelManual);
  const clearManual = useAppStore((state) => state.clearManual);
  const limits = useAppStore((state) => state.serverStatus?.limits ?? null);
  const pushToast = useAppStore((state) => state.pushToast);
  const panelFontSize = useAppStore((state) => state.settings.panelFontSize);
  const setActiveTab = useAppStore((state) => state.setActiveTab);
  const [copied, setCopied] = useState(false);
  const stats = useMemo(() => analyzeText(manual.input), [manual.input]);
  const maxChars = limits?.max_selected_chars ?? 8000;
  const overLimit = stats.chars > maxChars;
  const isLoading = manual.status === 'loading';
  const canTranslate = !!manual.input.trim() && !overLimit && !isLoading;
  const displayText = manual.streamingText || manual.result?.translation || '';

  const handleCopy = async () => {
    if (await copyToClipboard(displayText)) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } else {
      pushToast('error', '复制失败，请选择译文后手动复制。');
    }
  };

  return (
    <section className="flex h-full min-h-0 flex-col" aria-label="文本翻译">
      <div className="flex shrink-0 items-start justify-between border-b border-line px-5 py-4">
        <div>
          <h2 className="text-base font-semibold tracking-tight text-ink">文本翻译</h2>
          <p className="mt-1 text-xs leading-relaxed text-ink-muted">粘贴段落，保留学术表达的准确性。</p>
        </div>
        <button type="button" className="btn-icon -mr-1" onClick={() => setActiveTab('reader')} title="收起面板" aria-label="收起文本翻译面板">
          <X className="size-4" />
        </button>
      </div>
      <div className="flex shrink-0 items-center gap-3 border-b border-line bg-surface-2/60 px-5 py-3 text-xs font-medium">
        <span>英文</span>
        <ArrowRight className="size-3.5 text-ink-faint" aria-hidden="true" />
        <span>简体中文</span>
        <span className="ml-auto text-ink-muted">学术翻译</span>
      </div>
      <div className="flex min-h-[210px] flex-[0.9] flex-col border-b border-line">
        <div className="flex items-center justify-between px-5 pt-4 text-xs">
          <label htmlFor="manual-source" className="font-medium text-ink-muted">原文</label>
          <button type="button" className="rounded px-1 py-1 text-ink-muted hover:text-accent disabled:opacity-40" onClick={clearManual} disabled={isLoading || (!manual.input && !displayText)}>
            清空
          </button>
        </div>
        <textarea
          id="manual-source"
          data-manual-input="true"
          className="min-h-[100px] flex-1 resize-none bg-transparent px-5 py-3 leading-[1.8] text-ink outline-none placeholder:text-ink-faint focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent/40"
          style={{ fontSize: `${panelFontSize}px` }}
          placeholder="在这里粘贴论文中的英文段落…"
          value={manual.input}
          onChange={(event) => setManualInput(event.target.value)}
          onKeyDown={(event) => {
            if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
              event.preventDefault();
              if (canTranslate) void translateManual();
            }
          }}
          aria-invalid={overLimit}
          aria-describedby="manual-input-count"
          spellCheck={false}
        />
        <div id="manual-input-count" className={`px-5 pb-3 text-xs tabular-nums ${overLimit ? 'text-danger' : 'text-ink-faint'}`}>
          {overLimit ? `已超出 ${stats.chars - maxChars} 字符，请缩短原文` : `${stats.chars.toLocaleString()} / ${maxChars.toLocaleString()} 字符 · ${stats.words} 词`}
        </div>
        <div className="flex items-center gap-2 px-5 pb-4">
          {isLoading ? (
            <button type="button" className="btn-secondary flex-1 justify-center" onClick={cancelManual}>
              <Square className="size-3.5" />停止翻译
            </button>
          ) : (
            <button type="button" className="btn-primary flex-1 justify-center" onClick={() => void translateManual()} disabled={!canTranslate} title="Ctrl + Enter">
              <Languages className="size-4" />翻译
              <kbd className="ml-auto text-[11px] font-normal opacity-75">Ctrl ↵</kbd>
            </button>
          )}
          {displayText && (
            <button type="button" className="btn-icon" onClick={() => void translateManual({ bypassCache: true })} disabled={!canTranslate} title="重新翻译" aria-label="重新翻译">
              <RefreshCw className="size-4" />
            </button>
          )}
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col bg-surface-2/40" aria-busy={isLoading}>
        <div className="flex shrink-0 items-center justify-between px-5 pt-4">
          <h3 className="text-xs font-medium text-ink-muted">译文</h3>
          {displayText && (
            <button type="button" className="flex items-center gap-1.5 rounded px-1 py-1 text-xs text-ink-muted hover:text-accent" onClick={() => void handleCopy()}>
              {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
              {copied ? '已复制' : '复制译文'}
            </button>
          )}
        </div>
        <div className="min-h-0 flex-1 overflow-auto px-5 py-3">
          {isLoading && !displayText && (
            <p role="status" className="flex items-center gap-2 py-3 text-sm text-ink-muted">
              <Loader2 className="size-4 animate-spin text-accent" />正在翻译，请稍候…
            </p>
          )}
          {manual.status === 'error' && manual.error && (
            <div role="alert" className="flex gap-2.5 rounded-lg border border-danger/25 bg-danger/5 p-3 text-sm leading-relaxed">
              <AlertTriangle className="mt-0.5 size-4 shrink-0 text-danger" />
              <div>
                <p className="text-danger">{manual.error.message}</p>
                <button type="button" className="btn-secondary mt-3" onClick={() => void translateManual({ bypassCache: true })} disabled={!canTranslate}>
                  <RefreshCw className="size-3.5" />重试
                </button>
              </div>
            </div>
          )}
          {displayText ? (
            <div className="whitespace-pre-wrap break-words leading-[1.9] text-ink" style={{ fontSize: `${panelFontSize}px` }}>
              {displayText}
              {isLoading && manual.streamingText && <span className="ml-1 inline-block h-4 w-0.5 animate-pulse bg-accent align-middle" aria-hidden="true" />}
            </div>
          ) : !isLoading && manual.status !== 'error' && (
            <div className="flex h-full min-h-[120px] flex-col items-center justify-center gap-3 text-center">
              <Languages className="size-7 text-ink-faint/60" strokeWidth={1.3} aria-hidden="true" />
              <p className="text-sm text-ink-muted">在上方输入原文，开始翻译</p>
              <p className="text-xs leading-relaxed text-ink-faint">公式、代码与引用编号会按设置保留。</p>
            </div>
          )}
        </div>
        {manual.status === 'success' && manual.result && (
          <p className="shrink-0 border-t border-line px-5 py-3 text-xs leading-relaxed text-ink-muted">
            {manual.result.fallbackReason ? '网络异常，已用本地模型 · ' : manual.result.engine === 'local' ? '本地模型 · ' : manual.result.engine === 'api' ? 'DeepSeek API · ' : ''}
            {manual.result.cached ? '已从缓存读取' : `翻译完成 · ${formatDuration(manual.result.durationMs)}`}
            {manual.result.protectedCount > 0 && ` · 保留 ${manual.result.protectedCount} 处公式与代码`}
          </p>
        )}
      </div>
    </section>
  );
}
