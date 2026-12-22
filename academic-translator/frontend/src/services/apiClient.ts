/**
 * 统一 HTTP 客户端。
 *
 * 负责：
 * - 超时控制（AbortController + 明确的 abort reason）
 * - 有限次数重试（默认最多 2 次，仅对可重试错误）
 * - 请求去重（相同 key 的在途请求复用同一个 Promise）
 * - 把一切失败归一化为 `AppErrorInfo`（中文提示，绝不抛裸异常）
 *
 * 注意：前端**不持有任何 API Key**，这里只与本项目后端通信。
 */

import type {
  StreamMetaPayload,
  ApiErrorCode,
  ApiKeyStatus,
  ApiKeyVerifyResult,
  AppErrorInfo,
  HealthResponse,
  ServerStatus,
  StreamHandlers,
  TranslateRequestPayload,
  TranslateResponse,
} from '../types';

/**
 * 读取 Vite 注入的环境变量。
 *
 * `import.meta.env` 由 Vite 提供；在 Node 中直接跑源码（例如单元测试）时它是
 * undefined，这里做容错，保证模块在任何环境下都能被安全导入。
 */
function readEnv(name: string, fallback: string): string {
  const env = (import.meta as { env?: Record<string, string | undefined> }).env;
  const value = env?.[name];
  return value && value.length > 0 ? value : fallback;
}

/** 后端地址：默认走 Vite 代理的相对路径；可用 VITE_API_BASE_URL 覆盖。 */
const API_BASE = readEnv('VITE_API_BASE_URL', '/api').replace(/\/$/, '');

const DEFAULT_TIMEOUT = 90_000;
const DEFAULT_MAX_RETRIES = 2;
const RETRY_BASE_DELAY = 600;

/** abort reason：用于区分「用户取消」与「超时中止」。 */
const REASON_TIMEOUT = 'timeout';
const REASON_USER = 'user';

/** 组装统一错误体。 */
function makeError(
  code: ApiErrorCode,
  message: string,
  retryable: boolean,
  extra: Partial<AppErrorInfo> = {},
): AppErrorInfo {
  return { code, message, retryable, ...extra };
}

/** 判断某个值是否已经是归一化后的错误对象。 */
function isAppErrorInfo(value: unknown): value is AppErrorInfo {
  return (
    typeof value === 'object' &&
    value !== null &&
    'code' in value &&
    'message' in value &&
    'retryable' in value
  );
}

/** 把任意异常归一化为用户可读的错误对象。 */
export function normalizeError(error: unknown): AppErrorInfo {
  if (isAppErrorInfo(error)) return error;

  if (error instanceof DOMException && error.name === 'AbortError') {
    return makeError('cancelled', '请求已取消。', false);
  }
  if (error instanceof TypeError) {
    return makeError(
      'network_error',
      '无法连接到本地后端服务。请确认后端已在 8000 端口启动。',
      true,
    );
  }
  const message = error instanceof Error ? error.message : String(error);
  return makeError('client_error', `请求失败：${message}`, false);
}

/** 把超时中止转换为明确的超时错误。 */
function timeoutError(timeoutMs: number): AppErrorInfo {
  return makeError(
    'client_timeout',
    `请求超过 ${Math.round(timeoutMs / 1000)} 秒仍未完成，已自动中止。可以重试或缩短文本。`,
    true,
  );
}

interface RequestOptions {
  timeoutMs?: number;
  maxRetries?: number;
  signal?: AbortSignal;
}

/** 在途请求去重表：相同 key 的并发请求共享同一个 Promise。 */
const inflight = new Map<string, Promise<unknown>>();

/** 可取消的延时。 */
export function waitForRequest(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(makeError('cancelled', '请求已取消。', false));
      return;
    }
    const onAbort = () => {
      window.clearTimeout(timer);
      reject(makeError('cancelled', '请求已取消。', false));
    };
    const timer = window.setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

