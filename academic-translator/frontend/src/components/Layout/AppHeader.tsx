import { BookOpen, ChevronRight, FolderOpen, Moon, Settings, Sun } from 'lucide-react';
import { selectEffectiveTheme, useAppStore } from '../../stores/useAppStore';
import type { UsePdfLoaderResult } from '../../hooks/usePdfLoader';
import type { Appearance } from '../../hooks/useAppearance';

interface AppHeaderProps {
  loader: UsePdfLoaderResult;
  onOpenPdf: () => void;
  onOpenSettings: () => void;
  appearance: Appearance;
  onAppearanceChange: (value: Appearance) => void;
}

export function AppHeader({ loader, onOpenPdf, onOpenSettings, appearance, onAppearanceChange }: AppHeaderProps) {
  const theme = useAppStore(selectEffectiveTheme);
  const setTheme = useAppStore((s) => s.setTheme);
  const pdfInfo = useAppStore((s) => s.pdfInfo);
  const popups = useAppStore((s) => s.popups);
  const closeAllPopups = useAppStore((s) => s.closeAllPopups);

  return (
    <header className="app-header flex shrink-0 items-center border-b border-line bg-surface">
      <a className="app-brand flex shrink-0 items-center gap-3" href="#reading-workspace" aria-label="文献译读，前往阅读区">
        <span className="brand-mark"><BookOpen size={21} strokeWidth={1.7} /></span>
        <span><h1 className="text-[15px] font-semibold tracking-wide">文献译读</h1><span className="brand-caption">ACADEMIC TRANSLATOR</span></span>
      </a>
      <div className="header-document flex min-w-0 items-center gap-2 text-xs text-ink-muted">
        <span className="shrink-0">阅读工作台</span>
        {pdfInfo && <><ChevronRight size={13} className="shrink-0 text-ink-faint" /><span className="truncate" title={pdfInfo.name}>{pdfInfo.name}</span></>}
      </div>
      <div className="header-actions ml-auto flex shrink-0 items-center gap-2 pr-5">
        <div className="appearance-switch" role="group" aria-label="界面风格">
          <button type="button" aria-pressed={appearance === 'research'} onClick={() => onAppearanceChange('research')}>简洁科研</button>
          <button type="button" aria-pressed={appearance === 'library'} onClick={() => onAppearanceChange('library')}>温暖书房</button>
        </div>
        {popups.length > 0 && <button className="btn-secondary popup-close-all" onClick={closeAllPopups}>收起译文 ({popups.length})</button>}
        <button type="button" className="btn-icon" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')} title={theme === 'dark' ? '切换到浅色模式' : '切换到深色模式'} aria-label="切换主题">
          {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
        </button>
        <button type="button" className="btn-icon header-settings" onClick={onOpenSettings} title="设置" aria-label="设置"><Settings size={18} /></button>
        <span className="header-divider" />
        <button type="button" className="btn-primary header-open" onClick={onOpenPdf} disabled={loader.loading}><FolderOpen size={16} /><span>打开 PDF</span></button>
        <input id="open-pdf-input" type="file" accept="application/pdf,.pdf" hidden onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) void loader.openFile(file);
          event.target.value = '';
        }} />
      </div>
    </header>
  );
}

