/**
 * 通用工具函数（纯函数，便于单元测试）。
 */

/* ------------------------------------------------------------------ */
/* 文本清洗                                                            */
/* ------------------------------------------------------------------ */

const LIGATURES: ReadonlyArray<readonly [string, string]> = [
  ['\ufb00', 'ff'],
  ['\ufb01', 'fi'],
  ['\ufb02', 'fl'],
  ['\ufb03', 'ffi'],
  ['\ufb04', 'ffl'],
  ['\u2019', "'"],
  ['\u2018', "'"],
  ['\u201c', '"'],
  ['\u201d', '"'],
  ['\u2013', '-'],
  ['\u2014', '-'],
  ['\u00a0', ' '],
];

const PARA_MARK = '\u0000PARA\u0000';

/**
 * 清洗从 PDF 选区得到的文本。
 *
 * - 合并行尾连字符断词（"trans-\nlation" → "translation"）
 * - 合并中文换行
 * - 把行内软换行变为空格，但**保留段落边界**
 * - 压缩多余空白、规范化连字与引号
 */
export function cleanExtractedText(raw: string): string {
  if (!raw) return '';

  let text = raw.replace(/\r\n/g, '\n').replace(/\r/g, '\n');

  for (const [from, to] of LIGATURES) {
    text = text.split(from).join(to);
  }

  // 连字符断词 / 中文断行合并
  text = text.replace(/([A-Za-z])-\s*\n\s*([a-z])/g, '$1$2');
  text = text.replace(/([\u4e00-\u9fff])\s*\n\s*([\u4e00-\u9fff])/g, '$1$2');

  // 保护段落分隔后再压缩行内换行
  text = text.replace(/\n[ \t]*\n/g, PARA_MARK);
  text = text.replace(/[ \t]*\n[ \t]*/g, ' ');
  text = text.split(PARA_MARK).join('\n\n');

  text = text.replace(/[ \t]{2,}/g, ' ');
  text = text.replace(/\n{3,}/g, '\n\n');
  return text.trim();
}

/**
 * 判断文本是否「已经是中文」。
 *
 * 仅当**完全没有拉丁字母**且含有中文时才判定为真。
 * 这是一个保守判据，用途是拦截「误选了一段中文」的情况以免浪费 API 调用；
 * 对于「中文里夹着 Transformer 这类英文术语」的混排文本必须返回 false，
 * 否则会把合法的选段挡在门外。
 */
export function isMostlyCjk(text: string): boolean {
  const cjk = (text.match(/[\u4e00-\u9fff]/g) ?? []).length;
  const latin = (text.match(/[A-Za-z]/g) ?? []).length;
  return cjk > 0 && latin === 0;
}

