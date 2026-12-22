/**
 * 前端本地翻译缓存（IndexedDB）。
 *
 * 键：hash(原文 + 上下文 + 文档 + 页码 + Prompt 版本 + 模型 + 保护开关)
 * 值：译文 + 元信息
 *
 * 为什么用 IndexedDB 而不是 localStorage：需求明确要求「对于大量内容，优先使用
 * IndexedDB」。localStorage 有 5MB 上限且只能存字符串，缓存几十篇论文的段落后
 * 很容易超限。
 */

import { clear, createStore, del, get, promisifyRequest, set } from 'idb-keyval';
import type { TranslationResult } from '../types';
import { hashString } from '../utils';

/** 与后端 PROMPT_VERSION 保持一致；后端变更版本后前端缓存也应失效。 */
export const LOCAL_PROMPT_VERSION = 'academic-v3';

const STORE_KEY = 'academic-translator-cache-v2';
const LEGACY_STORE_KEY = 'academic-translator-cache-v1';
const LEGACY_PAGE_READING_DB = 'academic-reader-excerpt-translations';
export const layoutCache=createStore('academic-reader-page-translations','blocks');
const layoutCount=()=>layoutCache('readonly',s=>promisifyRequest(s.count())).catch(()=>0);

/** Only non-secret server metadata participates in the cache identity. */
export interface TranslationCacheIdentity {
  model: string;
  promptVersion: string;
  profile: string;
}

export interface CachedTranslation {
  translation: string;
  model: string;
  createdAt: number;
  promptVersion: string;
  translationProfile?: string;
  protectedCount?: number;
  charCount?: number;
}

/** 计算缓存键。所有影响译文的输入都必须参与，否则会错误复用译文。 */
export function computeCacheKey(params: {
  text: string;
  contextBefore?: string;
  contextAfter?: string;
  docName?: string;
  pageNumber?: number;
  protectFormulas?: boolean;
  model?: string;
  promptVersion?: string;
  translationProfile?: string;
}): string {
  const parts = [
    params.promptVersion ?? LOCAL_PROMPT_VERSION,
    params.translationProfile ?? '',
    params.model ?? '',
    params.protectFormulas === false ? 'raw' : 'protect',
    params.docName ?? '',
    params.pageNumber != null ? String(params.pageNumber) : '',
    params.contextBefore ?? '',
    params.contextAfter ?? '',
    params.text,
  ];
  return hashString(parts.join('\u001f'));
}

export async function getCachedTranslation(key: string, identity?: TranslationCacheIdentity): Promise<CachedTranslation | null> {
  try {
    const store = await get<Record<string, CachedTranslation>>(STORE_KEY);
    const entry = store?.[key];
    if (!entry) return null;
    if (entry.promptVersion !== LOCAL_PROMPT_VERSION) return null;
    if (identity && (entry.model !== identity.model || entry.promptVersion !== identity.promptVersion || entry.translationProfile !== identity.profile)) return null;
    return entry;
  } catch {
    // IndexedDB 不可用（隐私模式等）时静默降级
    return null;
  }
}

export async function setCachedTranslation(
  key: string,
  value: CachedTranslation,
  maxEntries = 2000,
): Promise<void> {
  try {
    const store = (await get<Record<string, CachedTranslation>>(STORE_KEY)) ?? {};
    store[key] = value;

    // 超出上限时按时间淘汰最旧的条目
    const entries = Object.entries(store);
    if (entries.length > maxEntries) {
      entries
        .sort((a, b) => a[1].createdAt - b[1].createdAt)
        .slice(0, entries.length - maxEntries)
        .forEach(([staleKey]) => {
          delete store[staleKey];
        });
    }
    await set(STORE_KEY, store);
  } catch {
    // 写入失败不影响主流程
  }
}

async function clearLegacyPageReadingCache(): Promise<void> {
  try {
    // deleteDatabase also succeeds when no such database exists.
    await new Promise<void>((resolve) => {
      const request = indexedDB.deleteDatabase(LEGACY_PAGE_READING_DB);
      const finish = () => resolve();
      // An open connection in an older window can delay deletion until it closes.
      request.onsuccess = request.onerror = request.onblocked = finish;
    });
  } catch {
    // The retired cache may be inaccessible in some browser contexts.
  }
}

export async function clearTranslationCache(): Promise<number> {
  try {
    const store = await get<Record<string, CachedTranslation>>(STORE_KEY);
    const legacy = await get<Record<string, CachedTranslation>>(LEGACY_STORE_KEY);
    const count = (store ? Object.keys(store).length : 0) + (legacy ? Object.keys(legacy).length : 0);
    await del(STORE_KEY);
    await del(LEGACY_STORE_KEY);
    const blocks=await layoutCount();
    await clear(layoutCache);
    return count+blocks;
  } catch {
    return 0;
  } finally {
    await clearLegacyPageReadingCache();
  }
}

export async function getCacheStats(): Promise<{ entries: number }> {
  try {
    const store = await get<Record<string, CachedTranslation>>(STORE_KEY);
    return { entries: (store ? Object.keys(store).length : 0) + await layoutCount() };
  } catch {
    return { entries: 0 };
  }
}

/** 把一次翻译结果写入缓存。 */
export async function cacheTranslationResult(
  result: TranslationResult,
  key: string,
  maxEntries?: number,
): Promise<void> {
  if (result.promptVersion !== LOCAL_PROMPT_VERSION || !result.translationProfile || !result.model) return;
  await setCachedTranslation(
    key,
    {
      translation: result.translation,
      model: result.model,
      createdAt: Date.now(),
      promptVersion: result.promptVersion,
      translationProfile: result.translationProfile,
      protectedCount: result.protectedCount,
      charCount: result.charCount,
    },
    maxEntries,
  );
}
