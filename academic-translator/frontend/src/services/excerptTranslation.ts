import { clear, createStore, getMany, promisifyRequest, set } from 'idb-keyval';
import { TARGET_LANGUAGE, type AppSettings, type PdfDocumentInfo, type TranslationEngine } from '../types';
import { translate, waitForRequest } from './apiClient';
import type { ExcerptTranslation, ReadingExcerpt } from './readingExcerpts';

const store = createStore('academic-reader-excerpt-translations', 'translations');

interface SavedTranslation extends ExcerptTranslation {
  engine: TranslationEngine;
}

export function countExcerptTranslations() {
  return store('readonly', s => promisifyRequest(s.count()));
}

export async function clearExcerptTranslations() {
  const count = await countExcerptTranslations();
  await clear(store);
  return count;
}

async function translatePassage(entry: ReadingExcerpt, doc: PdfDocumentInfo,
  engine: TranslationEngine, settings: AppSettings, signal: AbortSignal, apiModel?: string, validate?: (text: string) => void):
  Promise<{ value: ExcerptTranslation; stored: boolean }> {
  const key = [TARGET_LANGUAGE, doc.documentId, entry.key, entry.text, Number(settings.protectFormulas)];
  const resolve = async () => {
    const [api, local] = await getMany<SavedTranslation>([[...key, 'api'], [...key, 'local']], store).catch(() => []);
    const priorApi = entry.history.find(h => !h.fallbackReason &&
      (h.engine === 'api' || (!h.engine && !!apiModel && h.model === apiModel)));
    const priorLocal = entry.history.find(h => h.engine === 'local' || h.fallbackReason);
    const bestApi = priorApi ? { text: priorApi.translation } : api;
    if (bestApi) return { value: bestApi, stored: true };
    const bestLocal = priorLocal ? { text: priorLocal.translation, localFallback: !!priorLocal.fallbackReason } : local;
    if (engine === 'local' || (entry.key.startsWith('page-reading/') && local?.localFallback)) {
      const prior = bestLocal ?? (entry.history[0] && { text: entry.history[0].translation });
      if (prior) return { value: prior, stored: true };
    }

    const send = (source: TranslationEngine) => translate({
      text: entry.text, doc_name: doc.name, page_number: entry.page, source: 'pdf',
      engine: source, protect_formulas: settings.protectFormulas,
      ...(source === 'api' && { api_timeout_seconds: settings.requestTimeoutMs / 1000 }),
    }, { signal, maxRetries: 0, timeoutMs: settings.requestTimeoutMs + 600_000 });
    async function request(source: TranslationEngine) {
      for (let attempt=0;;attempt++) {
        try { return await send(source); }
        catch (error) {
          if (!entry.key.startsWith('page-reading/') || (error as {code?:string}).code !== 'rate_limited' || attempt >= 6) throw error;
          await waitForRequest(10100, signal);
        }
      }
    }
    // The backend already retries network failures locally. Other API errors may still have a usable local result.
    let response;
    let requested = engine;
    try {
      response = await request(requested);
    } catch (error) {
      if (signal.aborted || engine !== 'api') throw error;
      if (bestLocal) return { value: { ...bestLocal, localFallback: true }, stored: true };
      requested = 'local';
      response = await request(requested);
    }
    if (!response.translation?.trim()) throw new Error('未返回译文');
    validate?.(response.translation);
    const actual = response.fallback_reason ? 'local' : response.engine ?? requested;
    const value: SavedTranslation = { text: response.translation, engine: actual,
      localFallback: actual === 'local' && engine === 'api' };
    try {
      await set([...key, actual], value, store);
      return { value, stored: true };
    } catch {
      return { value, stored: false };
    }
  };
  // Two tabs exporting the same document recheck the persistent cache under the same lock.
  return navigator.locks ? navigator.locks.request('excerpt-export:' + doc.documentId, { signal }, resolve) : resolve();
}

/** Numbered ASCII labels fit the small offline model's vocabulary.
 * Keep the complete sentence together and validate before caching a result. */
export async function translateReadingExcerpt(entry: ReadingExcerpt, doc: PdfDocumentInfo,
  engine: TranslationEngine, settings: AppSettings, signal: AbortSignal, apiModel?: string) {
  if (!entry.parts) return translatePassage(entry, doc, engine, settings, signal, apiModel);
  const formulas = entry.parts.filter(p => p.formula);
  let prefix = 'MATH';
  while (entry.text.toUpperCase().includes(prefix)) prefix += 'X';
  let next=1;
  const draft=entry.key.startsWith('page-reading/');
  const token=(n:number)=> draft ? '$'+prefix+n+'$' : prefix+n;
  const text=entry.parts.map(p=>p.formula ? token(next++) : p.text).join('');
  // The local model sometimes inserts a space between the label and number.
  const marker = new RegExp((draft?'\\$':'')+prefix+'\\s*(\\d+)'+(draft?'\\$':''),'gi');
  function restore(value: string) {
    const counts=formulas.map(()=>0);
    const parts: NonNullable<ReadingExcerpt['parts']>=[];
    let cursor=0;
    for (const match of value.matchAll(marker)) {
      const i=Number(match[1])-1;
      if (!formulas[i]) throw new Error('未知的公式占位符');
      counts[i]++;
      parts.push({text:value.slice(cursor,match.index),translate:false},formulas[i]);
      cursor=match.index!+match[0].length;
    }
    if (counts.some(n=>n!==1)) throw new Error('译文中的公式位置无法核对');
    parts.push({text:value.slice(cursor),translate:false});
    return parts;
  }
  const result=await translatePassage({...entry,key:entry.key+'/math-paragraph-v1',text,history:[]},
    doc,engine,{...settings,protectFormulas:draft && (formulas.length>0 || settings.protectFormulas)},signal,apiModel,restore);
  const parts=restore(result.value.text);
  return {...result,value:{...result.value,text:parts.map(p=>p.text).join(''),parts}};
}
