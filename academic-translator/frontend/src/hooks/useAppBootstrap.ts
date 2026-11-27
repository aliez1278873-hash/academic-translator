/**
 * 应用启动时的初始化：拉取后端状态、加载历史、注册全局快捷键。
 */

import { useEffect } from 'react';
import { useAppStore } from '../stores/useAppStore';

export function useAppBootstrap(): void {
  const refreshServerStatus = useAppStore((state) => state.refreshServerStatus);
  const refreshApiKeyStatus = useAppStore((state) => state.refreshApiKeyStatus);
  const loadHistoryEntries = useAppStore((state) => state.loadHistoryEntries);
  const refreshCacheStats = useAppStore((state) => state.refreshCacheStats);

  useEffect(() => {
    void loadHistoryEntries();
    void refreshCacheStats();
    void refreshApiKeyStatus();
    void refreshServerStatus();

    // 每 30 秒刷新一次后端连接状态（状态栏显示）
    const timer = window.setInterval(() => {
      void refreshServerStatus();
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [loadHistoryEntries, refreshApiKeyStatus, refreshServerStatus, refreshCacheStats]);
}

/**
 * 全局快捷键：
 * - Ctrl/Cmd + Enter：手动翻译面板提交
 * - Esc：关闭所有浮窗
 */
export function useGlobalShortcuts(): void {
  const translateManual = useAppStore((state) => state.translateManual);
  const closeAllPopups = useAppStore((state) => state.closeAllPopups);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      if (event.key === 'Escape') {
        closeAllPopups();
        return;
      }
      // Ctrl/Cmd + Enter 交给具体面板处理（需要判断焦点位置），此处仅处理全局场景
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
        const target = event.target as HTMLElement | null;
        if (target?.dataset.manualInput !== 'true') return;
        event.preventDefault();
        translateManual();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [closeAllPopups, translateManual]);
}

/** 全屏状态同步（用户按 Esc 退出全屏时也要更新 UI）。 */
export function useFullscreenSync(setFullscreen: (value: boolean) => void): void {
  useEffect(() => {
    const handler = () => setFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', handler);
    return () => document.removeEventListener('fullscreenchange', handler);
  }, [setFullscreen]);
}
