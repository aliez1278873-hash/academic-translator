/**
 * 全局类型定义。
 *
 * 这里的类型同时对应后端 Pydantic 模型（backend/app/models/schemas.py），
 * 是前后端之间唯一的契约来源。
 */

/** 统一请求状态机（对应需求「统一请求状态」）。 */
export type RequestStatus = 'idle' | 'loading' | 'success' | 'error' | 'cancelled';

/** 后端错误码（与 backend/app/errors.py 的 ErrorCode 保持一致）。 */
export type ApiErrorCode =
  | 'local_model_unavailable'
  | 'api_key_missing'
  | 'api_key_invalid'
  | 'insufficient_balance'
  | 'invalid_request'
  | 'text_too_long'
  | 'empty_text'
  | 'rate_limited'
  | 'upstream_timeout'
  | 'network_error'
  | 'upstream_error'
  | 'upstream_overloaded'
  | 'token_limit'
  | 'bad_response'
  | 'cancelled'
  | 'internal_error'
  | 'client_timeout'
  | 'client_error';

/** 已归一化的错误对象，任何失败最终都变成这个形状。 */
export interface AppErrorInfo {
  code: ApiErrorCode;
  message: string;
  retryable: boolean;
  requestId?: string;
  status?: number;
}

/** 翻译来源，用于历史记录与浮窗展示。 */
export type TranslationSource = 'pdf' | 'manual' | 'retry' | 'history';

/** 翻译请求体。 */
export type TranslationEngine = 'local' | 'api';

export interface TranslateRequestPayload {
  engine?: TranslationEngine;
  api_timeout_seconds?: number;
  text: string;
  context_before?: string;
  context_after?: string;
  doc_name?: string;
  page_number?: number;
  source?: TranslationSource;
  extra_instruction?: string;
  bypass_cache?: boolean;
  protect_formulas?: boolean;
}

export interface TranslationUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cached_tokens: number;
}

/** 非流式翻译响应。 */
export interface TranslateResponse {
  engine?: TranslationEngine;
  fallback_reason?: string;
  translation: string;
  cached: boolean;
  model: string;
  prompt_version: string;
  translation_profile?: string;
  duration_ms: number;
  usage: TranslationUsage;
  protected_count: number;
  char_count: number;
}

/** 一次翻译的完整结果（浮窗与手动面板共用）。 */
export interface TranslationResult {
  engine?: TranslationEngine;
  fallbackReason?: string;
  /** 译文（已还原公式与代码）。 */
  translation: string;
  /** 原文。 */
  sourceText: string;
  cached: boolean;
  model: string;
  promptVersion?: string;
  translationProfile?: string;
  durationMs: number;
  usage: TranslationUsage;
  protectedCount: number;
  charCount: number;
  source: TranslationSource;
  docName?: string;
  pageNumber?: number;
  createdAt: number;
}

/** SSE 事件类型。 */
export type StreamEventName = 'meta' | 'chunk' | 'done' | 'error';

export interface StreamMetaPayload {
  engine?: TranslationEngine;
  fallback_reason?: string;
  model: string;
  prompt_version: string;
  translation_profile?: string;
  cached: boolean;
  protected_count: number;
  char_count: number;
}

export interface StreamChunkPayload {
  text: string;
}

export interface StreamDonePayload {
  translation: string;
  duration_ms: number;
  usage: TranslationUsage;
}

export interface StreamErrorPayload {
  code: ApiErrorCode;
  message: string;
  retryable: boolean;
}

/** 流式回调集合。 */
export interface StreamHandlers {
  onMeta?: (meta: StreamMetaPayload) => void;
  onChunk?: (text: string, accumulated: string) => void;
  onDone?: (done: StreamDonePayload) => void;
  onError?: (error: AppErrorInfo) => void;
}

/** 设置页 / 状态栏使用的 API Key 状态。 */
export interface ApiKeyStatus {
  configured: boolean;
  masked: string;
  /** env=环境变量；saved=已加密保存到磁盘（重启后可用）；runtime=仅本次运行 */
  source: 'runtime' | 'env' | 'saved' | 'none';
  model: string;
  base_url: string;
  thinking: boolean;
  env_var_available: boolean;
  /** 是否已加密保存到磁盘 */
  persisted: boolean;
  /** 加密持久化能力是否可用（缺少 cryptography 依赖时为 false） */
  persist_available: boolean;
  /** 持久化不可用时的中文原因 */
  persist_error: string;
  /** 保存时间（Unix 时间戳） */
  saved_at: number | null;
}

export interface ApiKeyVerifyResult {
  valid: boolean;
  message: string;
  model: string;
  checked_via: string;
  duration_ms: number;
}

export interface LimitsInfo {
  max_selected_chars: number;
  max_text_chars: number;
  max_context_chars: number;
  rate_limit_per_minute: number;
  max_output_tokens: number;
}

