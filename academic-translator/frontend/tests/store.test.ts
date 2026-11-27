import { collectReadingExcerpts } from '../src/services/readingExcerpts.ts';
/**
 * 状态、设置与缓存键的单元测试。
 *
 * 覆盖需求中「浮窗不得超出可视区域」「翻译缓存键」「请求参数」等要求中
 * 可离线验证的逻辑。
 */

import { describe, test, assert, assertEqual, run } from './runner.ts';

/* ------------------------------------------------------------------ */
/* 最小浏览器环境垫片                                                  */
/* ------------------------------------------------------------------ */

class MemoryStorage {
  private map = new Map<string, string>();
  getItem(key: string): string | null {
    return this.map.has(key) ? (this.map.get(key) as string) : null;
  }
  setItem(key: string, value: string): void {
    this.map.set(key, value);
  }
  removeItem(key: string): void {
    this.map.delete(key);
  }
  clear(): void {
    this.map.clear();
  }
}

const globalAny = globalThis as Record<string, unknown>;
globalAny.localStorage = new MemoryStorage();
globalAny.window = {
  innerWidth: 1280,
  innerHeight: 800,
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
  setTimeout: () => 0,
  clearTimeout: () => undefined,
  addEventListener() {},
  removeEventListener() {},
};
globalAny.document = {
  documentElement: { dataset: {}, classList: { toggle() {} }, style: {} },
  addEventListener() {},
  removeEventListener() {},
};
// 说明：Node 24 已内置 globalThis.crypto，无需垫片。

/* ------------------------------------------------------------------ */
/* 被测模块（必须在垫片之后导入）                                      */
/* ------------------------------------------------------------------ */

const { computePopupPosition } = await import('../src/stores/useAppStore.ts');
const { buildLocalCacheKey, buildPayload } = await import('../src/services/translationService.ts');
const { normalizeSettings, loadSettings, saveSettings } = await import(
  '../src/services/settingsService.ts'
);
const { DEFAULT_SETTINGS } = await import('../src/types/index.ts');
const { computeCacheKey } = await import('../src/services/cacheService.ts');

const viewport = { width: 1280, height: 800 };

describe('computePopupPosition（浮窗不得超出可视区域）', () => {
  const size = { width: 400, height: 260 };

  test('空间充足时显示在选区下方', () => {
    const anchor = { top: 100, bottom: 130, left: 300, right: 700, width: 400, height: 30 };
    const position = computePopupPosition(anchor, size.width, size.height, viewport);
    assert(position.y >= anchor.bottom, `y=${position.y} 应在选区下方`);
    assertEqual(position.x, 300);
  });

  test('下方空间不足时翻到选区上方', () => {
    const anchor = { top: 700, bottom: 780, left: 300, right: 700, width: 400, height: 80 };
    const position = computePopupPosition(anchor, size.width, size.height, viewport);
    assert(position.y + size.height <= anchor.top, `y=${position.y} 应位于选区上方`);
  });

  test('右侧越界时被夹回可视区域', () => {
    const anchor = { top: 100, bottom: 130, left: 1200, right: 1270, width: 70, height: 30 };
    const position = computePopupPosition(anchor, size.width, size.height, viewport);
    assert(position.x + size.width <= viewport.width, `右边界 ${position.x + size.width}`);
    assert(position.x >= 0);
  });

  test('左侧越界时被夹回可视区域', () => {
    const anchor = { top: 100, bottom: 130, left: -50, right: 60, width: 110, height: 30 };
    const position = computePopupPosition(anchor, size.width, size.height, viewport);
    assert(position.x >= 12, `左边界 ${position.x}`);
  });

  test('浮窗尺寸大于视口时也不会出现负坐标', () => {
    const big = { width: 2000, height: 1000 };
    const anchor = { top: 400, bottom: 430, left: 100, right: 500, width: 400, height: 30 };
    const position = computePopupPosition(anchor, big.width, big.height, viewport);
    assert(position.x >= 12 && position.y >= 12, `x=${position.x} y=${position.y}`);
  });
});

