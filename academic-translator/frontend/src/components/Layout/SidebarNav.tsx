import { BookOpen, Columns2, FileText, History, Settings, X } from 'lucide-react';
import { useAppStore } from '../../stores/useAppStore';
import type { SidePanelTab } from '../../types';
import type { UsePdfLoaderResult } from '../../hooks/usePdfLoader';
import { RecentDocuments } from './RecentDocuments';

const TABS: Array<{ id: SidePanelTab; label: string; icon: typeof FileText }> = [
  { id: 'reader', label: '文献阅读', icon: BookOpen },
  { id: 'parallel', label: '正文翻译', icon: Columns2 },
  { id: 'history', label: '翻译历史', icon: History },
];

export function SidebarNav({ loader, onOpenSettings }: { loader: UsePdfLoaderResult; onOpenSettings: () => void }) {
  const activeTab = useAppStore((s) => s.activeTab);
  const setActiveTab = useAppStore((s) => s.setActiveTab);
  const historyCount = useAppStore((s) => s.history.length);
  const info = useAppStore((s) => s.pdfInfo);
  const pdfReady = useAppStore(s => s.pdfStatus === 'success' && !s.pdfNeedsPassword);
  const currentPage = useAppStore((s) => s.currentPage);
  return (
    <nav className="workspace-nav flex shrink-0 flex-col" aria-label="工作空间">
      <p className="nav-section-label">工作空间</p>
      <div className="space-y-1">
        {TABS.map(({ id, label, icon: Icon }) => (
          <button key={id} type="button" disabled={id==='parallel' && (!info || loader.loading || !pdfReady)} className={`nav-item ${activeTab === id ? 'is-active' : ''}`} onClick={() => setActiveTab(id)} aria-current={activeTab === id ? 'page' : undefined} title={label}>
            <Icon size={18} strokeWidth={1.7} /><span className="nav-label">{label}</span>
            {id === 'history' && historyCount > 0 && <span className="nav-count">{historyCount > 99 ? '99+' : historyCount}</span>}
          </button>
        ))}
      </div>
      {info && <div className="nav-document-section">
        <p className="nav-section-label">当前文献</p>
          <div className="nav-document">
            <div className="flex items-start gap-2"><FileText size={17} className="mt-0.5 shrink-0 text-accent" /><p className="min-w-0 flex-1 break-words text-xs font-medium leading-relaxed">{info.name}</p><button type="button" className="btn-icon-xs shrink-0" title="关闭当前文献" aria-label="关闭当前文献" onClick={() => void loader.closeDocument()}><X size={13} /></button></div>
            <p className="mt-3 text-[11px] text-ink-muted">第 {currentPage} 页 / 共 {info.pageCount} 页</p>
            <progress className="reading-progress" value={currentPage} max={info.pageCount} aria-label="阅读进度" />
            {info.likelyScanned && <p className="mt-2 text-xs text-warning">扫描版文献需先 OCR 才能选词翻译。</p>}
          </div>
      </div>}
      <RecentDocuments loader={loader} />
      <div className="nav-bottom mt-auto">
        <button type="button" className="nav-item" onClick={onOpenSettings} title="偏好设置"><Settings size={18} strokeWidth={1.7} /><span className="nav-label">偏好设置</span></button>
        <p className="nav-shortcut"><span>打开文献</span><kbd>Ctrl O</kbd></p>
      </div>
    </nav>
  );
}

