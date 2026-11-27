/**
 * 主题钩子：把设置中的主题应用到 <html> 上，并跟随系统变化。
 */

import { useEffect } from 'react';
import { selectEffectiveTheme, useAppStore } from '../stores/useAppStore';

export function useTheme(): { theme: 'light' | 'dark' } {
  const theme = useAppStore(selectEffectiveTheme);
  const setSystemDark = useAppStore((state) => state.setSystemDark);
  const themeMode = useAppStore((state) => state.settings.theme);

  // 仅在选择「跟随系统」时监听系统主题变化
  useEffect(() => {
    if (themeMode !== 'system' || !window.matchMedia) return;
    const query = window.matchMedia('(prefers-color-scheme: dark)');
    const handler = (event: MediaQueryListEvent) => setSystemDark(event.matches);
    setSystemDark(query.matches);
    query.addEventListener('change', handler);
    return () => query.removeEventListener('change', handler);
  }, [themeMode, setSystemDark]);

  // 把主题写到 <html data-theme>，供 Tailwind 的 dark 变体使用
  useEffect(() => {
    const root = document.documentElement;
    root.dataset.theme = theme;
    root.classList.toggle('dark', theme === 'dark');
    root.style.colorScheme = theme;
  }, [theme]);

  return { theme };
}
