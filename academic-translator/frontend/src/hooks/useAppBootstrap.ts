/**
 * 应用启动时的初始化：拉取后端状态、加载历史、注册全局快捷键。
 */

import { useEffect } from 'react';
import { useAppStore } from '../stores/useAppStore';

export function useAppBootstrap(): void {
  const refreshServerStatus = useAppStore((state) => state.refreshServerStatus);
  const refreshApiKeyStatus = useAppStore((state) => state.refreshApiKeyStatus);
  const loadHistoryEntries = useAppStore((state) => state.loadHistoryEntries);

  useEffect(() => {
    void loadHistoryEntries();
    void refreshApiKeyStatus();
    void refreshServerStatus();

    // 每 30 秒刷新一次后端连接状态
    const timer = window.setInterval(() => {
      void refreshServerStatus();
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [loadHistoryEntries, refreshApiKeyStatus, refreshServerStatus]);
}

/**
 * 全局快捷键：
 * - Esc：关闭所有浮窗
 */
export function useGlobalShortcuts(): void {
  const closeAllPopups = useAppStore((state) => state.closeAllPopups);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      if (event.key === 'Escape') closeAllPopups();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [closeAllPopups]);
}

/** 全屏状态同步（用户按 Esc 退出全屏时也要更新 UI）。 */
export function useFullscreenSync(setFullscreen: (value: boolean) => void): void {
  useEffect(() => {
    const handler = () => setFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', handler);
    return () => document.removeEventListener('fullscreenchange', handler);
  }, [setFullscreen]);
}
