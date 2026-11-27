import { useRef, useState } from 'react';
import { ArrowRight, Check, FileText, FolderOpen, Highlighter, KeyRound, Languages, Loader2, MessageSquareText, ShieldCheck, AlertTriangle } from 'lucide-react';
import { useAppStore } from '../../stores/useAppStore';
import type { UsePdfLoaderResult } from '../../hooks/usePdfLoader';

interface PdfDropzoneProps {
  loader: UsePdfLoaderResult;
  compact?: boolean;
  onOpenPdf?: () => void;
  onOpenSettings?: () => void;
}

export function PdfDropzone({ loader, compact = false, onOpenPdf, onOpenSettings }: PdfDropzoneProps) {
  const pdfError = useAppStore((s) => s.pdfError);
  const needsPassword = useAppStore((s) => s.pdfNeedsPassword);
  const local = useAppStore((s) => s.settings.translationEngine === 'local');
  const keyStatus = useAppStore((s) => s.apiKeyStatus);
  const serverStatus = useAppStore((s) => s.serverStatus);
  const setActiveTab = useAppStore((s) => s.setActiveTab);
  const [dragging, setDragging] = useState(false);
  const [password, setPassword] = useState('');
  const fallbackInput = useRef<HTMLInputElement | null>(null);
  const configured = keyStatus?.configured ?? serverStatus?.api_key_configured ?? false;
  const selectFile = () => onOpenPdf ? onOpenPdf() : fallbackInput.current?.click();

  return (
    <div className={compact ? 'p-5' : 'welcome-scroll h-full overflow-auto'}>
      <div className={compact ? '' : 'welcome'}>
        {!compact && <div className="welcome-heading"><span className="workspace-eyebrow"><span />你的阅读空间</span><h2>从一篇文献，开始理解。</h2><p>读原文、译选段，让思路在阅读中自然延续。</p></div>}
        <div className={compact ? '' : 'welcome-grid'}>
          <section className={`import-card ${dragging ? 'is-dragging' : ''}`}
            onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
            onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); }}
            onDrop={(event) => { event.preventDefault(); setDragging(false); const file = event.dataTransfer.files[0]; if (file && !loader.loading) void loader.openFile(file); }}
            aria-label="导入 PDF 文献">
            <div className="import-document-icon"><FileText size={31} strokeWidth={1.4} /><span>PDF</span></div>
            <h3>{dragging ? '松开，开始阅读' : '把文献放到这里'}</h3>
            <p>拖入 PDF 文件，或从本机选择</p>
            <button type="button" className="btn-primary import-button" onClick={selectFile} disabled={loader.loading}>
              {loader.loading ? <Loader2 size={17} className="animate-spin" /> : <FolderOpen size={17} />}
              {loader.loading ? '正在打开文献…' : '选择 PDF 文件'}{!loader.loading && <ArrowRight size={15} />}
            </button>
            {!onOpenPdf && <input ref={fallbackInput} type="file" accept="application/pdf,.pdf" hidden onChange={(event) => { const file = event.target.files?.[0]; if (file) void loader.openFile(file); event.target.value = ''; }} />}
            {pdfError && <div className="mt-4 flex w-full gap-3 text-left rounded-xl border border-danger/30 bg-danger/5 p-4 text-sm" role="alert"><AlertTriangle className="mt-0.5 size-5 shrink-0 text-danger" /><div><p className="font-medium text-danger">{pdfError.message}</p>{pdfError.hint && <p className="mt-1 text-ink-muted">{pdfError.hint}</p>}</div></div>}
            {needsPassword && <form className="mt-3 flex w-full flex-wrap items-center gap-2 rounded-xl border border-line bg-surface p-4" onSubmit={(event) => { event.preventDefault(); void loader.submitPassword(password); }}>
              <KeyRound size={17} className="text-ink-muted" /><label className="sr-only" htmlFor="pdf-password">PDF 打开密码</label><input id="pdf-password" type="password" className="input min-w-0 flex-1" placeholder="输入文献的打开密码" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="off" /><button type="submit" className="btn-primary" disabled={!password || loader.loading}>解锁文献</button>
            </form>}
            <span className="import-file-hint">支持可选中文字的 PDF · 扫描件需先 OCR</span>
            <div className="import-local"><ShieldCheck size={14} /><span>{local ? '文件在本机打开，阅读选段由本地模型翻译' : '文件在本机打开，翻译选段及启用的上下文发送给 DeepSeek'}</span></div>
          </section>
          {!compact && <section className="reading-demo" aria-label="选段翻译示例">
            <div className="demo-heading"><span>阅读时，理解就在旁边</span><span className="demo-tag">交互示意</span></div>
            <div className="demo-paper">
              <div className="demo-paper-top"><span>RESEARCH NOTES</span><span>p. 01</span></div>
              <h3>A closer look at attention</h3>
              <div className="demo-line" /><div className="demo-line short" />
              <p className="demo-source"><mark>Attention mechanisms help the model focus on relevant information.</mark></p>
              <div className="demo-line" /><div className="demo-line short" />
              <div className="demo-translation"><div><Languages size={15} /><span>中文译文</span><Check size={13} className="ml-auto" /></div><p>注意力机制帮助模型聚焦于相关信息。</p></div>
            </div>
            <p className="demo-caption"><Highlighter size={14} />选中段落，点击「翻译」，继续你的思考。</p>
          </section>}
        </div>
        {!compact && <>
          <div className="welcome-workflow" aria-label="阅读步骤">
            <div><span className="workflow-icon"><FolderOpen size={18} /></span><div><h3>打开文献</h3><p>拖入本地 PDF，直接阅读</p></div></div>
            <span className="workflow-connector" />
            <div><span className="workflow-icon"><Highlighter size={18} /></span><div><h3>选中段落</h3><p>圈出需要理解的词句</p></div></div>
            <span className="workflow-connector" />
            <div><span className="workflow-icon"><MessageSquareText size={18} /></span><div><h3>就地看译文</h3><p>保留公式、引用与上下文</p></div></div>
          </div>
          <div className="welcome-bottom">
            <button type="button" onClick={() => setActiveTab('translate')}><Languages size={15} /><span>只想翻译一段文字？</span><strong>打开文本翻译</strong><ArrowRight size={14} /></button>
            {onOpenSettings && <button type="button" onClick={onOpenSettings} className="welcome-key"><span className={configured ? 'text-success' : ''}>{local ? '本地翻译 · 切换模型' : configured ? 'API 翻译 · 切换模型' : '配置 API 或切换本地模型'}</span><ArrowRight size={14} /></button>}
          </div>
        </>}
      </div>
    </div>
  );
}

