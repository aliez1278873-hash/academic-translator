/**
 * 全局状态（Zustand）。
 *
 * 职责：持有 UI 状态并编排服务层调用。所有网络与存储细节都在 services/ 中，
 * 这里只负责状态流转，保证「翻译逻辑与 UI 解耦」。
 */

import { create } from 'zustand';
import type { PDFDocumentProxy } from 'pdfjs-dist';

import type {
  ApiKeyStatus,
  AppErrorInfo,
  AppSettings,
  HistoryEntry,
  PdfDocumentInfo,
  PdfErrorInfo,
  RequestStatus,
  ServerStatus,
  SidePanelTab,
  TextSelection,
  ThemeMode,
  TranslationResult,
} from '../types';

import {
  clearServerCache,
  fetchApiKeyStatus,
  fetchStatus as fetchServerStatus,
  clearApiKey,
  saveApiKey,
  toggleApiKeyPersist,
  verifyApiKey,
} from '../services/apiClient';
import { clearTranslationCache, getCacheStats } from '../services/cacheService';
import {
  appendHistory,
  clearHistory as clearHistoryStore,
  loadHistory,
  removeHistoryEntry,
} from '../services/historyService';
import { loadSettings, resetSettings, saveSettings } from '../services/settingsService';
import {
  startTranslation,
  cacheIdentityFromStatus,
  type TranslationCallbacks,
  type TranslationHandle,
  type TranslationPhase,
} from '../services/translationService';

/* ------------------------------------------------------------------ */
/* 类型                                                                */
/* ------------------------------------------------------------------ */

/** 浮窗几何信息。position 相对视口。 */
export interface PopupGeometry {
  x: number;
  y: number;
  width: number;
  /** null 表示未手动调整过宽高，由内容决定。 */
  height: number | null;
  /** 用户是否手动拖动过（拖动后不再自动定位）。 */
  userPositioned: boolean;
}

/** 一个翻译浮窗。 */
export interface TranslationPopup {
  id: string;
  /** 选段信息。 */
  selection: TextSelection;
  status: RequestStatus;
  phase: TranslationPhase | null;
  /** 流式过程中的实时文本。 */
  streamingText: string;
  result: TranslationResult | null;
  error: AppErrorInfo | null;
  geometry: PopupGeometry;
  fontSize: number;
  /** 服务端缓存命中提示。 */
  serverCached: boolean;
  protectedCount: number;
  /** 正在翻译的请求句柄，用于取消。 */
  handleId: string | null;
}

/** 手动翻译面板状态。 */
export interface ManualPanelState {
  input: string;
  status: RequestStatus;
  phase: TranslationPhase | null;
  streamingText: string;
  result: TranslationResult | null;
  error: AppErrorInfo | null;
}

export interface ToastMessage {
  id: string;
  kind: 'info' | 'success' | 'error';
  message: string;
  createdAt: number;
}

interface AppState {
  /* ---- 设置与主题 ---- */
  settings: AppSettings;
  /** 系统主题（跟随系统时使用）。 */
  systemDark: boolean;
  updateSettings: (patch: Partial<AppSettings>) => void;
  setTheme: (theme: ThemeMode) => void;
  setSystemDark: (dark: boolean) => void;
  resetAllSettings: () => void;

  /* ---- 服务端状态 ---- */
  serverStatus: ServerStatus | null;
  serverOnline: boolean;
  apiKeyStatus: ApiKeyStatus | null;
  refreshServerStatus: () => Promise<void>;
  refreshApiKeyStatus: () => Promise<void>;
  saveApiKeyValue: (
    key: string,
    persist?: boolean,
  ) => Promise<{ ok: boolean; error?: AppErrorInfo }>;
  testApiKey: (key: string | null) => Promise<{ ok: boolean; message: string; error?: AppErrorInfo }>;
  toggleApiKeyPersist: (persist: boolean) => Promise<{ ok: boolean; error?: AppErrorInfo }>;
  removeApiKey: () => Promise<void>;

  /* ---- PDF ---- */
  pdfDoc: PDFDocumentProxy | null;
  pdfInfo: PdfDocumentInfo | null;
  pdfStatus: RequestStatus;
  pdfError: PdfErrorInfo | null;
  pdfNeedsPassword: boolean;
  /** 触发滚动到指定页（由 PdfViewer 消费后清空）。 */
  jumpToPage: number | null;
  setPdfDoc: (doc: PDFDocumentProxy | null, info: PdfDocumentInfo | null) => void;
  setPdfStatus: (status: RequestStatus) => void;
  setPdfError: (error: PdfErrorInfo | null, needsPassword?: boolean) => void;
  requestJumpToPage: (page: number) => void;
  clearJumpRequest: () => void;

