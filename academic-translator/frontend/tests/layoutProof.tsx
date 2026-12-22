import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { openPdf } from '../src/services/pdfService';
import { analyzePage, type Box } from '../src/services/pageLayout';
import { TranslationPaper } from '../src/components/PdfViewer/TranslationPaper';

// Re-render the same mounted test paper when comparing fixed text-length variants.
export let replayBlockText: ((id: string, text: string) => void) | undefined;

// Dev-only harness. All layout decisions come from the same module as the reader.
export async function proof(data: string, scale: number, long: boolean, chinese: string[],
  replay?: { pageNumber: number; segments: Record<string, {source: string; text?: string; error?: string}> }) {
  const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
  const res = await openPdf(bytes.buffer);
  if (!res.ok) throw Error(res.error.message);
  const page = await res.doc.getPage(replay?.pageNumber ?? 4);
  const source = document.createElement('canvas');
  const viewport = page.getViewport({ scale });
  source.width = Math.floor(viewport.width); source.height = Math.floor(viewport.height);
  await page.render({ canvas: source, viewport, recordOperations: true }).promise;
  let layer: HTMLDivElement | undefined;
  if (replay) {
    const { TextLayer } = await import('pdfjs-dist');
    layer = document.createElement('div');
    layer.className = 'textLayer';
    layer.style.setProperty('--total-scale-factor', String(scale));
    document.body.append(layer);
    await new TextLayer({ textContentSource: await page.getTextContent(), container: layer, viewport }).render();
  }
  const layout = await analyzePage(res.doc, page, layer, source);
  layer?.remove();
  const host = document.createElement('main');
  host.style.cssText = 'position:absolute;top:0;left:0;display:flex;gap:8px;background:#ddd';
  document.body.replaceChildren(host);
  host.append(source);
  const right = document.createElement('div');
  host.append(right);
  const results = Object.fromEntries(layout.blocks.map((b, i) => {
    if (replay) {
      const captured = replay.segments[b.id];
      if (captured?.source !== b.text) throw Error('Desktop block mismatch: ' + b.id);
      return [b.id, { text: captured.text, error: captured.error }];
    }
    const markers = b.text.match(/\[\[F\d+\]\]/g) ?? [];
    const translated = chinese[i] ?? '核对版面的中文示例。';
    let text = translated.replace(/§/g, () => markers.shift() ?? '');
    if (markers.length) text += markers.join('、');
    if (long && /class-discriminative/.test(b.text)) text += '为了清楚说明各个梯度在这一计算过程中的作用，读者可以结合图中的特征图逐一对照。'.repeat(18);
    return [b.id, { text }];
  }));
  const locate = (box: Box) => {
    let mark = host.querySelector<HTMLElement>('[data-proof-location]');
    if (!mark) { mark = document.createElement('div'); mark.dataset.proofLocation = ''; host.append(mark); }
    mark.style.cssText = 'position:absolute;outline:2px solid teal;pointer-events:none';
    Object.assign(mark.style, { left: box.x * scale + 'px', top: box.y * scale + 'px', width: box.w * scale + 'px', height: box.h * scale + 'px' });
  };
  const root = createRoot(right);
  const render = () => flushSync(() => root.render(<TranslationPaper page={page} layout={layout} source={source} scale={scale}
    results={{ ...results }} onRetry={() => { }} onLocate={locate} />));
  render();
  replayBlockText = replay ? (id, text) => {
    if (!(id in results)) throw Error('Unknown replay block: ' + id);
    results[id] = { text };
    render();
  } : undefined;
  return layout;
}
