/** 桌面桥接保留浏览器降级；PDF 继续交给同一套本地解析逻辑。 */
export const isDesktop = typeof window !== 'undefined' && Boolean(window.academicDesktop);

function toFile(file: DesktopPdfFile): File {
  // 显式复制到 ArrayBuffer，兼容跨 Electron contextBridge 的 typed array。
  const bytes = new Uint8Array(file.bytes.length);
  bytes.set(file.bytes);
  return new File([bytes.buffer], file.name, {
    type: 'application/pdf',
    lastModified: file.lastModified,
  });
}

export async function pickPdfFile(): Promise<File | null> {
  const file = await window.academicDesktop?.pickPdf();
  return file ? toFile(file) : null;
}

export function onDesktopOpenFile(callback: (file: File) => void): () => void {
  return window.academicDesktop?.onOpenPdf((file) => callback(toFile(file))) ?? (() => {});
}