/** 单次尝试的结果：要么成功，要么给出归一化错误。 */
async function attemptOnce(
  path: string,
  init: RequestInit,
  timeoutMs: number,
  externalSignal: AbortSignal | undefined,
): Promise<{ ok: true; data: unknown } | { ok: false; error: AppErrorInfo }> {
  const controller = new AbortController();
  const abortWith = (reason: string) => {
    if (!controller.signal.aborted) controller.abort(reason);
  };

  const onExternalAbort = () => abortWith(REASON_USER);
  if (externalSignal) {
    if (externalSignal.aborted) return { ok: false, error: makeError('cancelled', '请求已取消。', false) };
    externalSignal.addEventListener('abort', onExternalAbort, { once: true });
  }

  const timer = window.setTimeout(() => abortWith(REASON_TIMEOUT), timeoutMs);

  try {
    const response = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: controller.signal,
      headers: {
        Accept: 'application/json',
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...(init.headers ?? {}),
      },
    });

    if (response.ok) {
      return { ok: true, data: (await response.json()) as unknown };
    }

    // 后端统一错误体
    const body: unknown = await response.json().catch(() => null);
    if (isAppErrorInfo(body)) {
      return {
        ok: false,
        error: {
          ...body,
          retryable: Boolean(body.retryable),
          requestId: (body as { request_id?: string }).request_id,
          status: response.status,
        },
      };
    }
    return {
      ok: false,
      error: makeError(
        'client_error',
        `后端返回了未预期的响应（HTTP ${response.status}）。`,
        response.status >= 500,
        { status: response.status },
      ),
    };
  } catch (error) {
    const normalized = normalizeError(error);
    if (normalized.code === 'cancelled') {
      // 关键：区分「用户主动取消」与「超时中止」
      const reason = controller.signal.reason;
      if (reason === REASON_TIMEOUT) {
        return { ok: false, error: timeoutError(timeoutMs) };
      }
      return { ok: false, error: makeError('cancelled', '请求已取消。', false) };
    }
    return { ok: false, error: normalized };
  } finally {
    window.clearTimeout(timer);
    externalSignal?.removeEventListener('abort', onExternalAbort);
  }
}

/**
 * 带超时 + 重试 + 去重的 JSON 请求。
 *
 * @param dedupeKey 相同 key 的并发请求会共享同一个网络请求；传 null 表示不去重。
 */
async function requestJson<T>(
  path: string,
  init: RequestInit,
  dedupeKey: string | null,
  options: RequestOptions = {},
): Promise<T> {
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT;
  const maxRetries = options.maxRetries ?? DEFAULT_MAX_RETRIES;

  if (dedupeKey) {
    const existing = inflight.get(dedupeKey);
    if (existing) return existing as Promise<T>;
  }

  const run = async (): Promise<T> => {
    let lastError: AppErrorInfo = makeError('client_error', '请求失败。', false);

    for (let attempt = 0; attempt <= maxRetries; attempt += 1) {
      const result = await attemptOnce(path, init, timeoutMs, options.signal);

      if (result.ok) return result.data as T;

      lastError = result.error;

      // 取消 / 不可重试 / 已达上限 → 立即失败
      if (lastError.code === 'cancelled') throw lastError;
      if (!lastError.retryable || attempt === maxRetries) throw lastError;

      await waitForRequest(RETRY_BASE_DELAY * 2 ** attempt, options.signal ?? new AbortController().signal);
    }

    throw lastError;
  };

  const promise = (dedupeKey ? run().finally(() => inflight.delete(dedupeKey)) : run());
  if (dedupeKey) inflight.set(dedupeKey, promise);
  return promise;
}

/* ------------------------------------------------------------------ */
/* 具体接口                                                            */
/* ------------------------------------------------------------------ */

