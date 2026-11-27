/**
 * 翻译编排层。
 *
 * 把「缓存查询 → 调用后端（流式/非流式）→ 写回缓存 → 产出结果」串起来，
 * 与 React 状态管理解耦：UI 只通过回调接收进度，便于测试与替换。
 *
 * 取消语义：`abort()` 之后，所有迟到的回调都会被忽略。
 */

import type {
  AppErrorInfo,
  AppSettings,
  StreamDonePayload,
  StreamMetaPayload,
  ServerStatus,
  TranslateRequestPayload,
  TranslationResult,
  TranslationSource,
  TranslationEngine,
} from '../types';
import { translate, translateStream } from './apiClient';
import {
  cacheTranslationResult,
  computeCacheKey,
  getCachedTranslation,
  LOCAL_PROMPT_VERSION,
} from './cacheService';
import type { TranslationCacheIdentity } from './cacheService';

/** 本地缓存最大条目数（约等于 2000 段译文）。 */
const LOCAL_CACHE_MAX_ENTRIES = 2000;

export interface TranslationParams {
  text: string;
  contextBefore?: string;
  contextAfter?: string;
  docName?: string;
  docKey?: string;
  pageNumber?: number;
  source: TranslationSource;
  /** 强制忽略缓存（「重新翻译」按钮）。 */
  bypassCache?: boolean;
  cacheIdentity?: TranslationCacheIdentity;
}

/** Unknown/older backends remain usable, but cannot reuse potentially stale results. */
export function cacheIdentityFromStatus(status: ServerStatus | null, engine: TranslationEngine = 'api'): TranslationCacheIdentity | undefined {
  if (status?.prompt_version !== LOCAL_PROMPT_VERSION) return undefined;
  const model = engine === 'local' ? status.local_model : status.model;
  const profile = engine === 'local' ? status.local_profile : status.translation_profile;
  if (!model || !profile) return undefined;
  return { model, promptVersion: status.prompt_version, profile };
}

function matchesIdentity(result: TranslationResult, identity?: TranslationCacheIdentity): boolean {
  return !!identity && result.model === identity.model && result.promptVersion === identity.promptVersion && result.translationProfile === identity.profile;
}

/** 请求生命周期，UI 据此驱动 loading / 流式展示。 */
export type TranslationPhase =
  | 'checking-cache'
  | 'requesting'
  | 'streaming'
  | 'cache-hit'
  | 'done'
  | 'error';

export interface TranslationCallbacks {
  onPhase?: (phase: TranslationPhase) => void;
  /** 流式模式下每次收到增量都会调用。 */
  onChunk?: (delta: string, accumulated: string) => void;
  /** 收到后端 meta（模型、服务端缓存命中、保护数量）。 */
  onMeta?: (meta: StreamMetaPayload) => void;
  onSuccess: (result: TranslationResult) => void;
  onError: (error: AppErrorInfo) => void;
}

export interface TranslationHandle {
  abort: () => void;
  requestId: string;
}

function makeResult(
  partial: Partial<TranslationResult> & { translation: string; sourceText: string },
  params: TranslationParams,
): TranslationResult {
  return {
    cached: false,
    model: '',
    durationMs: 0,
    usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0, cached_tokens: 0 },
    protectedCount: 0,
    charCount: params.text.length,
    source: params.source,
    docName: params.docName,
    pageNumber: params.pageNumber,
    createdAt: Date.now(),
    ...partial,
  };
}

/** 根据设置与参数计算前端缓存键。 */
export function buildLocalCacheKey(
  params: TranslationParams,
  settings: AppSettings,
  model = '',
): string {
  return computeCacheKey({
    text: params.text,
    contextBefore: settings.translationEngine === 'api' && settings.sendContext ? params.contextBefore : '',
    contextAfter: settings.translationEngine === 'api' && settings.sendContext ? params.contextAfter : '',
    docName: params.docName,
    pageNumber: params.pageNumber,
    protectFormulas: settings.protectFormulas,
    model: params.cacheIdentity?.model ?? model,
    promptVersion: params.cacheIdentity?.promptVersion,
    translationProfile: params.cacheIdentity?.profile,
  });
}

/** 构造发给后端的请求体。只在需要时附带上下文，避免无谓 token 消耗。 */
export function buildPayload(
  params: TranslationParams,
  settings: AppSettings,
): TranslateRequestPayload {
  const payload: TranslateRequestPayload = {
    text: params.text,
    source: params.source,
    engine: settings.translationEngine,
    protect_formulas: settings.protectFormulas,
  };
  if (settings.translationEngine === 'api') payload.api_timeout_seconds = settings.requestTimeoutMs / 1000;
  if (settings.translationEngine === 'api' && settings.sendContext) {
    if (params.contextBefore) {
      payload.context_before = params.contextBefore.slice(-settings.contextChars);
    }
    if (params.contextAfter) {
      payload.context_after = params.contextAfter.slice(0, settings.contextChars);
    }
  }
  if (params.docName) payload.doc_name = params.docName;
  if (params.pageNumber != null) payload.page_number = params.pageNumber;
  if (params.bypassCache) payload.bypass_cache = true;
  return payload;
}

/**
 * 发起一次翻译。
 *
 * 流程：查本地缓存 → 命中则直接成功；未命中则按设置选择流式/非流式请求。
 * 返回值是同步的 `TranslationHandle`，因此 UI 可以立即拿到 `abort`。
 */