  /* ---- 阅读器视图 ---- */
  currentPage: number;
  pageCount: number;
  scale: number;
  fitWidth: boolean;
  fullscreen: boolean;
  setCurrentPage: (page: number) => void;
  setPageCount: (count: number) => void;
  setScale: (scale: number) => void;
  zoomIn: () => void;
  zoomOut: () => void;
  setFitWidth: (fit: boolean) => void;
  setFullscreen: (fullscreen: boolean) => void;

  /* ---- 选中与浮窗 ---- */
  selection: TextSelection | null;
  selectionDismissed: boolean;
  popups: TranslationPopup[];
  activeTab: SidePanelTab;
  setSelection: (selection: TextSelection | null) => void;
  dismissSelection: () => void;
  setActiveTab: (tab: SidePanelTab) => void;

  openPopup: (selection: TextSelection) => string;
  closePopup: (id: string) => void;
  closeAllPopups: () => void;
  updatePopupGeometry: (id: string, geometry: Partial<PopupGeometry>) => void;
  setPopupFontSize: (id: string, fontSize: number) => void;

  translateSelection: (id: string, options?: { bypassCache?: boolean }) => void;
  retryPopup: (id: string) => void;
  cancelPopup: (id: string) => void;

  /* ---- 手动翻译 ---- */
  manual: ManualPanelState;
  setManualInput: (input: string) => void;
  clearManual: () => void;
  translateManual: (options?: { bypassCache?: boolean }) => void;
  cancelManual: () => void;

  /* ---- 历史 ---- */
  history: HistoryEntry[];
  historyQuery: string;
  historyDocFilter: string | null;
  loadHistoryEntries: () => Promise<void>;
  setHistoryQuery: (query: string) => void;
  setHistoryDocFilter: (docKey: string | null) => void;
  deleteHistoryEntry: (id: string) => Promise<void>;
  clearAllHistory: () => Promise<void>;
  /** 把历史记录回填到浮窗（并跳转到对应 PDF 页）。 */
  openHistoryEntry: (entry: HistoryEntry) => void;

  /* ---- 缓存 ---- */
  localCacheEntries: number;
  refreshCacheStats: () => Promise<void>;
  clearCaches: () => Promise<{ local: number; server: number }>;

  /* ---- 提示 ---- */
  toasts: ToastMessage[];
  pushToast: (kind: ToastMessage['kind'], message: string) => void;
  dismissToast: (id: string) => void;
}

/** 正在进行的请求句柄（不放进 store，避免响应式开销）。 */
const activeHandles = new Map<string, TranslationHandle>();

