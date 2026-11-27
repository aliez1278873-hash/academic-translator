import { useEffect, useRef, useState } from 'react';
import { AppHeader } from './components/Layout/AppHeader';
import { SidebarNav } from './components/Layout/SidebarNav';
import { StatusBar } from './components/Layout/StatusBar';
import { ToastHost } from './components/Layout/ToastHost';
import { PdfViewer } from './components/PdfViewer/PdfViewer';
import { TranslationPanel } from './components/TranslationPanel/TranslationPanel';
import { HistoryPanel } from './components/History/HistoryPanel';
import { SettingsDialog } from './components/Settings/SettingsDialog';
import { TranslationPopupHost } from './components/TranslationPopup/TranslationPopupHost';
import { useAppBootstrap, useGlobalShortcuts } from './hooks/useAppBootstrap';
import { useTheme } from './hooks/useTheme';
import { useAppearance } from './hooks/useAppearance';
import { usePdfLoader } from './hooks/usePdfLoader';
import { useOpenPdf } from './hooks/useOpenPdf';
import { onDesktopOpenFile } from './services/desktopService';
import { useAppStore } from './stores/useAppStore';

export default function App() {
  useTheme();
  useAppBootstrap();
  useGlobalShortcuts();
  const [appearance, setAppearance] = useAppearance();
  const loader = usePdfLoader();
  const { openFile } = loader;
  const openPdf = useOpenPdf(loader);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const activeTab = useAppStore((state) => state.activeTab);
  const documentId = useAppStore((state) => state.pdfInfo?.documentId);

  useEffect(() => onDesktopOpenFile((file) => { void openFile(file); }), [openFile]);

  return (
    <div className="app-shell flex h-dvh min-h-0 flex-col overflow-hidden bg-canvas text-ink">
      <AppHeader loader={loader} onOpenPdf={openPdf} onOpenSettings={() => setSettingsOpen(true)}
        appearance={appearance} onAppearanceChange={setAppearance} />
      <div className="workspace-body relative flex min-h-0 flex-1">
        <SidebarNav loader={loader} onOpenSettings={() => setSettingsOpen(true)} />
        {activeTab !== 'reader' && (
          <aside className="workspace-panel flex min-h-0 shrink-0 flex-col border-r border-line bg-surface" aria-label={activeTab === 'translate' ? '文本翻译面板' : '翻译历史面板'}>
            {activeTab === 'translate' ? <TranslationPanel /> : <HistoryPanel />}
          </aside>
        )}
        <main id="reading-workspace" className="relative flex min-h-0 min-w-0 flex-1 flex-col" aria-label="文献阅读区">
          <PdfViewer key={documentId ?? 'empty'} loader={loader} containerRef={containerRef} onOpenPdf={openPdf} onOpenSettings={() => setSettingsOpen(true)} />
        </main>
      </div>
      <StatusBar onOpenSettings={() => setSettingsOpen(true)} />
      <TranslationPopupHost />
      <ToastHost />
      <SettingsDialog open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </div>
  );
}

