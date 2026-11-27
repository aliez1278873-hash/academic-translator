import { useCallback, useEffect, useRef } from 'react';
import type { UsePdfLoaderResult } from './usePdfLoader';
import { isDesktop, pickPdfFile } from '../services/desktopService';
import { useAppStore } from '../stores/useAppStore';

/** Shared by the toolbar, empty state, and keyboard shortcut. */
export function useOpenPdf({ openFile, loading }: UsePdfLoaderResult) {
  const picking = useRef(false);
  const open = useCallback(async () => {
    if (loading || picking.current) return;
    if (!isDesktop) {
      (document.getElementById('open-pdf-input') as HTMLInputElement | null)?.click();
      return;
    }
    picking.current = true;
    try {
      const file = await pickPdfFile();
      if (file) await openFile(file);
    } catch {
      useAppStore.getState().pushToast('error', '无法打开文件，请重新选择 PDF。');
    } finally { picking.current = false; }
  }, [loading, openFile]);
  useEffect(() => {
    if (isDesktop) return; // Native application menu owns Ctrl+O.
    const handler = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'o') {
        event.preventDefault();
        void open();
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [open]);
  return open;
}