function makeToastId(): string {
  return `t_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
}

/** 计算浮窗初始位置：优先在选段下方，空间不足则上方，并夹在视口内。 */
export function computePopupPosition(
  anchor: TextSelection['anchor'],
  width: number,
  height: number,
  viewport: { width: number; height: number },
  margin = 12,
): { x: number; y: number } {
  const gap = 10;

  let x = anchor.left;
  // 水平夹取
  x = Math.min(Math.max(margin, x), Math.max(margin, viewport.width - width - margin));

  // 默认放下方；下方空间不足且上方更宽敞时放上方
  const spaceBelow = viewport.height - anchor.bottom;
  const spaceAbove = anchor.top;
  let y: number;
  if (spaceBelow >= height + gap + margin || spaceBelow >= spaceAbove) {
    y = anchor.bottom + gap;
  } else {
    y = anchor.top - height - gap;
  }
  y = Math.min(Math.max(margin, y), Math.max(margin, viewport.height - height - margin));

  return { x, y };
}

export const useAppStore = create<AppState>((set, get) => ({
  /* ------------------------------------------------------------------ */
  /* 设置                                                                */
  /* ------------------------------------------------------------------ */
  settings: loadSettings(),
  systemDark:
    typeof window !== 'undefined' && window.matchMedia
      ? window.matchMedia('(prefers-color-scheme: dark)').matches
      : false,

  updateSettings: (patch) => {
    const next = { ...get().settings, ...patch };
    saveSettings(next);
    set({ settings: next });
  },

  setTheme: (theme) => {
    const next = { ...get().settings, theme };
    saveSettings(next);
    set({ settings: next });
  },

  setSystemDark: (dark) => set({ systemDark: dark }),

  resetAllSettings: () => {
    const defaults = resetSettings();
    set({ settings: defaults });
  },

  /* ------------------------------------------------------------------ */
  /* 服务端状态                                                          */
  /* ------------------------------------------------------------------ */
  serverStatus: null,
  serverOnline: false,
  apiKeyStatus: null,

  refreshServerStatus: async () => {
    try {
      const status = await fetchServerStatus();
      set({ serverStatus: status, serverOnline: true });
    } catch {
      set({ serverOnline: false });
    }
  },

  refreshApiKeyStatus: async () => {
    try {
      const status = await fetchApiKeyStatus();
      set({ apiKeyStatus: status, serverOnline: true });
    } catch {
      set({ apiKeyStatus: null, serverOnline: false });
    }
  },

  saveApiKeyValue: async (key, persist = true) => {
    try {
      const status = await saveApiKey(key, persist);
      set({ apiKeyStatus: status });
      if (status.persisted) {
        get().pushToast('success', 'API Key 已加密保存到本机，下次启动会自动读取，无需重新填写。');
      } else if (persist) {
        // 用户勾了「记住」但没能落盘：必须如实告知，否则用户会以为已经保存好了
        get().pushToast(
          'error',
          `API Key 本次可用，但无法加密保存（${status.persist_error || '目标目录不可写'}）。` +
            '重启后需要重新填写；也可以改用 .env 中的 DEEPSEEK_API_KEY。',
        );
      } else {
        get().pushToast('success', 'API Key 已保存（仅本次运行，重启后需重新填写）。');
      }
      await get().refreshServerStatus();
      return { ok: true };
    } catch (error) {
      const info = error as AppErrorInfo;
      set({ apiKeyStatus: null });
      return { ok: false, error: info };
    }
  },

  testApiKey: async (key) => {
    try {
      const result = await verifyApiKey(key);
      return { ok: true, message: result.message };
    } catch (error) {
      const info = error as AppErrorInfo;
      return { ok: false, message: info.message ?? '测试失败。', error: info };
    }
  },

  toggleApiKeyPersist: async (persist) => {
    try {
      const status = await toggleApiKeyPersist(persist);
      set({ apiKeyStatus: status });
      get().pushToast(
        'success',
        persist
          ? '已记住 API Key，下次启动会自动读取。'
          : '已改为仅本次运行，重启后需要重新填写。',
      );
      return { ok: true };
    } catch (error) {
      const info = error as AppErrorInfo;
      return { ok: false, error: info };
    }
  },

  removeApiKey: async () => {
    try {
      const status = await clearApiKey();
      set({ apiKeyStatus: status });
      get().pushToast(
        'info',
        '已清除 API Key（含加密保存的文件）。若 .env 中配置了 DEEPSEEK_API_KEY，仍会继续使用它。',
      );
      await get().refreshServerStatus();
    } catch (error) {
      get().pushToast('error', (error as AppErrorInfo).message ?? '清除失败。');
    }
  },

  /* ------------------------------------------------------------------ */
  /* PDF                                                                 */
  /* ------------------------------------------------------------------ */
  pdfDoc: null,
  pdfInfo: null,
  pdfStatus: 'idle',
  pdfError: null,
  pdfNeedsPassword: false,
  jumpToPage: null,

  setPdfDoc: (doc, info) =>
    set({
      pdfDoc: doc,
      pdfInfo: info,
      pageCount: doc?.numPages ?? 0,
      pdfStatus: doc ? 'success' : 'idle',
      pdfError: null,
      pdfNeedsPassword: false,
      currentPage: 1,
    }),

  setPdfStatus: (status) => set({ pdfStatus: status }),
  setPdfError: (error, needsPassword = false) =>
    set({
      pdfError: error,
      pdfNeedsPassword: needsPassword,
      pdfStatus: error ? 'error' : 'idle',
    }),

  requestJumpToPage: (page) => set({ jumpToPage: page }),
  clearJumpRequest: () => set({ jumpToPage: null }),

  /* ------------------------------------------------------------------ */
  /* 阅读器视图                                                          */
  /* ------------------------------------------------------------------ */
  currentPage: 1,
  pageCount: 0,
  scale: 1.2,
  fitWidth: true,
  fullscreen: false,

  setCurrentPage: (page) => set({ currentPage: Math.max(1, page) }),
  setPageCount: (count) => set({ pageCount: Math.max(0, count) }),
  setScale: (scale) => set({ scale: Math.min(Math.max(scale, 0.25), 5), fitWidth: false }),
  zoomIn: () => set({ scale: Math.min(get().scale + 0.15, 5), fitWidth: false }),
  zoomOut: () => set({ scale: Math.max(get().scale - 0.15, 0.25), fitWidth: false }),
  setFitWidth: (fit) => set({ fitWidth: fit }),
  setFullscreen: (fullscreen) => set({ fullscreen }),

  /* ------------------------------------------------------------------ */
  /* 选中与浮窗                                                          */
  /* ------------------------------------------------------------------ */
  selection: null,
  selectionDismissed: false,
  popups: [],
  activeTab: 'reader',

  setSelection: (selection) => set({ selection, selectionDismissed: false }),
  dismissSelection: () => set({ selection: null, selectionDismissed: true }),
  setActiveTab: (tab) => set({ activeTab: tab }),

  openPopup: (selection) => {
    const id = `pop_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
    const viewport = {
      width: typeof window !== 'undefined' ? window.innerWidth : 1280,
      height: typeof window !== 'undefined' ? window.innerHeight : 800,
    };
    const width = 400;
    const estimatedHeight = 260;
    const { x, y } = computePopupPosition(selection.anchor, width, estimatedHeight, viewport);

    const popup: TranslationPopup = {
      id,
      selection,
      status: 'idle',
      phase: null,
      streamingText: '',
      result: null,
      error: null,
      geometry: { x, y, width, height: null, userPositioned: false },
      fontSize: get().settings.popupFontSize,
      serverCached: false,
      protectedCount: 0,
      handleId: null,
    };

    // 最多同时保留 6 个浮窗，超出时关闭最旧的
    const next = [...get().popups, popup].slice(-6);
    set({ popups: next });
    return id;
  },

  closePopup: (id) => {
    activeHandles.get(id)?.abort();
    activeHandles.delete(id);
    set({ popups: get().popups.filter((popup) => popup.id !== id) });
  },

  closeAllPopups: () => {
    activeHandles.forEach((handle) => handle.abort());
    activeHandles.clear();
    set({ popups: [] });
  },

  updatePopupGeometry: (id, geometry) =>
    set({
      popups: get().popups.map((popup) =>
        popup.id === id ? { ...popup, geometry: { ...popup.geometry, ...geometry } } : popup,
      ),
    }),

  setPopupFontSize: (id, fontSize) => {
    const clamped = Math.min(Math.max(fontSize, 11), 30);
    set({
      popups: get().popups.map((popup) =>
        popup.id === id ? { ...popup, fontSize: clamped } : popup,
      ),
    });
    // 记住用户偏好的字号
    get().updateSettings({ popupFontSize: clamped });
  },

  translateSelection: (id, options = {}) => {
    const popup = get().popups.find((item) => item.id === id);
    if (!popup) return;

    // 取消上一个仍在进行的请求，避免重复提交
    activeHandles.get(id)?.abort();

    const settings = get().settings;
    const { selection } = popup;

    const update = (patch: Partial<TranslationPopup>) =>
      set({
        popups: get().popups.map((item) => (item.id === id ? { ...item, ...patch } : item)),
      });

    update({
      status: 'loading',
      phase: 'checking-cache',
      error: null,
      streamingText: '',
      result: null,
      serverCached: false,
    });

    const callbacks: TranslationCallbacks = {
      onPhase: (phase) => update({ phase }),

      onMeta: (meta) =>
        update({
          serverCached: meta.cached,
          protectedCount: meta.protected_count,
        }),

      onChunk: (_delta, accumulated) => update({ status: 'loading', streamingText: accumulated }),

      onSuccess: (result) => {
        activeHandles.delete(id);
        update({
          status: 'success',
          phase: 'done',
          result,
          streamingText: '',
          error: null,
          protectedCount: result.protectedCount || popup.protectedCount,
        });
        void persistHistory(result, selection);
      },

      onError: (error) => {
        activeHandles.delete(id);
        if (error.code === 'cancelled') {
          update({ status: 'cancelled', phase: null, streamingText: '' });
          return;
        }
        update({ status: 'error', phase: 'error', error, streamingText: '' });
      },
    };

    const handle = startTranslation(
      {
        text: selection.text,
        contextBefore: selection.contextBefore,
        contextAfter: selection.contextAfter,
        docName: selection.docName,
        docKey: selection.docKey,
        pageNumber: selection.pageNumber,
        source: 'pdf',
        cacheIdentity: cacheIdentityFromStatus(get().serverStatus, settings.translationEngine),
        bypassCache: options.bypassCache ?? false,
      },
      settings,
      callbacks,
    );

    activeHandles.set(id, handle);
    update({ handleId: handle.requestId });
  },

  retryPopup: (id) => get().translateSelection(id, { bypassCache: true }),

  cancelPopup: (id) => {
    activeHandles.get(id)?.abort();
    activeHandles.delete(id);
    set({
      popups: get().popups.map((popup) =>
        popup.id === id
          ? { ...popup, status: 'cancelled', phase: null, streamingText: '' }
          : popup,
      ),
    });
  },

  /* ------------------------------------------------------------------ */
  /* 手动翻译                                                            */
  /* ------------------------------------------------------------------ */
  manual: {
    input: '',
    status: 'idle',
    phase: null,
    streamingText: '',
    result: null,
    error: null,
  },

  setManualInput: (input) => set({ manual: { ...get().manual, input } }),

  clearManual: () => {
    activeHandles.get('manual')?.abort();
    activeHandles.delete('manual');
    set({
      manual: {
        input: '',
        status: 'idle',
        phase: null,
        streamingText: '',
        result: null,
        error: null,
      },
    });
  },

  translateManual: (options = {}) => {
    const { manual, settings } = get();
    const text = manual.input.trim();
    if (!text) {
      set({
        manual: {
          ...manual,
          status: 'error',
          error: {
            code: 'empty_text',
            message: '请先输入或粘贴需要翻译的文本。',
            retryable: false,
          },
        },
      });
      return;
    }

    // 取消上一个请求（等同于「重新翻译」时的去重）
    activeHandles.get('manual')?.abort();

    const update = (patch: Partial<ManualPanelState>) =>
      set({ manual: { ...get().manual, ...patch } });

    update({
      status: 'loading',
      phase: 'checking-cache',
      error: null,
      streamingText: '',
      result: null,
    });

    const callbacks: TranslationCallbacks = {
      onPhase: (phase) => update({ phase }),
      onChunk: (_delta, accumulated) => update({ streamingText: accumulated }),
      onSuccess: (result) => {
        activeHandles.delete('manual');
        update({ status: 'success', phase: 'done', result, streamingText: '', error: null });
        void persistHistory(result);
      },
      onError: (error) => {
        activeHandles.delete('manual');
        if (error.code === 'cancelled') {
          update({ status: 'cancelled', phase: null, streamingText: '' });
          return;
        }
        update({ status: 'error', phase: 'error', error, streamingText: '' });
      },
    };

    const handle = startTranslation(
      { text, source: 'manual', bypassCache: options.bypassCache ?? false,
        cacheIdentity: cacheIdentityFromStatus(get().serverStatus, settings.translationEngine) },
      settings,
      callbacks,
    );

    activeHandles.set('manual', handle);
  },

  cancelManual: () => {
    activeHandles.get('manual')?.abort();
    activeHandles.delete('manual');
    set({ manual: { ...get().manual, status: 'cancelled', phase: null, streamingText: '' } });
  },

  /* ------------------------------------------------------------------ */
  /* 历史                                                                */
  /* ------------------------------------------------------------------ */
  history: [],
  historyQuery: '',
  historyDocFilter: null,

  loadHistoryEntries: async () => {
    const entries = await loadHistory();
    set({ history: entries });
  },

  setHistoryQuery: (query) => set({ historyQuery: query }),
  setHistoryDocFilter: (docKey) => set({ historyDocFilter: docKey }),

  deleteHistoryEntry: async (id) => {
    const entries = await removeHistoryEntry(id, get().settings.maxHistoryEntries);
    set({ history: entries });
  },

  clearAllHistory: async () => {
    await clearHistoryStore();
    set({ history: [] });
    get().pushToast('info', '已清空翻译历史。');
  },

  openHistoryEntry: (entry) => {
    // 用历史记录构造一个浮窗，position 放在视口中央偏上
    const viewport = {
      width: typeof window !== 'undefined' ? window.innerWidth : 1280,
      height: typeof window !== 'undefined' ? window.innerHeight : 800,
    };
    const width = 420;
    const selection: TextSelection = {
      text: entry.sourceText,
      rawText: entry.sourceText,
      docName: entry.docName,
      docKey: entry.docKey,
      documentId: entry.documentId,
      selectionKey: entry.selectionKey,
      markRegions: entry.markRegions,
      contextBefore: '',
      contextAfter: '',
      pageNumber: entry.pageNumber ?? 1,
      anchor: {
        top: viewport.height * 0.25,
        bottom: viewport.height * 0.25,
        left: Math.max(24, viewport.width / 2 - width / 2),
        right: viewport.width / 2 + width / 2,
        width,
        height: 0,
      },
    };

    const id = get().openPopup(selection);
    set({
      popups: get().popups.map((popup) =>
        popup.id === id
          ? {
              ...popup,
              status: 'success' as RequestStatus,
              phase: 'done' as TranslationPhase,
              result: {
                translation: entry.translation,
                sourceText: entry.sourceText,
                cached: true,
                model: entry.model ?? '',
                engine: entry.engine,
                fallbackReason: entry.fallbackReason,
                durationMs: entry.durationMs ?? 0,
                usage: {
                  prompt_tokens: 0,
                  completion_tokens: 0,
                  total_tokens: 0,
                  cached_tokens: 0,
                },
                protectedCount: 0,
                charCount: entry.sourceText.length,
                source: 'history',
                docName: entry.docName,
                pageNumber: entry.pageNumber,
                createdAt: entry.createdAt,
              },
            }
          : popup,
      ),
    });

    // 若有页码则跳转到对应页面
    if (entry.pageNumber) {
      get().requestJumpToPage(entry.pageNumber);
      get().setActiveTab('reader');
    }
  },

  /* ------------------------------------------------------------------ */
  /* 缓存                                                                */
  /* ------------------------------------------------------------------ */
  localCacheEntries: 0,

  refreshCacheStats: async () => {
    const stats = await getCacheStats();
    set({ localCacheEntries: stats.entries });
  },

  clearCaches: async () => {
    const local = await clearTranslationCache();
    let server = 0;
    try {
      const result = await clearServerCache();
      server = result.cleared;
    } catch {
      // 后端不可用时只清本地
    }
    set({ localCacheEntries: 0 });
    get().pushToast(
      'success',
      `已清除翻译缓存：本地 ${local} 条，服务端 ${server} 条。`,
    );
    return { local, server };
  },

  /* ------------------------------------------------------------------ */
  /* 提示                                                                */
  /* ------------------------------------------------------------------ */
  toasts: [],

  pushToast: (kind, message) => {
    const toast: ToastMessage = { id: makeToastId(), kind, message, createdAt: Date.now() };
    // 最多显示 3 条
    const next = [...get().toasts, toast].slice(-3);
    set({ toasts: next });
    window.setTimeout(() => {
      set({ toasts: get().toasts.filter((item) => item.id !== toast.id) });
    }, kind === 'error' ? 8000 : 4000);
  },

  dismissToast: (id) => set({ toasts: get().toasts.filter((item) => item.id !== id) }),
}));

/* ------------------------------------------------------------------ */
/* 辅助：写入历史记录                                                  */
/* ------------------------------------------------------------------ */

async function persistHistory(result: TranslationResult, selection?: TextSelection): Promise<void> {
  const state = useAppStore.getState();
  const { maxHistoryEntries } = state.settings;

  const entries = await appendHistory(result, {
    docKey: selection?.docKey,
    documentId: selection?.documentId,
    selectionKey: selection?.selectionKey,
    markRegions: selection?.markRegions,
    maxEntries: maxHistoryEntries,
  });
  useAppStore.setState({ history: entries });
}

/* ------------------------------------------------------------------ */
/* 选择器（避免组件订阅整个 store 导致的重渲染）                        */
/* ------------------------------------------------------------------ */

export const selectEffectiveTheme = (state: AppState): 'light' | 'dark' => {
  if (state.settings.theme === 'system') return state.systemDark ? 'dark' : 'light';
  return state.settings.theme;
};

/** 供调试：查看当前在途请求数量。 */
export function activeRequestCount(): number {
  return activeHandles.size;
}