/** 字符统计（区分 CJK 与拉丁词数，用于面板展示）。 */
export function analyzeText(text: string): {
  chars: number;
  charsNoSpace: number;
  words: number;
  lines: number;
} {
  const chars = text.length;
  const charsNoSpace = text.replace(/\s/g, '').length;
  const words = (text.match(/[A-Za-z0-9]+(?:['-][A-Za-z0-9]+)*/g) ?? []).length;
  const lines = text ? text.split('\n').length : 0;
  return { chars, charsNoSpace, words, lines };
}

/** 生成用于历史/日志的短摘要。 */
export function summarize(text: string, limit = 80): string {
  const flat = text.replace(/\s+/g, ' ').trim();
  return flat.length <= limit ? flat : `${flat.slice(0, limit)}…`;
}

/* ------------------------------------------------------------------ */
/* 哈希与 ID                                                           */
/* ------------------------------------------------------------------ */

/**
 * 稳定字符串哈希（FNV-1a 变体 + 长度混合）。
 *
 * 这里刻意使用同步的纯 JS 实现而非 crypto.subtle：
 * 缓存键需要在事件处理函数中同步计算，且 crypto.subtle 在非安全上下文不可用。
 */
export function hashString(input: string): string {
  let h1 = 0x811c9dc5;
  let h2 = 0x01000193;
  for (let i = 0; i < input.length; i += 1) {
    const code = input.charCodeAt(i);
    h1 ^= code;
    h1 = Math.imul(h1, 0x01000193) >>> 0;
    h2 = (Math.imul(h2 ^ code, 0x85ebca6b) + i) >>> 0;
  }
  const a = (h1 >>> 0).toString(36).padStart(7, '0');
  const b = (h2 >>> 0).toString(36).padStart(7, '0');
  return `${a}${b}`;
}

/** 生成随机 ID（优先使用 crypto.randomUUID）。 */
export function createId(prefix = ''): string {
  const uuid =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
  return prefix ? `${prefix}_${uuid}` : uuid;
}

/* ------------------------------------------------------------------ */
/* 格式化                                                              */
/* ------------------------------------------------------------------ */

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / 1024 ** index;
  return `${value >= 10 || index === 0 ? Math.round(value) : value.toFixed(1)} ${units[index]}`;
}

export function formatDuration(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return '-';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)} s`;
}

export function formatTimestamp(ts: number): string {
  const date = new Date(ts);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/** 相对时间（用于历史列表）。 */
export function formatRelativeTime(ts: number): string {
  const diff = Date.now() - ts;
  if (diff < 60_000) return '刚刚';
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`;
  if (diff < 7 * 86_400_000) return `${Math.floor(diff / 86_400_000)} 天前`;
  return formatTimestamp(ts);
}

/* ------------------------------------------------------------------ */
/* 剪贴板                                                              */
/* ------------------------------------------------------------------ */

/**
 * 复制文本到剪贴板。
 *
 * 优先使用 Clipboard API；在非安全上下文（http 且非 localhost）或权限被拒时，
 * 回退到 `document.execCommand('copy')`。
 */
export async function copyToClipboard(text: string): Promise<boolean> {
  if (!text) return false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 继续走回退方案
  }

  try {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.top = '-1000px';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

/** Start the permission-sensitive write in the click handler. ClipboardItem
 * resolves its data later, after translation and Markdown generation finish. */
export function startClipboardWrite(content: Promise<{ markdown: string; html: string } | undefined>): Promise<boolean> {
  if (window.isSecureContext && navigator.clipboard?.write && typeof ClipboardItem !== 'undefined') {
    const formats: Record<string,Promise<Blob>> = {};
    for (const type of ['text/plain','text/html']) {
      const data=content.then(result=>{
        if (!result) throw new Error('没有可复制的内容');
        return new Blob([type==='text/html'?result.html:result.markdown],{type});
      });
      void data.catch(()=>{});
      formats[type]=data;
    }
    try {
      return navigator.clipboard.write([new ClipboardItem(formats)]).then(()=>true,()=>false);
    } catch { /* Legacy clipboard */ }
  }
  return content.then(r=> r ? copyToClipboard(r.markdown) : false,()=>false);
}

/* ------------------------------------------------------------------ */
/* 其它                                                                */
/* ------------------------------------------------------------------ */

/** 简易防抖。 */
export function debounce<A extends unknown[]>(
  fn: (...args: A) => void,
  wait: number,
): ((...args: A) => void) & { cancel: () => void } {
  let timer: number | undefined;
  const wrapped = (...args: A) => {
    if (timer !== undefined) window.clearTimeout(timer);
    timer = window.setTimeout(() => fn(...args), wait);
  };
  wrapped.cancel = () => {
    if (timer !== undefined) window.clearTimeout(timer);
    timer = undefined;
  };
  return wrapped;
}

/** 简易节流（用于滚动/尺寸监听）。 */
export function throttle<A extends unknown[]>(
  fn: (...args: A) => void,
  wait: number,
): (...args: A) => void {
  let last = 0;
  let pending: number | undefined;
  let lastArgs: A | null = null;
  return (...args: A) => {
    const now = Date.now();
    lastArgs = args;
    if (now - last >= wait) {
      last = now;
      fn(...args);
    } else if (pending === undefined) {
      pending = window.setTimeout(() => {
        pending = undefined;
        last = Date.now();
        if (lastArgs) fn(...lastArgs);
      }, wait - (now - last));
    }
  };
}

/** 把值限制在区间内。 */
export function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

/** 空值安全的类名拼接。 */
export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ');
}