export interface ServerCacheStats {
  entries: number;
  max_entries: number;
  ttl_seconds: number;
  hits: number;
  misses: number;
  evictions: number;
}

export interface ServerStatus {
  local_model?: string;
  local_profile?: string;
  local_available?: boolean;
  status: string;
  version: string;
  api_key_configured: boolean;
  api_key_source: string;
  model: string;
  prompt_version?: string;
  translation_profile?: string;
  base_url: string;
  thinking: boolean;
  limits: LimitsInfo;
  cache: ServerCacheStats;
}

export interface HealthResponse {
  status: string;
  version: string;
}

/* ------------------------------------------------------------------ */
/* PDF 相关                                                            */
/* ------------------------------------------------------------------ */

export type LoadState = 'idle' | 'loading' | 'ready' | 'error';

export type PdfErrorKind =
  | 'invalid_pdf'
  | 'password_required'
  | 'no_text_layer'
  | 'load_failed'
  | 'unknown';

export interface PdfErrorInfo {
  kind: PdfErrorKind;
  message: string;
  hint?: string;
}

/** 已导入的文档元信息。 */
export interface PdfDocumentInfo {
  documentId: string;
  name: string;
  size: number;
  pageCount: number;
  /** 全文是否几乎没有可选文本（疑似扫描版）。 */
  likelyScanned: boolean;
}

/** 用户在 PDF 上的选区。 */
export interface PassageLocation {
  /** First and last selected character offsets in the PDF page text layers. */
  selectionKey?: string;
  markRegions?: MarkRegion[];
}

export interface TextSelection extends PassageLocation {
  documentId?: string;
  docName?: string;
  docKey?: string;
  /** 清理后的选中文本。 */
  text: string;
  /** 原始选中文本（未清理）。 */
  rawText: string;
  /** 选段前后的上下文。 */
  contextBefore: string;
  contextAfter: string;
  /** 所在页码（1 起）。 */
  pageNumber: number;
  /** 选区在视口中的位置，用于定位浮窗。 */
  anchor: SelectionAnchor;
}

export interface MarkRegion {
  pageNumber: number;
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface SelectionAnchor {
  /** 选区首行的视口坐标。 */
  top: number;
  bottom: number;
  left: number;
  right: number;
  width: number;
  height: number;
}

/* ------------------------------------------------------------------ */
/* 历史记录                                                            */
/* ------------------------------------------------------------------ */

// All versions so far translate to simplified Chinese.
export const TARGET_LANGUAGE = 'zh-CN';

export interface HistoryEntry extends PassageLocation {
  targetLanguage?: string;
  documentId?: string;
  engine?: TranslationEngine;
  fallbackReason?: string;
  id: string;
  sourceText: string;
  translation: string;
  createdAt: number;
  source: TranslationSource;
  docName?: string;
  docKey?: string;
  pageNumber?: number;
  model?: string;
  cached?: boolean;
  durationMs?: number;
}

/* ------------------------------------------------------------------ */
/* 应用设置                                                            */
/* ------------------------------------------------------------------ */

export type ThemeMode = 'light' | 'dark' | 'system';

export interface AppSettings {
  exportExcerptTranslations: boolean;
  translationEngine: TranslationEngine;
  theme: ThemeMode;
  /** 选中文本后是否自动翻译（默认关闭，避免误触与费用浪费）。 */
  autoTranslateOnSelect: boolean;
  /** 是否启用公式/代码占位符保护。 */
  protectFormulas: boolean;
  /** 是否把选段前后上下文随请求发送。 */
  sendContext: boolean;
  /** 上下文长度（字符，单侧）。 */
  contextChars: number;
  /** 浮窗字号（px）。 */
  popupFontSize: number;
  /** 手动翻译面板字号（px）。 */
  panelFontSize: number;
  /** 是否启用本地翻译缓存。 */
  enableCache: boolean;
  /** 是否优先使用流式输出。 */
  useStreaming: boolean;
  /** 请求超时（毫秒）。 */
  requestTimeoutMs: number;
  /** 最大重试次数。 */
  maxRetries: number;
  /** 历史记录条数上限。 */
  maxHistoryEntries: number;
}

export const DEFAULT_SETTINGS: AppSettings = {
  exportExcerptTranslations: true,
  translationEngine: 'local',
  theme: 'system',
  autoTranslateOnSelect: false,
  protectFormulas: true,
  sendContext: true,
  contextChars: 400,
  popupFontSize: 14,
  panelFontSize: 15,
  enableCache: true,
  useStreaming: true,
  requestTimeoutMs: 90_000,
  maxRetries: 2,
  maxHistoryEntries: 300,
};

/** 左侧面板标签。 */
export type SidePanelTab = 'reader' | 'translate' | 'history';
