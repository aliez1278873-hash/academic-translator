/**
 * 本地设置持久化（localStorage）。
 *
 * 只保存用户偏好（主题、字号、缓存开关等），**绝不保存任何 API Key**。
 */

import { DEFAULT_SETTINGS, type AppSettings, type ThemeMode } from '../types';

const STORE_KEY = 'academic-translator-settings-v1';

type PartialSettings = Partial<AppSettings>;

/** 校验并合并未知的设置对象，避免旧版本残留的非法值破坏应用。 */
export function normalizeSettings(raw: unknown): AppSettings {
  if (!raw || typeof raw !== 'object') return { ...DEFAULT_SETTINGS };
  const input = raw as PartialSettings;

  const num = (value: unknown, fallback: number, min: number, max: number): number => {
    const parsed = typeof value === 'number' ? value : Number(value);
    if (!Number.isFinite(parsed)) return fallback;
    return Math.min(Math.max(parsed, min), max);
  };
  const bool = (value: unknown, fallback: boolean): boolean =>
    typeof value === 'boolean' ? value : fallback;

  const theme: ThemeMode =
    input.theme === 'light' || input.theme === 'dark' || input.theme === 'system'
      ? input.theme
      : DEFAULT_SETTINGS.theme;

  // Older saved preferences came from the API-only version.
  const legacyApi = input.translationEngine === undefined && typeof input.protectFormulas === 'boolean';
  return {
    theme,
    exportExcerptTranslations: bool(input.exportExcerptTranslations, DEFAULT_SETTINGS.exportExcerptTranslations),
    translationEngine: input.translationEngine === 'api' || legacyApi ? 'api' : 'local',
    autoTranslateOnSelect: bool(
      input.autoTranslateOnSelect,
      DEFAULT_SETTINGS.autoTranslateOnSelect,
    ),
    protectFormulas: bool(input.protectFormulas, DEFAULT_SETTINGS.protectFormulas),
    sendContext: bool(input.sendContext, DEFAULT_SETTINGS.sendContext),
    contextChars: num(input.contextChars, DEFAULT_SETTINGS.contextChars, 0, 2000),
    popupFontSize: num(input.popupFontSize, DEFAULT_SETTINGS.popupFontSize, 11, 30),
    panelFontSize: num(input.panelFontSize, DEFAULT_SETTINGS.panelFontSize, 11, 30),
    enableCache: bool(input.enableCache, DEFAULT_SETTINGS.enableCache),
    useStreaming: bool(input.useStreaming, DEFAULT_SETTINGS.useStreaming),
    requestTimeoutMs: num(
      input.requestTimeoutMs,
      DEFAULT_SETTINGS.requestTimeoutMs,
      10_000,
      600_000,
    ),
    maxRetries: num(input.maxRetries, DEFAULT_SETTINGS.maxRetries, 0, 5),
    maxHistoryEntries: num(
      input.maxHistoryEntries,
      DEFAULT_SETTINGS.maxHistoryEntries,
      20,
      2000,
    ),
  };
}

export function loadSettings(): AppSettings {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    if (!raw) return { ...DEFAULT_SETTINGS };
    return normalizeSettings(JSON.parse(raw) as unknown);
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

export function saveSettings(settings: AppSettings): void {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(settings));
  } catch {
    // 隐私模式下 localStorage 可能不可写，忽略即可
  }
}

export function resetSettings(): AppSettings {
  const defaults = { ...DEFAULT_SETTINGS };
  saveSettings(defaults);
  return defaults;
}
