import { useEffect, useRef, useState } from 'react';
import type { PDFDocumentProxy, PDFPageProxy } from 'pdfjs-dist';
import { analyzePage, type Box, type PageLayout } from '../../services/pageLayout';
import { translateBlock } from '../../services/layoutTranslation';
import { normalizeError } from '../../services/apiClient';
import { useAppStore } from '../../stores/useAppStore';
import { TranslationPaper, type SegmentResult } from './TranslationPaper';

interface Props {
  doc: PDFDocumentProxy; page: PDFPageProxy; documentId: string; scale: number;
  source: HTMLCanvasElement | null; layer: HTMLElement | null; onLocate: (box: Box) => void;
}
export function TranslationPane({ doc, page, documentId, scale, source, layer, onLocate }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  const [layout, setLayout] = useState<PageLayout | null>(null);
  const [error, setError] = useState('');
  const [analysisAttempt, setAnalysisAttempt] = useState(0);
  const [run, setRun] = useState(0);
  const [results, setResults] = useState<Record<string, SegmentResult>>({});
  const completed = useRef<Record<string, SegmentResult>>({});
  const settings = useAppStore(s => s.settings);
  const status = useAppStore(s => s.serverStatus);
  const identity = JSON.stringify([documentId, page.pageNumber, settings.translationEngine, settings.sendContext,
    settings.contextChars, settings.enableCache, status?.prompt_version, status?.model, status?.local_model,
    status?.translation_profile, status?.local_profile]);
  useEffect(() => {
    const row = host.current?.parentElement;
    if (!row) return;
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), { root: row.closest('[data-reader-scroll]') });
    observer.observe(row);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!visible || !source || layout || error) return;
    let current = true;
    analyzePage(doc, page, layer, source).then(value => { if (current) setLayout(value); })
      .catch(e => { if (current) setError(normalizeError(e).message); });
    return () => { current = false; };
  }, [doc, page, visible, source, layer, analysisAttempt, layout, error]);
  useEffect(() => { completed.current = {}; setResults({}); }, [identity]);
  useEffect(() => {
    if (!visible || !layout || layout.scanned) return;
    const controller = new AbortController();
    const { signal } = controller;
    async function translatePage(model: PageLayout) {
      const { settings: preferences, serverStatus } = useAppStore.getState();
      for (const [i, b] of model.blocks.entries()) {
        if (signal.aborted) return;
        if (completed.current[b.id]) continue;
        let value: SegmentResult;
        try {
          const text = await translateBlock(documentId, page.pageNumber, b, model.blocks[i - 1]?.text ?? '',
            model.blocks[i + 1]?.text ?? '', preferences, serverStatus, signal);
          value = { text };
        } catch (e) { value = { error: normalizeError(e).message }; }
        if (signal.aborted) return;
        completed.current = { ...completed.current, [b.id]: value };
        setResults(completed.current);
      }
    }
    void translatePage(layout);
    return () => controller.abort();
  }, [identity, visible, layout, run, documentId, page]);
  const { width, height } = page.getViewport({ scale });
  return <div ref={host} className="translation-slot" style={{ width: Math.floor(width), height: Math.floor(height) }}>
    {error ? <div className="paper-status">第 {page.pageNumber} 页解析失败。{error}
      <button className="paper-action" onClick={() => { setError(''); setAnalysisAttempt(n => n + 1); }}>重试本页</button></div>
      : layout?.scanned ? <div className="paper-status">第 {page.pageNumber} 页需先 OCR。请识别文字后重新打开文献。</div>
        : layout && source ? <TranslationPaper page={page} layout={layout} scale={scale} source={source} results={results}
          onLocate={onLocate} onRetry={id => { delete completed.current[id]; setRun(n => n + 1); }} />
          : <div className="paper-status">正在分析第 {page.pageNumber} 页…</div>}
  </div>;
}
