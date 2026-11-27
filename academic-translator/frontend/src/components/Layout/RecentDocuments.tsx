import { useEffect, useMemo, useRef, useState } from 'react';
import { BookMarked, FileText, Trash2, X } from 'lucide-react';
import type { UsePdfLoaderResult } from '../../hooks/usePdfLoader';
import { libraryChanged, listRecentDocuments, readRecentDocument, removeRecentDocument, type RecentDocument } from '../../services/recentDocuments';
import { useAppStore } from '../../stores/useAppStore';
import './recentDocuments.css';

export function RecentDocuments({ loader }: { loader: UsePdfLoaderResult }) {
  const [entries, setEntries] = useState<RecentDocument[]>([]);
  const [expanded, setExpanded] = useState(false);
  const [reading, setReading] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const section = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const active = useAppStore(s => s.pdfInfo?.documentId);
  const setActiveTab = useAppStore(s => s.setActiveTab);
  const pushToast = useAppStore(s => s.pushToast);
  const duplicateNames = useMemo(() => {
    const seen = new Set<string>();
    const duplicates = new Set<string>();
    for (const { name } of entries) {
      if (seen.has(name)) duplicates.add(name);
      seen.add(name);
    }
    return duplicates;
  }, [entries]);

  useEffect(() => {
    let revision = 0;
    const refresh = async () => {
      const current = ++revision;
      try {
        const rows = await listRecentDocuments();
        if (current === revision) { setEntries(rows); setUnavailable(false); }
      } catch {
        if (current === revision) setUnavailable(true);
      }
    };
    void refresh();
    window.addEventListener(libraryChanged, refresh);
    window.addEventListener('focus', refresh);
    return () => {
      revision++;
      window.removeEventListener(libraryChanged, refresh);
      window.removeEventListener('focus', refresh);
    };
  }, []);

  useEffect(() => {
    if (!expanded) return;
    const dismiss = (event: PointerEvent) => {
      if (!section.current?.contains(event.target as Node)) setExpanded(false);
    };
    const onEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { setExpanded(false); toggle.current?.focus(); }
    };
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('keydown', onEscape);
    return () => {
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('keydown', onEscape);
    };
  }, [expanded]);

  async function reopen(entry: RecentDocument) {
    if (reading || loader.loading) return;
    setExpanded(false);
    setActiveTab('reader');
    if (active === entry.documentId && !useAppStore.getState().pdfNeedsPassword) return;
    setReading(true);
    try {
      await loader.openFile(await readRecentDocument(entry));
    } catch {
      pushToast('error', '无法读取已保存的文献，请重新打开原 PDF。');
    } finally {
      setReading(false);
    }
  }

  async function remove(id: string) {
    try { await removeRecentDocument(id); }
    catch { pushToast('error', '移除索引失败，请重试。'); }
  }

  return <div className="recent-documents" ref={section}>
    <button type="button" ref={toggle} className="nav-item recent-toggle" title="最近打开" aria-label="最近打开"
      aria-expanded={expanded} aria-controls="recent-documents-panel" onClick={() => setExpanded(!expanded)}>
      <BookMarked size={18} strokeWidth={1.7} />
    </button>
    <section id="recent-documents-panel" className={`recent-panel${expanded ? ' is-open' : ''}`} aria-label="最近打开的 PDF">
      <header className="recent-heading"><h2>最近打开</h2>
        {entries.length > 0 && <span aria-label={`共 ${entries.length} 份文献`}>{entries.length}</span>}
        <button type="button" className="btn-icon-xs recent-close" aria-label="收起最近打开" onClick={() => { setExpanded(false); toggle.current?.focus(); }}><X size={15} /></button>
      </header>
      {entries.length ? <ul className="recent-list">{entries.map(entry =>
        <li key={entry.documentId} className={entry.documentId === active ? 'is-reading' : ''}>
          <button type="button" className="recent-open" disabled={reading || loader.loading} onClick={() => void reopen(entry)}
            title={entry.name} aria-label={`打开 ${entry.name}`} aria-current={entry.documentId === active ? 'true' : undefined}>
            <FileText size={15} strokeWidth={1.6} /><span className="recent-file"><span>{entry.name}</span>
              {duplicateNames.has(entry.name) && <small>{entry.pageCount} 页 · {entry.documentId.slice(0, 7)}</small>}
            </span>
          </button>
          <button type="button" className="recent-remove" title="从索引移除" aria-label={`从索引移除 ${entry.name}`} onClick={() => void remove(entry.documentId)}>
            <Trash2 size={13} strokeWidth={1.6} />
          </button>
        </li>)}</ul> : <p className="recent-empty">{unavailable ? '暂时无法读取本机索引。' : '打开的 PDF 会显示在这里。'}</p>}
    </section>
  </div>;
}
