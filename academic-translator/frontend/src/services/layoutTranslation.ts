import { get, set } from 'idb-keyval';
import { layoutCache } from './cacheService';
import { translateLayoutBlock, waitForRequest } from './apiClient';
import { useAppStore } from '../stores/useAppStore';
import type { AppSettings, ServerStatus } from '../types';
import type { LayoutBlock } from './pageLayout';

interface Task { page: number; run: () => Promise<void> }
const pending: Task[] = [];
let busy = false;

async function drain() {
  if (busy) return;
  busy = true;
  try {
    while (pending.length) {
      const page = useAppStore.getState().currentPage;
      const i = pending.findIndex(task => task.page === page);
      await pending.splice(Math.max(0, i), 1)[0].run();
    }
  } finally { busy = false; }
}

function schedule<T>(page: number, signal: AbortSignal, work: () => Promise<T>): Promise<T> {
  signal.throwIfAborted();
  return new Promise((resolve, reject) => {
    const task = {
      page, run: async () => {
        signal.removeEventListener('abort', cancel);
        try { signal.throwIfAborted(); resolve(await work()); } catch (e) { reject(e); }
      }
    };
    function cancel() {
      const index = pending.indexOf(task);
      if (index !== -1) pending.splice(index, 1);
      reject(signal.reason);
    }
    signal.addEventListener('abort', cancel, { once: true });
    pending.push(task);
    void drain();
  });
}

function chunksFor(text: string, limit: number) {
  if (text.length <= limit) return [text];
  const chunks: string[] = [];
  const sentences = new Intl.Segmenter('en', { granularity: 'sentence' }).segment(text);
  // Preserve punctuation, abbreviations and every formula even in oversized paragraphs.
  let part = '';
  for (const { segment: sentence } of sentences) {
    if (sentence.trim().length > limit) throw Error('单句超过翻译服务的长度限制。');
    if (part.length + sentence.length > limit) { chunks.push(part.trim()); part = ''; }
    part += sentence;
  }
  if (part.trim()) chunks.push(part.trim());
  if (chunks.join('').replace(/\s/g, '') !== text.replace(/\s/g, '')) throw Error('无法完整划分长段落。');
  return chunks;
}

function references(text: string) {
  return Array.from(text.matchAll(/\[\[F(\d+)\]\]/g), m => m[1]).sort().join(',');
}

export async function translateBlock(docId: string, page: number, block: LayoutBlock, before: string, after: string,
  settings: AppSettings, status: ServerStatus | null, signal: AbortSignal) {
  const engine = settings.translationEngine;
  const model = engine === 'local' ? status?.local_model : status?.model;
  const profile = engine === 'local' ? status?.local_profile : status?.translation_profile;
  const cacheable = settings.enableCache && model && profile && status?.prompt_version;
  const contextChars = engine === 'api' && settings.sendContext && !block.omitContext ? settings.contextChars : 0;
  const context_before = contextChars ? before.slice(-contextChars) : '';
  const context_after = contextChars ? after.slice(0, contextChars) : '';
  const names = block.names ?? [];
  const key = JSON.stringify(['layout-2', names, docId, page, block.id, engine, model, profile, status?.prompt_version,
    context_before, context_after, block.text]);
  if (cacheable) {
    const cached = await get<string>(key, layoutCache).catch(() => undefined);
    signal.throwIfAborted();
    if (typeof cached === 'string' && cached.trim() && references(cached) === references(block.text)) return cached;
  }
  const limit = Math.min(status?.limits?.max_selected_chars ?? 8000,
    (status?.limits?.max_text_chars ?? 12000) - context_before.length - context_after.length);
  let save = !!cacheable;
  const translated: string[] = [];
  const literals: string[] = [];
  const escaped = names.map(name => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const protectedText = names.length ? block.text.replace(new RegExp('(?<![\\p{L}\\p{N}])(?:' + escaped.join('|') +
    ')(?![\\p{L}\\p{N}])', 'gu'), value => {
      literals.push(value);
      return '[[F' + (block.formulas.length + literals.length - 1) + ']]';
    }) : block.text;
  for (const text of chunksFor(protectedText, limit)) {
    const response = await schedule(page, signal, async () => {
      for (let attempt = 0; ; attempt++) {
        try {
          return await translateLayoutBlock({
            text, engine, source: 'pdf', context_before, context_after,
            protect_formulas: true, api_timeout_seconds: settings.requestTimeoutMs / 1000
          },
            { signal, timeoutMs: settings.requestTimeoutMs, maxRetries: 0 });
        } catch (error) {
          if ((error as { code?: string }).code !== 'rate_limited' || attempt >= 2) throw error;
          await waitForRequest(attempt === 0 ? 10000 : 60000, signal);
        }
      }
    });
    signal.throwIfAborted();
    const ids = response.parts.filter((p): p is number => typeof p === 'number').map(String).sort();
    if (ids.join(',') !== references(text)) throw Error('译文公式标识不完整。');
    translated.push(response.parts.map(p => typeof p === 'number' ? literals[p - block.formulas.length] ?? '[[F' + p + ']]' : p).join(''));
    save &&= response.engine === engine && response.model === model && response.translation_profile === profile
      && response.prompt_version === status?.prompt_version;
  }
  const output = translated.join('');
  signal.throwIfAborted();
  if (save) await set(key, output, layoutCache).catch(() => undefined);
  return output;
}
