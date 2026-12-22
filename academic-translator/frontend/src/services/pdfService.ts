/**
 * PDF 加载与错误分类。
 *
 * PDF 文件**完全在浏览器本地解析**，不会上传到任何服务器（符合安全要求）。
 * 只有用户主动选中并点击「翻译」的文本片段才会发送到后端。
 */

import { classifyPdfError } from './pdfLifecycle';
export { classifyPdfError, closePdf } from './pdfLifecycle';
import * as pdfjs from 'pdfjs-dist';
import type { PDFDocumentProxy, PDFPageProxy } from 'pdfjs-dist';
import type { PdfErrorInfo } from '../types';

// 使用模块化 worker，让 Vite 正确处理打包路径（开发与生产均可用）。
pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString();

function renderingResourceUrl(packageDir: string, outputDir: string): string {
  const directory = import.meta.env.DEV ? `node_modules/pdfjs-dist/${packageDir}` : outputDir;
  return new URL(`${import.meta.env.BASE_URL}${directory}/`, window.location.href).href;
}

/** 打开结果：成功返回文档，失败返回分类后的中文错误。 */
export type OpenPdfResult =
  | { ok: true; doc: PDFDocumentProxy }
  | { ok: false; error: PdfErrorInfo; needsPassword: boolean };

/** 读取本地文件为 ArrayBuffer（带大小校验）。 */
export async function readFileBuffer(
  file: File,
  maxBytes = 300 * 1024 * 1024,
): Promise<{ ok: true; buffer: ArrayBuffer } | { ok: false; error: PdfErrorInfo }> {
  if (file.size === 0) {
    return {
      ok: false,
      error: { kind: 'invalid_pdf', message: '该文件为空（0 字节）。', hint: '请确认文件是否完整。' },
    };
  }
  if (file.size > maxBytes) {
    const mb = Math.round(maxBytes / 1024 / 1024);
    return {
      ok: false,
      error: {
        kind: 'load_failed',
        message: `文件体积超过 ${mb} MB，浏览器内存可能不足。`,
        hint: '可以先用其它工具压缩 PDF，或拆分后分章阅读。',
      },
    };
  }
  try {
    const buffer = await file.arrayBuffer();
    return { ok: true, buffer };
  } catch {
    return {
      ok: false,
      error: {
        kind: 'load_failed',
        message: '无法读取该文件。',
        hint: '文件可能正在被其它程序占用，请关闭后重试。',
      },
    };
  }
}

/** 快速判断文件是否可能是 PDF（检查魔数 %PDF-）。 */
export function looksLikePdf(buffer: ArrayBuffer): boolean {
  if (buffer.byteLength < 5) return false;
  const head = new Uint8Array(buffer.slice(0, 5));
  return head[0] === 0x25 && head[1] === 0x50 && head[2] === 0x44 && head[3] === 0x46;
}

/**
 * 打开 PDF 文档。
 *
 * @param buffer 文件内容
 * @param password 加密 PDF 的密码
 */
export async function openPdf(
  buffer: ArrayBuffer,
  password?: string,
): Promise<OpenPdfResult> {
  if (!looksLikePdf(buffer)) {
    return {
      ok: false,
      needsPassword: false,
      error: {
        kind: 'invalid_pdf',
        message: '这不是一个有效的 PDF 文件。',
        hint: '请确认选择的是 .pdf 文件；本项目目前仅支持 PDF。',
      },
    };
  }

  try {
    // 复制一份数据交给 pdf.js：pdf.js 会「接管」传入的 ArrayBuffer，
    // 保留原始 buffer 以便在密码错误时用同一个文件重试。
    const data = new Uint8Array(buffer.slice(0));
    const loadingTask = pdfjs.getDocument({
      data,
      password,
      // Some CJK PDFs refer to Adobe's predefined character maps instead of
      // embedding Unicode mappings. Serve the matching pdf.js maps locally.
      cMapUrl: renderingResourceUrl('cmaps', 'pdf-cmaps'),
      cMapPacked: true,
      wasmUrl: renderingResourceUrl('wasm', 'pdf-wasm'),
      // 关闭范围请求相关能力（本地文件用不到）
      disableAutoFetch: false,
      disableStream: false,
    });
    const doc = await loadingTask.promise;
    return { ok: true, doc };
  } catch (error) {
    const reason = classifyPdfError(error);
    return { ok: false, needsPassword: reason.kind === 'password_required', error: reason };
  }
}

/**
 * 判断文档是否可能是扫描版（图片型 PDF）。
 *
 * 抽样前若干页，如果取到的可选文本极少，说明没有文本层，用户无法选中文字。
 */
export async function detectScannedPdf(
  doc: PDFDocumentProxy,
  samplePages = 3,
): Promise<boolean> {
  const pages = Math.min(samplePages, doc.numPages);
  let totalChars = 0;

  for (let pageNumber = 1; pageNumber <= pages; pageNumber += 1) {
    try {
      const page = await doc.getPage(pageNumber);
      const content = await page.getTextContent();
      const text = content.items
        .map((item) => ('str' in item ? item.str : ''))
        .join('')
        .trim();
      totalChars += text.length;
      // Later pages cannot lower the total below the full sample threshold.
      if (totalChars >= pages * 30) return false;
    } catch {
      // 单页失败不影响整体判断
    }
  }

  // 抽样页平均少于 30 个字符，基本可以判定为图片型 PDF
  return pages > 0 && totalChars / pages < 30;
}

/** 扫描版 PDF 的统一提示。 */
export function scannedPdfNotice(): PdfErrorInfo {
  return {
    kind: 'no_text_layer',
    message: '当前 PDF 可能是扫描版（图片型），无法直接选择文字。',
    hint: '本工具依赖 PDF 的文本层。未来版本计划加入 OCR 支持；当前可考虑先用其它工具做 OCR 后再导入。',
  };
}

/** 获取页面并返回其视口尺寸（用于初始缩放计算）。 */
export async function getPageSize(
  doc: PDFDocumentProxy,
  pageNumber: number,
): Promise<{ width: number; height: number }> {
  const page: PDFPageProxy = await doc.getPage(pageNumber);
  const viewport = page.getViewport({ scale: 1 });
  return { width: viewport.width, height: viewport.height };
}

export { pdfjs };
export type { PDFDocumentProxy, PDFPageProxy };
