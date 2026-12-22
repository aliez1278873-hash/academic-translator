/**
 * 翻译历史（IndexedDB）。
 *
 * 记录：原文、译文、时间、来源（pdf / manual）、论文名称、页码。
 * 点击历史记录可重新查看译文，当前 PDF 与记录匹配时可跳到原文页。
 */

import { get, set, update } from 'idb-keyval';
import type { TranslationResult, HistoryEntry, TranslationSource } from '../types';
import { TARGET_LANGUAGE } from '../types';
import { createId } from '../utils';

const STORE_KEY = 'academic-translator-history-v1';

/** 生成旧版记录使用的文件名与大小组合键。 */
export function makeDocKey(name: string, size: number): string {
  return `${name}::${size}`;
}

export async function readStoredHistory(): Promise<HistoryEntry[]> {
  const data = await get<HistoryEntry[]>(STORE_KEY);
  return Array.isArray(data) ? data : [];
}

export async function loadHistory(): Promise<HistoryEntry[]> {
  try {
    return await readStoredHistory();
  } catch {
    return [];
  }
}

async function changeHistory(change: (entries: HistoryEntry[]) => HistoryEntry[]): Promise<HistoryEntry[]> {
  let next: HistoryEntry[] = [];
  await update<HistoryEntry[]>(STORE_KEY, existing => {
    next = change(existing ?? []);
    return next;
  });
  return next;
}

/** 追加一条历史记录，返回更新后的列表（按时间倒序）。 */
export async function appendHistory(
  result: TranslationResult,
  options: Pick<HistoryEntry, 'documentId' | 'selectionKey' | 'markRegions'> & {
    docKey?: string;
    maxEntries: number;
    /** 同一页面同一原文重复翻译时是否去重（默认去重，避免刷屏）。 */
    dedupe?: boolean;
  },
): Promise<HistoryEntry[]> {
  const entry: HistoryEntry = {
    id: createId('h'),
    targetLanguage: TARGET_LANGUAGE,
    sourceText: result.sourceText,
    translation: result.translation,
    createdAt: Date.now(),
    source: result.source,
    docName: result.docName,
    docKey: options.docKey,
    documentId: options.documentId,
    selectionKey: options.selectionKey,
    markRegions: options.markRegions,
    pageNumber: result.pageNumber,
    model: result.model,
    engine: result.engine,
    fallbackReason: result.fallbackReason,
    cached: result.cached,
    durationMs: result.durationMs,
  };

  return changeHistory(existing => {
    const samePassage = (item: HistoryEntry) => {
      if (item.source !== entry.source || item.sourceText !== entry.sourceText) return false;
      if (entry.documentId || item.documentId) {
        return entry.documentId === item.documentId && !!entry.selectionKey && item.selectionKey === entry.selectionKey;
      }
      return item.docKey === entry.docKey && item.pageNumber === entry.pageNumber;
    };
    const previous = options.dedupe === false ? undefined : existing.find(samePassage);
    if (previous) entry.id = previous.id;
    return [entry, ...existing.filter(item => item.id !== entry.id)].slice(0, options.maxEntries);
  });
}

export async function removeHistoryEntry(id: string): Promise<HistoryEntry[]> {
  return changeHistory(entries => entries.filter(item => item.id !== id));
}

export async function clearHistory(): Promise<void> {
  await set(STORE_KEY, []);
}

export interface HistoryFilter {
  query?: string;
  documentId?: string;
  source?: TranslationSource;
}

/** 过滤历史记录（标题、原文、译文全文匹配）。 */
export function filterHistory(entries: HistoryEntry[], filter: HistoryFilter): HistoryEntry[] {
  const query = filter.query?.trim().toLowerCase();
  return entries.filter((entry) => {
    if (filter.documentId && entry.documentId !== filter.documentId) return false;
    if (filter.source && entry.source !== filter.source) return false;
    if (!query) return true;
    return (
      entry.sourceText.toLowerCase().includes(query) ||
      entry.translation.toLowerCase().includes(query) ||
      (entry.docName ?? '').toLowerCase().includes(query)
    );
  });
}

export function markdownField(label: string, value: string): string[] {
  return [`**${label}**`, '', value, ''];
}

/** 导出为 Markdown（便于整理到笔记软件）。 */
export function historyToMarkdown(entries: HistoryEntry[]): string {
  const lines: string[] = ['# 学术翻译历史记录', ''];
  for (const entry of entries) {
    const where = [entry.docName, entry.pageNumber ? `第 ${entry.pageNumber} 页` : '']
      .filter(Boolean)
      .join(' · ');
    lines.push(`## ${where || '手动翻译'}`);
    lines.push(`- 时间：${new Date(entry.createdAt).toLocaleString()}`);
    if (entry.model) lines.push(`- 模型：${entry.model}`);
    lines.push('', ...markdownField('原文', entry.sourceText), ...markdownField('译文', entry.translation), '---', '');
  }
  return lines.join('\n');
}
