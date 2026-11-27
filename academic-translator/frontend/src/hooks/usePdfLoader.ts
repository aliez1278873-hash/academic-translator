import { useCallback, useEffect, useRef, useState } from 'react';
import type { PDFDocumentProxy } from 'pdfjs-dist';
import { useAppStore } from '../stores/useAppStore';
import { classifyPdfError, closePdf } from '../services/pdfLifecycle';
import { identifyDocument, rememberDocument } from '../services/recentDocuments';
import type { PdfDocumentInfo } from '../types';

export interface UsePdfLoaderResult {
  openFile: (file: File) => Promise<void>;
  submitPassword: (password: string) => Promise<void>;
  closeDocument: () => Promise<void>;
  loading: boolean;
  pendingFile: File | null;
}

export function usePdfLoader(): UsePdfLoaderResult {
  const [loading, setLoading] = useState(false);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const currentDoc = useRef<PDFDocumentProxy | null>(null);
  const generation = useRef(0);

  useEffect(() => () => {
    generation.current++;
    void closePdf(currentDoc.current);
    currentDoc.current = null;
  }, []);

  const openFile = useCallback(async (file: File, password?: string) => {
    const request = ++generation.current;
    const { setPdfDoc, setPdfError, setPdfStatus, pushToast, closeAllPopups, setSelection } = useAppStore.getState();
    let candidate: PDFDocumentProxy | null = null;
    try {
      if (!/\.pdf$/i.test(file.name) && file.type !== 'application/pdf') {
        setPdfError({ kind: 'invalid_pdf', message: '仅支持 PDF 文件。' });
        pushToast('error', '仅支持导入 PDF 文件。');
        return;
      }
      setPendingFile(file);
      setLoading(true);
      setPdfError(null);
      setPdfStatus('loading');
      const { readFileBuffer, openPdf, detectScannedPdf, scannedPdfNotice } = await import('../services/pdfService');
      if (request !== generation.current) return;
      const data = await readFileBuffer(file);
      if (request !== generation.current) return;
      if (!data.ok) {
        setPdfError(data.error);
        pushToast('error', data.error.message);
        return;
      }
      const result = await openPdf(data.buffer, password);
      if (result.ok) candidate = result.doc;
      if (request !== generation.current) return;
      if (!result.ok) {
        const error = password && result.needsPassword ? { ...result.error, message: '密码错误，请重新输入。' } : result.error;
        setPdfError(error, result.needsPassword);
        pushToast('error', error.message);
        return;
      }
      const doc = result.doc;
      if (!doc.numPages) {
        setPdfError({ kind: 'invalid_pdf', message: '该 PDF 没有任何页面。' });
        return;
      }
      const [documentId, likelyScanned] = await Promise.all([
        identifyDocument(data.buffer, doc.fingerprints.join('-')),
        detectScannedPdf(doc),
      ]);
      if (request !== generation.current) return;
      const previous = currentDoc.current;
      currentDoc.current = doc;
      candidate = null;
      closeAllPopups();
      setSelection(null);
      const info: PdfDocumentInfo = { documentId, name: file.name, size: file.size, pageCount: doc.numPages, likelyScanned };
      setPdfDoc(doc, info);
      setPendingFile(null);
      void closePdf(previous);
      if (likelyScanned) {
        const notice = scannedPdfNotice();
        pushToast('error', notice.message);
      } else {
        pushToast('success', `已打开《${file.name}》，共 ${doc.numPages} 页。`);
      }
      try {
        await rememberDocument({ documentId, name: file.name, pageCount: doc.numPages, openedAt: Date.now() }, data.buffer);
      } catch {
        pushToast('error', '文献已打开，但本机未能保存索引。请检查可用存储空间。');
      }
    } catch (error) {
      if (request !== generation.current) return;
      const info = classifyPdfError(error);
      setPdfError(info);
      pushToast('error', info.message);
    } finally {
      if (candidate) void closePdf(candidate);
      if (request === generation.current) setLoading(false);
    }
  }, []);

  const submitPassword = useCallback(async (password: string) => {
    if (pendingFile) await openFile(pendingFile, password);
  }, [openFile, pendingFile]);

  const closeDocument = useCallback(async () => {
    generation.current++;
    const previous = currentDoc.current;
    currentDoc.current = null;
    setPendingFile(null);
    setLoading(false);
    const { closeAllPopups, setPdfDoc, setSelection } = useAppStore.getState();
    closeAllPopups();
    setSelection(null);
    setPdfDoc(null, null);
    await closePdf(previous);
  }, []);

  return { openFile, submitPassword, closeDocument, loading, pendingFile };
}
