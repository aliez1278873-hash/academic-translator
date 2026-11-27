/**
 * 文本工具与选择/上下文提取的单元测试。
 *
 * 覆盖需求「文本选择测试」与「翻译测试」中可离线验证的部分：
 * 单词、单句、段落、跨行文本、双栏（模拟）、上下文定位。
 */

import { describe, test, assertEqual, assert, run } from './runner.ts';
import {
  analyzeText,
  cleanExtractedText,
  clamp,
  formatBytes,
  formatDuration,
  hashString,
  isMostlyCjk,
  summarize,
} from '../src/utils/index.ts';
import {
  cleanSelectionText,
  findJoinedSpellings,
  locateAcrossPages,
  locateSelectionContext,
} from '../src/services/pdfTextService.ts';

describe('cleanExtractedText / cleanSelectionText', () => {
  test('合并行尾连字符断词', () => {
    assertEqual(
      cleanExtractedText('We pro-\npose a novel archi-\ntecture.'),
      'We propose a novel architecture.',
    );
  });

  test('按同一文献的拼写区分复合词、排版断词和软连字符', async () => {
    const raw = 'sample-\nefficient ex-\nperiments vari\u00ad\nable state-\nof-\nthe-art';
    const pages = ['sample- efficient', 'independent experiments; sample-efficient'];
    const joined = await findJoinedSpellings(raw, 1, 2, async page => pages[page - 1], () => true);
    assertEqual(cleanSelectionText(raw, joined), 'sample-efficient experiments variable state-of-the-art');
  });

  test('保留段落边界，压缩行内软换行', () => {
    assertEqual(
      cleanExtractedText('First line\nsecond line.\n\nSecond paragraph\ncontinues.'),
      'First line second line.\n\nSecond paragraph continues.',
    );
  });

  test('合并中文断行（无连字符）', () => {
    assertEqual(cleanExtractedText('这是一段中\n文文本。'), '这是一段中文文本。');
  });

  test('规范化连字与印刷引号、破折号', () => {
    assertEqual(cleanExtractedText('de\ufb01ne the \u201cstate\u201d\u2014here'), 'define the "state"-here');
  });

  test('压缩多余空白但不动单词内部的单空格', () => {
    assertEqual(cleanExtractedText('a   b\t\tc'), 'a b c');
  });

  test('空输入返回空串', () => {
    assertEqual(cleanExtractedText(''), '');
  });

  test('选区清理会修正标点前的多余空格', () => {
    assertEqual(cleanSelectionText('the model , which is ( 1 ) good .'), 'the model, which is (1) good.');
  });
});

describe('analyzeText / isMostlyCjk', () => {
  test('统计字符、词数与行数', () => {
    const stats = analyzeText('Hello world\nsecond line');
    assertEqual(stats.chars, 23);
    assertEqual(stats.words, 4);
    assertEqual(stats.lines, 2);
  });

  test('纯中文文本判定为「已是中文」', () => {
    assertEqual(isMostlyCjk('这是一个中文句子'), true);
  });

  test('英文文本不判定为中文', () => {
    assertEqual(isMostlyCjk('This is an English sentence'), false);
  });

  test('中英混排必须返回 false（否则会挡住合法选段）', () => {
    assertEqual(isMostlyCjk('使用 Transformer 模型进行翻译任务'), false);
    assertEqual(isMostlyCjk('注意力机制 attention'), false);
  });

  test('无中文文本返回 false', () => {
    assertEqual(isMostlyCjk('12345 !!!'), false);
  });
});

describe('locateSelectionContext', () => {
  const page =
    'We propose a novel attention mechanism that improves accuracy. ' +
    'The method is evaluated on ImageNet and achieves strong results.';

  test('定位单句并返回前后上下文', () => {
    const result = locateSelectionContext(page, 'novel attention mechanism', 30);
    assert(result.matched, '应当匹配成功');
    assert(result.contextBefore.endsWith('propose a'), `实际: ${result.contextBefore}`);
    assert(result.contextAfter.startsWith('that improves'), `实际: ${result.contextAfter}`);
  });

  test('上下文按字符数上限截断', () => {
    const result = locateSelectionContext(page, 'evaluated', 12);
    assert(result.matched);
    assert(result.contextBefore.length <= 12, `before 长度 ${result.contextBefore.length}`);
    assert(result.contextAfter.length <= 12, `after 长度 ${result.contextAfter.length}`);
  });

  test('容错：选段与页面文本的空白不一致（PDF 文本层常见）', () => {
    const spaced = 'We  propose   a novel\n\nattention mechanism that works.';
    const result = locateSelectionContext(spaced, 'novel attention mechanism', 20);
    assert(result.matched, '空白差异应当仍能匹配');
    assert(result.contextAfter.startsWith('that works'), `实际: ${result.contextAfter}`);
  });

  test('跨行选段（双栏/换行场景）', () => {
    const text = 'Line one ends here. Second column starts with the results we report.';
    const result = locateSelectionContext(text, 'Second column starts with the results', 15);
    assert(result.matched);
    assertEqual(result.contextAfter, 'we report.');
  });

  test('定位失败时返回 matched=false 而不是抛错', () => {
    const result = locateSelectionContext(page, 'zzzz-not-present', 20);
    assertEqual(result.matched, false);
    assertEqual(result.contextBefore, '');
    assertEqual(result.contextAfter, '');
  });

  test('limit 为 0 时返回空上下文', () => {
    const result = locateSelectionContext(page, 'novel', 0);
    assertEqual(result.matched, false);
  });
});

describe('locateAcrossPages', () => {
  test('在选段所在页返回上下文与页码', () => {
    const pages = [
      { pageNumber: 1, text: 'First page content about models.' },
      { pageNumber: 2, text: 'Second page discusses the attention mechanism in detail.' },
    ];
    const result = locateAcrossPages(pages, 'attention mechanism', 20);
    assertEqual(result.pageNumber, 2);
    assert(result.matched);
  });

  test('跨页选段：前页找不到时在后页匹配', () => {
    const pages = [
      { pageNumber: 3, text: 'Previous page text.' },
      { pageNumber: 4, text: 'This page contains the target phrase exactly.' },
    ];
    const result = locateAcrossPages(pages, 'target phrase', 15);
    assertEqual(result.pageNumber, 4);
    assert(result.matched);
  });
});

describe('工具函数', () => {
  test('hashString 稳定且区分不同输入', () => {
    assertEqual(hashString('abc'), hashString('abc'));
    assert(hashString('abc') !== hashString('abd'));
    assert(hashString('') !== hashString('a'));
  });

  test('hashString 对长文本可用（不同上下文不撞键）', () => {
    const base = 'A'.repeat(5000);
    assert(hashString(base + 'x') !== hashString(base + 'y'));
  });

  test('clamp 限制区间', () => {
    assertEqual(clamp(5, 1, 3), 3);
    assertEqual(clamp(-1, 1, 3), 1);
    assertEqual(clamp(2, 1, 3), 2);
  });

  test('formatBytes / formatDuration', () => {
    assertEqual(formatBytes(0), '0 B');
    assertEqual(formatBytes(2048), '2.0 KB');
    assertEqual(formatDuration(500), '500 ms');
    assertEqual(formatDuration(2500), '2.50 s');
  });

  test('summarize 截断长文本', () => {
    assertEqual(summarize('short', 10), 'short');
    const long = summarize('x'.repeat(50), 10);
    assert(long.endsWith('…'), long);
    assertEqual(long.length, 11);
  });
});

await run();
