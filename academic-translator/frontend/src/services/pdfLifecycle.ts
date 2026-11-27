import type { PDFDocumentProxy } from 'pdfjs-dist';
import type { PdfErrorInfo } from '../types';

/** 把 pdf.js 抛出的异常转换为中文错误。 */
export function classifyPdfError(error: unknown): PdfErrorInfo {
  const name = error instanceof Error ? error.name : '';
  const message = error instanceof Error ? error.message : String(error);

  if (name === 'PasswordException' || /password/i.test(message)) {
    return {
      kind: 'password_required',
      message: '该 PDF 已加密，需要输入密码。',
      hint: '请输入打开文档所需的密码。',
    };
  }
  if (name === 'InvalidPDFException' || /invalid pdf/i.test(message)) {
    return {
      kind: 'invalid_pdf',
      message: 'PDF 文件已损坏或格式不受支持。',
      hint: '可以尝试用其它阅读器打开确认文件是否完好。',
    };
  }
  if (/Unexpected end of file|corrupt/i.test(message)) {
    return {
      kind: 'invalid_pdf',
      message: 'PDF 文件不完整（可能下载中断）。',
      hint: '请重新下载完整的文件后重试。',
    };
  }
  return {
    kind: 'load_failed',
    message: 'PDF 加载失败。',
    hint: message ? `技术信息：${message.slice(0, 160)}` : undefined,
  };
}

/** 安全释放文档资源。 */
export async function closePdf(doc: PDFDocumentProxy | null): Promise<void> {
  if (!doc) return;
  try {
    await doc.destroy();
  } catch {
    // 已销毁或正在销毁时忽略
  }
}