describe('normalizeSettings（设置容错）', () => {
  test('非对象输入返回默认设置', () => {
    assertEqual(normalizeSettings(null), DEFAULT_SETTINGS);
    assertEqual(normalizeSettings('oops'), DEFAULT_SETTINGS);
    assertEqual(normalizeSettings(undefined), DEFAULT_SETTINGS);
  });

  test('非法主题回退到默认值', () => {
    assertEqual(normalizeSettings({ theme: 'neon' }).theme, DEFAULT_SETTINGS.theme);
    assertEqual(normalizeSettings({ theme: 'dark' }).theme, 'dark');
  });

  test('数值越界被夹到合法区间', () => {
    assertEqual(normalizeSettings({ popupFontSize: 999 }).popupFontSize, 30);
    assertEqual(normalizeSettings({ popupFontSize: 1 }).popupFontSize, 11);
    assertEqual(normalizeSettings({ maxRetries: 99 }).maxRetries, 5);
  });

  test('非数值与非法布尔值回退到默认', () => {
    assertEqual(normalizeSettings({ contextChars: 'abc' }).contextChars, DEFAULT_SETTINGS.contextChars);
    assertEqual(
      normalizeSettings({ enableCache: 'yes' }).enableCache,
      DEFAULT_SETTINGS.enableCache,
    );
  });

  test('默认关闭「选中即自动翻译」（避免误触与费用浪费）', () => {
    assertEqual(DEFAULT_SETTINGS.autoTranslateOnSelect, false);
    assertEqual(normalizeSettings({}).autoTranslateOnSelect, false);
  });

  test('保存后可重新读取（持久化往返）', () => {
    const settings = { ...DEFAULT_SETTINGS, popupFontSize: 20, theme: 'dark' as const };
    saveSettings(settings);
    const loaded = loadSettings();
    assertEqual(loaded.popupFontSize, 20);
    assertEqual(loaded.theme, 'dark');
  });

  test('损坏的 JSON 不会导致抛错', () => {
    localStorage.setItem('academic-translator-settings-v1', '{not json');
    assertEqual(loadSettings(), DEFAULT_SETTINGS);
  });
});

describe('缓存键（命中必须精确，否则会复用错误译文）', () => {
  const base = {
    text: 'The attention mechanism works.',
    contextBefore: 'We propose a model.',
    contextAfter: 'Results are strong.',
    docName: 'paper.pdf',
    pageNumber: 3,
    protectFormulas: true,
    model: 'deepseek-flash',
  };

  test('相同输入得到相同键', () => {
    assertEqual(computeCacheKey(base), computeCacheKey({ ...base }));
  });

  test('原文不同 -> 键不同', () => {
    assert(computeCacheKey(base) !== computeCacheKey({ ...base, text: 'Other text.' }));
  });

  test('上下文不同 -> 键不同（同一句话在不同上下文中译文可能不同）', () => {
    assert(
      computeCacheKey(base) !== computeCacheKey({ ...base, contextBefore: 'Different context.' }),
    );
  });

  test('页码不同 -> 键不同', () => {
    assert(computeCacheKey(base) !== computeCacheKey({ ...base, pageNumber: 4 }));
  });

  test('模型不同 -> 键不同', () => {
    assert(computeCacheKey(base) !== computeCacheKey({ ...base, model: 'deepseek-v4-pro' }));
  });

  test('公式保护开关不同 -> 键不同', () => {
    assert(
      computeCacheKey(base) !== computeCacheKey({ ...base, protectFormulas: false }),
    );
  });

  test('buildLocalCacheKey 在关闭上下文发送时不把上下文计入键', () => {
    const settings = { ...DEFAULT_SETTINGS, sendContext: false };
    const params = {
      text: 'Same text.',
      contextBefore: 'aaa',
      source: 'pdf' as const,
    };
    const keyA = buildLocalCacheKey(params, settings);
    const keyB = buildLocalCacheKey({ ...params, contextBefore: 'bbb' }, settings);
    assertEqual(keyA, keyB, '不发送上下文时不应因上下文不同而产生新键');
  });
});

