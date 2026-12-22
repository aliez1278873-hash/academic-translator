import { test, assert, assertEqual, run } from './runner.ts';
import type { TranslationParams } from '../src/services/translationService.ts';
import type { TranslationResult } from '../src/types/index.ts';

// Mock storage and HTTP boundaries; exercise the real cache/translation/SSE chain.
const storage = new Map<string, unknown>();
let reads = 0;
const globals = globalThis as Record<string, unknown>;
globals.window = { setTimeout, clearTimeout };
function request(result: unknown) {
  const req: { result: unknown; onsuccess?: () => void } = { result };
  queueMicrotask(() => req.onsuccess?.());
  return req;
}
globals.indexedDB = { open() { return request({
  createObjectStore() {},
  transaction() {
    const tx: { oncomplete?: () => void; objectStore?: () => unknown } = {};
    const complete = () => queueMicrotask(() => tx.oncomplete?.());
    tx.objectStore = () => ({ transaction: tx,
      get(key: string) { reads++; return request(structuredClone(storage.get(key))); },
      put(value: unknown, key: string) { storage.set(key, structuredClone(value)); complete(); },
      delete(key: string) { storage.delete(key); complete(); },
    });
    return tx;
  },
}); } };

const service = await import('../src/services/translationService.ts');
const { LOCAL_PROMPT_VERSION } = await import('../src/services/cacheService.ts');
const { DEFAULT_SETTINGS } = await import('../src/types/index.ts');
const settings = { ...DEFAULT_SETTINGS, translationEngine: 'api' as const, enableCache: true, useStreaming: true, maxRetries: 0 };
const identity = { model: 'model-a', promptVersion: LOCAL_PROMPT_VERSION, profile: 'profile-a' };
let returnedIdentity = identity;
let requests: Array<Record<string, unknown>> = [];
let responseCached = false;
let simulateFallback = false;
let simulateTruncation = false;
function reset() { simulateFallback = false; simulateTruncation = false; storage.clear(); requests = []; reads = 0; returnedIdentity = identity; responseCached = false; }
globals.fetch = async (url: string, options: { body: string }) => {
  requests.push(JSON.parse(options.body));
  const meta = { engine: simulateFallback ? 'local' : 'api', fallback_reason: simulateFallback ? 'network_error' : '', model: returnedIdentity.model, prompt_version: returnedIdentity.promptVersion,
    translation_profile: returnedIdentity.profile, cached: responseCached, protected_count: 2, char_count: 17 };
  if (simulateTruncation) {
    const error = { code: 'token_limit', message: '译文达到模型输出上限，结果未完成。', retryable: false };
    if (!url.endsWith('/stream')) return Response.json(error, { status: 413 });
    return new Response(`event: meta\ndata: ${JSON.stringify(meta)}\n\nevent: chunk\ndata: {"text":"未完成"}\n\nevent: error\ndata: ${JSON.stringify(error)}\n\n`,
      { headers: { 'Content-Type': 'text/event-stream' } });
  }
  if (!url.endsWith('/stream')) return new Response(JSON.stringify({ ...meta,
    translation: '图 3：注意力机制示例。', duration_ms: 11,
    usage: { prompt_tokens: 5, completion_tokens: 6, total_tokens: 11, cached_tokens: 0 },
  }), { headers: { 'Content-Type': 'application/json' } });
  const partial = simulateFallback ? [['meta', { ...meta, engine: 'api', fallback_reason: '' }], ['chunk', { text: '未完成' }]] : [];
  const body = [...partial, ['meta', meta], ['chunk', { text: '图 3：注意力机制示例。' }],
    ['done', { translation: '图 3：注意力机制示例。', duration_ms: 11,
      usage: { prompt_tokens: 5, completion_tokens: 6, total_tokens: 11, cached_tokens: 0 } }],
  ].map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join('');
  return new Response(body, { headers: { 'Content-Type': 'text/event-stream' } });
};
async function translate(extra: Record<string, unknown> = {}, useStreaming = true) {
  const result = await new Promise<TranslationResult>((resolve, reject) => {
    service.startTranslation({ text: 'Figure 3: example', source: 'pdf', cacheIdentity: identity, ...extra } as TranslationParams,
      { ...settings, useStreaming }, { onSuccess: resolve, onError: reject });
  });
  await new Promise((resolve) => setTimeout(resolve, 0)); // UI writes asynchronously.
  return result;
}