export function startTranslation(
  params: TranslationParams,
  settings: AppSettings,
  callbacks: TranslationCallbacks,
): TranslationHandle {
  const requestId = `req_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
  let cancelled = false;
  let abortRequest: (() => void) | null = null;

  const isCancelled = () => cancelled;
  const identity = params.cacheIdentity;
  const canCache = settings.enableCache && identity?.promptVersion === LOCAL_PROMPT_VERSION && !!identity.model && !!identity.profile;
  const localKey = canCache ? buildLocalCacheKey(params, settings) : null;

  const run = async () => {
    // ---- 1. 本地缓存 ----
    if (localKey && !params.bypassCache) {
      callbacks.onPhase?.('checking-cache');
      const cached = await getCachedTranslation(localKey, identity);
      if (isCancelled()) return;

      if (cached) {
        callbacks.onPhase?.('cache-hit');
        callbacks.onSuccess(
          makeResult(
            {
              translation: cached.translation,
              sourceText: params.text,
              cached: true,
              model: cached.model,
              engine: settings.translationEngine,
              promptVersion: cached.promptVersion,
              translationProfile: cached.translationProfile,
              protectedCount: cached.protectedCount ?? 0,
              charCount: cached.charCount ?? params.text.length,
            },
            params,
          ),
        );
        return;
      }
    }

    if (isCancelled()) return;

    // ---- 2. 网络请求 ----
    callbacks.onPhase?.('requesting');
    abortRequest = dispatchRequest(params, settings, callbacks, localKey, isCancelled);
  };

  void run();

  return {
    requestId,
    abort: () => {
      cancelled = true;
      abortRequest?.();
    },
  };
}

/** 真正发起网络请求（流式或非流式），返回 abort 函数。 */
function dispatchRequest(
  params: TranslationParams,
  settings: AppSettings,
  callbacks: TranslationCallbacks,
  localKey: string | null,
  isCancelled: () => boolean,
): () => void {
  const payload = buildPayload(params, settings);
  // The backend enforces the API deadline. Allow the CPU model time to finish after fallback.
  const timeoutMs = settings.requestTimeoutMs + 10 * 60_000;

  // ---------- 流式 ----------
  if (settings.useStreaming) {
    let responseMeta: StreamMetaPayload | undefined;
    const handle = translateStream(
      payload,
      {
        onMeta: (meta) => {
          if (isCancelled()) return;
          responseMeta = meta;
          callbacks.onMeta?.(meta);
        },
        onChunk: (delta, accumulated) => {
          if (isCancelled()) return;
          callbacks.onPhase?.('streaming');
          callbacks.onChunk?.(delta, accumulated);
        },
        onDone: (done: StreamDonePayload) => {
          if (isCancelled()) return;
          const result = makeResult(
            {
              translation: done.translation,
              sourceText: params.text,
              cached: responseMeta?.cached ?? false,
              engine: responseMeta?.engine,
              fallbackReason: responseMeta?.fallback_reason,
              model: responseMeta?.model ?? '',
              promptVersion: responseMeta?.prompt_version,
              translationProfile: responseMeta?.translation_profile,
              protectedCount: responseMeta?.protected_count ?? 0,
              charCount: responseMeta?.char_count ?? params.text.length,
              durationMs: done.duration_ms,
              usage: done.usage,
            },
            params,
          );
          if (localKey && matchesIdentity(result, params.cacheIdentity)) {
            void cacheTranslationResult(result, localKey, LOCAL_CACHE_MAX_ENTRIES);
          }
          callbacks.onPhase?.('done');
          callbacks.onSuccess(result);
        },
        onError: (error) => {
          if (isCancelled()) return;
          callbacks.onPhase?.('error');
          callbacks.onError(error);
        },
      },
      { timeoutMs },
    );
    return () => handle.abort();
  }

  // ---------- 非流式 ----------
  const controller = new AbortController();
  void translate(payload, {
    timeoutMs,
    maxRetries: settings.maxRetries,
    signal: controller.signal,
  })
    .then((response) => {
      if (isCancelled()) return;
      const result = makeResult(
        {
          translation: response.translation,
          sourceText: params.text,
          cached: response.cached,
          model: response.model,
          engine: response.engine,
          fallbackReason: response.fallback_reason,
          promptVersion: response.prompt_version,
          translationProfile: response.translation_profile,
          durationMs: response.duration_ms,
          usage: response.usage,
          protectedCount: response.protected_count,
        },
        params,
      );
      if (localKey && matchesIdentity(result, params.cacheIdentity)) {
        void cacheTranslationResult(result, localKey, LOCAL_CACHE_MAX_ENTRIES);
      }
      callbacks.onPhase?.('done');
      callbacks.onSuccess(result);
    })
    .catch((error: unknown) => {
      if (isCancelled()) return;
      callbacks.onPhase?.('error');
      callbacks.onError(normalizeToAppError(error));
    });

  return () => controller.abort();
}

/** 把抛出的错误对象安全转换为 AppErrorInfo。 */
function normalizeToAppError(error: unknown): AppErrorInfo {
  if (
    error &&
    typeof error === 'object' &&
    'code' in error &&
    'message' in error &&
    'retryable' in error
  ) {
    return error as AppErrorInfo;
  }
  return {
    code: 'client_error',
    message: error instanceof Error ? error.message : String(error),
    retryable: false,
  };
}