describe('buildPayload（只发送必要内容）', () => {
  test('默认只发送选段，不发送整篇文档', () => {
    const payload = buildPayload(
      { text: 'Selected sentence.', source: 'pdf' },
      DEFAULT_SETTINGS,
    );
    assertEqual(Object.keys(payload).sort(), ['engine', 'protect_formulas', 'source', 'text']);
  });

  test('关闭上下文时不附带 context 字段', () => {
    const payload = buildPayload(
      { text: 'Text.', contextBefore: 'before', contextAfter: 'after', source: 'pdf' },
      { ...DEFAULT_SETTINGS, sendContext: false },
    );
    assertEqual(payload.context_before, undefined);
    assertEqual(payload.context_after, undefined);
  });

  test('上下文按设置的长度截断，只保留靠近选段的部分', () => {
    const settings = { ...DEFAULT_SETTINGS, translationEngine: 'api' as const, sendContext: true, contextChars: 10 };
    const payload = buildPayload(
      {
        text: 'Text.',
        contextBefore: '0123456789ABCDEFGHIJ',
        contextAfter: 'abcdefghijKLMNOPQRST',
        source: 'pdf',
      },
      settings,
    );
    assertEqual(payload.context_before, 'ABCDEFGHIJ', '应保留上下文尾部的 10 个字符');
    assertEqual(payload.context_after, 'abcdefghij', '应保留上下文头部的 10 个字符');
  });

  test('附带文献名与页码用于历史关联', () => {
    const payload = buildPayload(
      { text: 'Text.', source: 'pdf', docName: 'paper.pdf', pageNumber: 7 },
      DEFAULT_SETTINGS,
    );
    assertEqual(payload.doc_name, 'paper.pdf');
    assertEqual(payload.page_number, 7);
  });

  test('重新翻译时设置 bypass_cache', () => {
    const payload = buildPayload(
      { text: 'Text.', source: 'retry', bypassCache: true },
      DEFAULT_SETTINGS,
    );
    assertEqual(payload.bypass_cache, true);
  });
});

test('新安装默认本地翻译，升级保留 API 行为，明确选择可持久化', () => {
  assertEqual(DEFAULT_SETTINGS.translationEngine, 'local');
  assertEqual(normalizeSettings({ protectFormulas: true }).translationEngine, 'api');
  assertEqual(normalizeSettings({ translationEngine: 'broken' }).translationEngine, 'local');
  for (const translationEngine of ['api', 'local'] as const) {
    saveSettings({ ...DEFAULT_SETTINGS, translationEngine });
    assertEqual(loadSettings().translationEngine, translationEngine);
  }
});
test('仅收录当前文献的标记和笔记，重复原文按选区补译', () => {
  const regions = [{ pageNumber: 1, left: .2, top: .3, width: .1, height: .02 }];
  const mark = { id: 'mark', excerpt: 'model', color: '#ffff00', regions, selectionKey: '1:5-1:10' };
  const note = { id: 'note', excerpt: 'loss', text: '记录损失函数', page: 1, top: .4, font: 'sans' as const, size: 16 };
  const saved = { id: 'h', source: 'pdf' as const, sourceText: 'model', translation: '此处对应的译文',
    documentId: 'doc-A', selectionKey: mark.selectionKey, pageNumber: 1, createdAt: 1 };
  const history = [saved, { ...saved, selectionKey: '1:60-1:65', translation: '同页另一处' },
    { ...saved, documentId: 'doc-B', translation: '同名另一文献' },
    { ...saved, documentId: undefined, translation: '旧记录' },
    { ...saved, targetLanguage: 'fr', translation: 'modèle' },
    { ...saved, sourceText: 'a longer original model paragraph' }];
  assertEqual(collectReadingExcerpts('doc-A', history, [], []).length, 0);
  const result = collectReadingExcerpts('doc-A', history, [mark], [note]);
  assertEqual(result.length, 2);
  assertEqual(result[0].history, [saved]);
  assertEqual(result[1].notes, [note.text]);
});

await run();
