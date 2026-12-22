import { useMemo, useState } from 'react';
import { Check, Copy, FileText, History, Search, Trash2, X } from 'lucide-react';

import { useAppStore } from '../../stores/useAppStore';
import { filterHistory, historyToMarkdown } from '../../services/historyService';
import { copyToClipboard, formatRelativeTime, summarize } from '../../utils';
import type { HistoryEntry } from '../../types';

const SOURCE_LABEL: Record<string, string> = { pdf: '文献选段', manual: '文本翻译', retry: '重新翻译', history: '历史记录' };

export function HistoryPanel() {
  const history = useAppStore((state) => state.history);
  const query = useAppStore((state) => state.historyQuery);
  const setQuery = useAppStore((state) => state.setHistoryQuery);
  const currentDocumentOnly = useAppStore((state) => state.historyCurrentDocumentOnly);
  const setCurrentDocumentOnly = useAppStore((state) => state.setHistoryCurrentDocumentOnly);
  const openHistoryEntry = useAppStore((state) => state.openHistoryEntry);
  const deleteEntry = useAppStore((state) => state.deleteHistoryEntry);
  const clearAll = useAppStore((state) => state.clearAllHistory);
  const pdfInfo = useAppStore((state) => state.pdfInfo);
  const pushToast = useAppStore((state) => state.pushToast);
  const setActiveTab = useAppStore((state) => state.setActiveTab);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [clearing, setClearing] = useState(false);
  const documentId = currentDocumentOnly ? pdfInfo?.documentId : undefined;
  const filtered = useMemo(() => filterHistory(history, { query, documentId }), [history, query, documentId]);

  const handleCopy = async (entry: HistoryEntry) => {
    if (await copyToClipboard(`【原文】\n${entry.sourceText}\n\n【译文】\n${entry.translation}`)) {
      setCopiedId(entry.id);
      window.setTimeout(() => setCopiedId(null), 1500);
    } else {
      pushToast('error', '复制失败，请打开记录后手动复制。');
    }
  };

  const handleExport = async () => {
    const ok = await copyToClipboard(historyToMarkdown(filtered));
    pushToast(ok ? 'success' : 'error', ok ? `已复制 ${filtered.length} 条记录，可粘贴到笔记中。` : '复制失败，无法访问剪贴板。');
  };

  const handleClear = async () => {
    setClearing(true);
    try {
      if (await clearAll()) setConfirmClear(false);
    } finally {
      setClearing(false);
    }
  };

  return (
    <section className="flex h-full min-h-0 flex-col" aria-label="翻译历史">
      <div className="flex shrink-0 items-start justify-between border-b border-line px-5 py-4">
        <div><h2 className="text-base font-semibold tracking-tight text-ink">翻译历史</h2><p className="mt-1 text-xs leading-relaxed text-ink-muted">回顾译文，继续上次的思考。</p></div>
        <button type="button" className="btn-icon -mr-1" onClick={() => setActiveTab('reader')} title="收起面板" aria-label="收起翻译历史面板"><X className="size-4" /></button>
      </div>
      <div className="shrink-0 space-y-3 border-b border-line px-5 py-4">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-faint" aria-hidden="true" />
          <input type="search" className="input w-full pl-9 text-sm" placeholder="搜索原文、译文或文献" aria-label="搜索翻译历史" value={query} onChange={(event) => setQuery(event.target.value)} />
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span className="text-ink-muted" role="status">{filtered.length} 条记录</span>
          {pdfInfo && <button type="button" className={`chip ml-auto ${currentDocumentOnly ? 'chip-active' : ''}`} onClick={() => setCurrentDocumentOnly(!currentDocumentOnly)} aria-pressed={currentDocumentOnly} title="按文献内容筛选，旧记录可在全部历史查看"><FileText className="size-3.5" />仅当前文献</button>}
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-auto bg-surface-2/40">
        {filtered.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center px-6 py-10 text-center">
            <span className="mb-4 flex size-12 items-center justify-center rounded-2xl border border-line bg-surface"><History className="size-6 text-ink-faint" strokeWidth={1.4} aria-hidden="true" /></span>
            <p className="text-sm font-medium text-ink">{history.length === 0 ? '你的译文，会留在这里' : '没有找到匹配的记录'}</p>
            <p className="mt-2 text-xs leading-[1.8] text-ink-muted">{history.length === 0 ? '翻译文献选段后，记录会自动保存在本机。' : '试试其他关键词，或取消文献筛选。'}</p>
            {history.length > 0 && <button type="button" className="btn-secondary mt-4" onClick={() => { setQuery(''); setCurrentDocumentOnly(false); }}>显示全部记录</button>}
          </div>
        ) : (
          <ul className="space-y-3 p-4">
            {filtered.map((entry) => (
              <li key={entry.id} className="group rounded-xl border border-line bg-surface p-4 transition-colors hover:border-accent/35">
                <div className="mb-3 flex items-center gap-2 text-xs text-ink-muted">
                  <span className="rounded bg-accent/8 px-2 py-1 text-accent">{SOURCE_LABEL[entry.source] ?? entry.source}</span>
                  {entry.pageNumber ? <span>第 {entry.pageNumber} 页</span> : null}
                  <span className="ml-auto shrink-0 text-[11px]">{formatRelativeTime(entry.createdAt)}</span>
                </div>
                <button type="button" className="block w-full rounded text-left" onClick={() => openHistoryEntry(entry)} title="查看完整译文与原文位置">
                  {entry.docName && <p className="mb-2 truncate text-xs text-ink-muted" title={entry.docName}>{entry.docName}</p>}
                  <p className="mb-2 line-clamp-2 text-xs leading-relaxed text-ink-muted">{summarize(entry.sourceText, 140)}</p>
                  <p className="line-clamp-3 text-sm leading-[1.8] text-ink">{summarize(entry.translation, 200)}</p>
                </button>
                <div className="mt-3 flex items-center justify-between border-t border-line pt-2 text-xs">
                  <button type="button" className="flex items-center gap-1.5 rounded py-1 text-ink-muted hover:text-accent" onClick={() => void handleCopy(entry)}>{copiedId === entry.id ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}{copiedId === entry.id ? '已复制' : '复制对照'}</button>
                  <button type="button" className="btn-icon opacity-60 hover:opacity-100" onClick={() => void deleteEntry(entry.id)} title="删除记录" aria-label={`删除记录：${summarize(entry.sourceText, 30)}`}><Trash2 className="size-3.5" /></button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line px-4 py-3">
        <button type="button" className="btn-secondary text-xs" onClick={() => void handleExport()} disabled={filtered.length === 0} title="将筛选后的记录复制为 Markdown"><Copy className="size-3.5" />复制 Markdown</button>
        {confirmClear ? (
          <div className="ml-auto flex items-center gap-1.5"><button type="button" className="btn-danger text-xs" onClick={() => void handleClear()} disabled={clearing}>确认清空</button><button type="button" className="btn-icon" onClick={() => setConfirmClear(false)} disabled={clearing} aria-label="取消清空"><X className="size-4" /></button></div>
        ) : (
          <button type="button" className="btn-icon ml-auto" onClick={() => setConfirmClear(true)} disabled={history.length === 0} title="清空全部历史" aria-label="清空全部翻译历史"><Trash2 className="size-4" /></button>
        )}
      </div>
    </section>
  );
}