test('流式 meta 的模型、缓存标记与保护数量进入结果', async () => {
  reset(); responseCached = true;
  const result = await translate();
  assertEqual(result.model, identity.model); assertEqual(result.cached, true);
  assertEqual(result.protectedCount, 2); assertEqual(result.charCount, 17);
});
test('同一完整服务身份可以复用本地缓存', async () => {
  reset(); await translate(); const result = await translate();
  assertEqual(requests.length, 1); assertEqual(result.cached, true); assertEqual(result.model, identity.model);
});
test('实际请求按模型与质量配置隔离缓存', async () => {
  reset(); await translate();
  returnedIdentity = { ...identity, model: 'model-b', profile: 'profile-b' };
  await translate({ cacheIdentity: returnedIdentity });
  assertEqual(requests.length, 2, '模型变化必须重新请求');
  returnedIdentity = { ...identity, profile: 'different-temperature' };
  await translate({ cacheIdentity: returnedIdentity });
  assertEqual(requests.length, 3, '同模型质量参数变化也必须重新请求');
});
test('缺少服务身份时不读取也不写入本地缓存', async () => {
  reset(); await translate({ cacheIdentity: undefined }); await translate({ cacheIdentity: undefined });
  assertEqual(requests.length, 2); assertEqual(reads, 0); assertEqual(storage.size, 0);
});
test('状态身份与实际流式身份不一致时不写缓存', async () => {
  reset(); returnedIdentity = { ...identity, profile: 'new-backend' };
  await translate(); await translate(); assertEqual(requests.length, 2); assertEqual(storage.size, 0);
});
test('重新翻译跳过本地缓存并发送 bypass_cache', async () => {
  reset(); await translate(); await translate({ bypassCache: true });
  assertEqual(requests.length, 2); assertEqual(requests[1].bypass_cache, true);
});
test('新版不会复用上一版本的缓存条目', async () => {
  reset();
  const key = service.buildLocalCacheKey({ text: 'Figure 3: example', source: 'pdf', cacheIdentity: identity } as TranslationParams, settings);
  const old = { [key]: { translation: '1: 旧错译', model: identity.model, promptVersion: 'academic-v2', createdAt: Date.now() } };
  storage.set('academic-translator-cache-v1', old); storage.set('academic-translator-cache-v2', old);
  const result = await translate(); assertEqual(requests.length, 1); assert(result.translation !== '1: 旧错译');
});
test('两种模式收到 token_limit 都走错误回调且下次重新发请求', async () => {
  for (const useStreaming of [true, false]) {
    reset();
    simulateTruncation = true;
    for (let attempt = 0; attempt < 2; attempt++) {
      const error = await translate({}, useStreaming).then(
        () => { throw new Error('半段译文不能成功'); },
        (failure: { code: string }) => failure,
      );
      assertEqual(error.code, 'token_limit');
    }
    assertEqual(requests.length, 2);
    assertEqual(storage.size, 0);
  }
});
test('建立缓存身份需要明确的新版本与质量配置', () => {
  assertEqual(service.cacheIdentityFromStatus(null), undefined);
  assertEqual(service.cacheIdentityFromStatus({ model: identity.model, prompt_version: 'academic-v2' } as never), undefined);
  assertEqual(service.cacheIdentityFromStatus({ model: identity.model, prompt_version: 'academic-v1', translation_profile: 'old' } as never), undefined);
  assertEqual(service.cacheIdentityFromStatus({ model: identity.model, prompt_version: identity.promptVersion, translation_profile: identity.profile } as never), identity);
});
test('非流式请求采用相同身份隔离与结果元数据', async () => {
  reset();
  const first = await translate({}, false);
  assertEqual(first.model, identity.model); assertEqual(first.protectedCount, 2);
  assertEqual((await translate({}, false)).cached, true); assertEqual(requests.length, 1);
  returnedIdentity = { ...identity, profile: 'changed-quality' };
  await translate({ cacheIdentity: returnedIdentity }, false);
  assertEqual(requests.length, 2);
});
test('非流式响应缺少可靠身份时不缓存', async () => {
  reset(); returnedIdentity = { ...identity, profile: '' };
  await translate({}, false); await translate({}, false);
  assertEqual(requests.length, 2); assertEqual(storage.size, 0);
});
test('API 流中断会替换草稿、切换来源，并且不污染 API 缓存', async () => {
  reset(); simulateFallback = true;
  returnedIdentity = { ...identity, model: 'local-model', profile: 'local-model-v1' };
  const drafts: string[] = [];
  const result = await new Promise<TranslationResult>((resolve, reject) => {
    service.startTranslation({ text: 'Figure 3: example', source: 'pdf', cacheIdentity: identity }, settings, {
      onChunk: (_chunk, accumulated) => drafts.push(accumulated), onSuccess: resolve, onError: reject,
    });
  });
  assertEqual(drafts, ['未完成', '', '图 3：注意力机制示例。']);
  assertEqual(result.engine, 'local');
  assertEqual(result.fallbackReason, 'network_error');
  assertEqual(requests[0].engine, 'api');
  assertEqual(storage.size, 0);
  assertEqual(service.cacheIdentityFromStatus({ prompt_version: LOCAL_PROMPT_VERSION, local_model: returnedIdentity.model,
    local_profile: returnedIdentity.profile } as never, 'local'), returnedIdentity);
});
await run();