/** 去重 key：同样的原文 + 上下文只发一次请求。 */
export function buildRequestKey(payload: TranslateRequestPayload): string {
  return JSON.stringify([
    payload.engine ?? 'api',
    payload.text,
    payload.context_before ?? '',
    payload.context_after ?? '',
    payload.doc_name ?? '',
    payload.page_number ?? '',
    payload.extra_instruction ?? '',
    payload.bypass_cache ?? false,
    payload.protect_formulas ?? true,
  ]);
}

export async function translate(
  payload: TranslateRequestPayload,
  options: RequestOptions = {},
): Promise<TranslateResponse> {
  return requestJson<TranslateResponse>(
    '/translate',
    { method: 'POST', body: JSON.stringify(payload) },
    `translate:${buildRequestKey(payload)}`,
    options,
  );
}

export function translateLayoutBlock(payload: TranslateRequestPayload, options: RequestOptions) {
  return requestJson<TranslateResponse & { parts: Array<number | string> }>(
    '/translate/layout-block', { method: 'POST', body: JSON.stringify(payload) }, null, options,
  );
}

/** 解析单个 SSE 事件块。 */
export function parseSseEvent(raw: string): { event: string; data: unknown } | null {
  let event = 'message';
  const dataLines: string[] = [];
  for (const line of raw.split('\n')) {
    if (line.startsWith('event:')) {
      event = line.slice(6).trim();
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trim());
    }
  }
  if (dataLines.length === 0) return null;
  try {
    return { event, data: JSON.parse(dataLines.join('\n')) as unknown };
  } catch {
    return null;
  }
}

export interface StreamHandle {
  abort: () => void;
  done: Promise<void>;
}

/**
 * 流式翻译（SSE）。
 *
 * 错误一律通过 `handlers.onError` 回调，不向外抛出，便于 UI 统一处理。
 * `timeoutMs` 是**空闲超时**：每收到一段数据都会重置计时，避免长文本被误杀。
 */
export function translateStream(
  payload: TranslateRequestPayload,
  handlers: StreamHandlers,
  options: { signal?: AbortSignal; timeoutMs?: number } = {},
): StreamHandle {
  const controller = new AbortController();
  const idleTimeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT;
  let abortedBy: 'user' | 'timeout' | null = null;

  const abort = (reason: 'user' | 'timeout') => {
    if (controller.signal.aborted) return;
    abortedBy = reason;
    controller.abort(reason);
  };

  if (options.signal) {
    if (options.signal.aborted) abort('user');
    else options.signal.addEventListener('abort', () => abort('user'), { once: true });
  }

  let timer = window.setTimeout(() => abort('timeout'), idleTimeoutMs);
  const resetTimer = () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => abort('timeout'), idleTimeoutMs);
  };

  const done = (async () => {
    let sawTerminalEvent = false;
    try {
      const response = await fetch(`${API_BASE}/translate/stream`, {
        method: 'POST',
        headers: { Accept: 'text/event-stream', 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: controller.signal,
      });

      if (!response.ok) {
        const body: unknown = await response.json().catch(() => null);
        if (isAppErrorInfo(body)) {
          handlers.onError?.(body);
        } else {
          handlers.onError?.(
            makeError('client_error', `后端返回 HTTP ${response.status}。`, response.status >= 500),
          );
        }
        return;
      }
      if (!response.body) {
        handlers.onError?.(makeError('bad_response', '流式响应为空。', true));
        return;
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buffer = '';
      let accumulated = '';

      for (;;) {
        const { done: streamDone, value } = await reader.read();
        if (streamDone) break;
        resetTimer();
        buffer += decoder.decode(value, { stream: true });

        let boundary = buffer.indexOf('\n\n');
        while (boundary !== -1) {
          const parsed = parseSseEvent(buffer.slice(0, boundary));
          buffer = buffer.slice(boundary + 2);
          if (parsed) {
            if (parsed.event === 'meta') {
              const meta = parsed.data as StreamMetaPayload;
              if (meta.fallback_reason) {
                accumulated = '';
                handlers.onChunk?.('', '');
              }
              handlers.onMeta?.(meta);
            } else if (parsed.event === 'chunk') {
              const text = String((parsed.data as { text?: string }).text ?? '');
              accumulated += text;
              handlers.onChunk?.(text, accumulated);
            } else if (parsed.event === 'done') {
              sawTerminalEvent = true;
              handlers.onDone?.(parsed.data as never);
            } else if (parsed.event === 'error') {
              sawTerminalEvent = true;
              handlers.onError?.(parsed.data as never);
            }
          }
          boundary = buffer.indexOf('\n\n');
        }
      }

      if (!sawTerminalEvent) {
        handlers.onError?.(makeError('bad_response', '翻译流意外中断，请重试。', true));
      }
    } catch (error) {
      const normalized = normalizeError(error);
      if (normalized.code === 'cancelled') {
        handlers.onError?.(
          abortedBy === 'timeout'
            ? timeoutError(idleTimeoutMs)
            : makeError('cancelled', '请求已取消。', false),
        );
      } else {
        handlers.onError?.(normalized);
      }
    } finally {
      window.clearTimeout(timer);
    }
  })();

  return { abort: () => abort('user'), done };
}

/* ------------------------------------------------------------------ */
/* 设置 / 状态 / 缓存                                                  */
/* ------------------------------------------------------------------ */

export async function fetchStatus(options: RequestOptions = {}): Promise<ServerStatus> {
  return requestJson<ServerStatus>('/status', { method: 'GET' }, null, {
    maxRetries: 1,
    ...options,
  });
}

export async function fetchHealth(options: RequestOptions = {}): Promise<HealthResponse> {
  return requestJson<HealthResponse>('/health', { method: 'GET' }, null, {
    maxRetries: 1,
    ...options,
  });
}

export async function fetchApiKeyStatus(options: RequestOptions = {}): Promise<ApiKeyStatus> {
  return requestJson<ApiKeyStatus>('/settings/api-key', { method: 'GET' }, null, {
    maxRetries: 1,
    ...options,
  });
}

export async function saveApiKey(
  apiKey: string,
  persist = true,
  options: RequestOptions = {},
): Promise<ApiKeyStatus> {
  return requestJson<ApiKeyStatus>(
    '/settings/api-key',
    { method: 'PUT', body: JSON.stringify({ api_key: apiKey, persist }) },
    null,
    { maxRetries: 0, ...options },
  );
}

/** 在「加密保存到磁盘」与「仅本次运行」之间切换当前 Key。 */
export async function toggleApiKeyPersist(
  persist: boolean,
  options: RequestOptions = {},
): Promise<ApiKeyStatus> {
  return requestJson<ApiKeyStatus>(
    `/settings/api-key/persist?persist=${persist ? 'true' : 'false'}`,
    { method: 'POST' },
    null,
    { maxRetries: 0, ...options },
  );
}

export async function clearApiKey(options: RequestOptions = {}): Promise<ApiKeyStatus> {
  return requestJson<ApiKeyStatus>('/settings/api-key', { method: 'DELETE' }, null, {
    maxRetries: 0,
    ...options,
  });
}

export async function verifyApiKey(
  apiKey: string | null,
  options: RequestOptions = {},
): Promise<ApiKeyVerifyResult> {
  return requestJson<ApiKeyVerifyResult>(
    '/settings/api-key/verify',
    { method: 'POST', body: JSON.stringify(apiKey ? { api_key: apiKey } : {}) },
    null,
    // 校验不重试：避免连续失败触发上游风控
    { maxRetries: 0, timeoutMs: 20_000, ...options },
  );
}

export async function clearServerCache(
  options: RequestOptions = {},
): Promise<{ cleared: number; remaining: number }> {
  return requestJson<{ cleared: number; remaining: number }>(
    '/cache',
    { method: 'DELETE' },
    null,
    { maxRetries: 0, ...options },
  );
}

/** 供测试与调试：清空在途请求表。 */
export function __resetInflight(): void {
  inflight.clear();
}
