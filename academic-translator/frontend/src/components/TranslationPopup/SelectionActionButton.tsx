import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Highlighter, Languages, NotebookPen, Palette, X } from 'lucide-react';

import { useAppStore } from '../../stores/useAppStore';
import type { TextSelection } from '../../types';
import { clamp, isMostlyCjk } from '../../utils';
import './selectionActions.css';

const COLORS = [
  { name: '麦黄', color: '#edc548' },
  { name: '薄荷绿', color: '#60bf94' },
  { name: '天蓝', color: '#6ab2ee' },
  { name: '蔷薇粉', color: '#e990a4' },
];

interface Props {
  onNote: (selection: TextSelection) => void;
  onMark: (selection: TextSelection, color: string) => Promise<boolean>;
}

export function SelectionActionButton({ onMark, onNote }: Props) {
  const selection = useAppStore(state => state.selection);
  const autoTranslate = useAppStore(state => state.settings.autoTranslateOnSelect);
  const openPopup = useAppStore(state => state.openPopup);
  const translateSelection = useAppStore(state => state.translateSelection);
  const dismissSelection = useAppStore(state => state.dismissSelection);
  const closeAllPopups = useAppStore(state => state.closeAllPopups);
  const [customSelection, setCustomSelection] = useState<TextSelection | null>(null);
  const [customColor, setCustomColor] = useState('#ad8cdd');
  const [saving, setSaving] = useState(false);
  const toolbar = useRef<HTMLDivElement>(null);
  const timer = useRef(0);
  const translated = useRef<TextSelection | null>(null);
  const subject = customSelection ?? selection;
  const canTranslate = !!subject && subject.text.length >= 4 && !isMostlyCjk(subject.text);
  const [position, setPosition] = useState({ left: 0, top: 0 });

  useLayoutEffect(() => {
    if (!subject || !toolbar.current) return;
    const { width, height } = toolbar.current.getBoundingClientRect();
    const { left, right, top, bottom } = subject.anchor;
    setPosition({
      left: clamp((left + right - width) / 2, 8, window.innerWidth - width - 8),
      top: clamp(bottom + height + 16 < window.innerHeight ? bottom + 8 : top - height - 8,
        8, window.innerHeight - height - 8),
    });
  }, [subject, customSelection]);

  useEffect(() => {
    if (!subject) return;
    const hide = () => { setCustomSelection(null); dismissSelection(); };
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !toolbar.current?.contains(event.target)) hide();
    };
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') hide(); };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    document.addEventListener('scroll', hide, true);
    window.addEventListener('resize', hide);
    return () => {
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('keydown', escape);
      document.removeEventListener('scroll', hide, true);
      window.removeEventListener('resize', hide);
    };
  }, [subject, dismissSelection]);

  useEffect(() => {
    if (!selection || !autoTranslate || !canTranslate || customSelection || translated.current === selection) return;
    timer.current = window.setTimeout(() => {
      translated.current = selection;
      translateSelection(openPopup(selection));
    }, 700);
    return () => window.clearTimeout(timer.current);
  }, [autoTranslate, canTranslate, customSelection, openPopup, selection, translateSelection]);

  if (!subject) return null;
  const save = async (color: string) => {
    if (saving) return;
    window.clearTimeout(timer.current);
    setSaving(true);
    const saved = await onMark(subject, color);
    setSaving(false);
    if (saved) {
      setCustomSelection(null);
      if (useAppStore.getState().selection === subject) {
        dismissSelection();
        window.getSelection()?.removeAllRanges();
      }
    }
  };

  return (
    <div ref={toolbar} className="selection-tools" style={position} role="toolbar" aria-label="选区操作"
      onMouseDown={event => { if (!(event.target instanceof HTMLInputElement)) event.preventDefault(); }}
      onPointerEnter={() => window.clearTimeout(timer.current)}>
      {!customSelection && canTranslate && (
        <>
          <button className="selection-action" type="button" onClick={() => {
            translated.current = subject;
            window.clearTimeout(timer.current);
            translateSelection(openPopup(subject));
            dismissSelection();
          }}><Languages size={15} />翻译</button>
          <span className="selection-divider" />
        </>
      )}
      {!!subject.markRegions?.length && (customSelection ? (
        <>
          <label className="selection-custom-color">
            <input type="color" aria-label="自定义标记颜色" value={customColor}
              onChange={event => setCustomColor(event.target.value)} />
            自选颜色
          </label>
          <button className="selection-action" type="button" disabled={saving}
            onClick={() => void save(customColor)}><Highlighter size={14} />应用标记</button>
        </>
      ) : (
        <div className="selection-palette" role="group" aria-label="高亮标记颜色">
          {COLORS.map(({ color, name }) => (
            <button key={color} type="button" className="selection-swatch" aria-label={name + '标记'}
              title={name + '标记'} disabled={saving} onClick={() => void save(color)}>
              <span style={{ backgroundColor: color }} />
            </button>
          ))}
          <button className="selection-icon" type="button" title="自选标记颜色" aria-label="自选标记颜色"
            onClick={() => { window.clearTimeout(timer.current); setCustomSelection(subject); }}>
            <Palette size={15} />
          </button>
        </div>
      ))}
      <span className="selection-divider" />
      {!customSelection && !!subject.markRegions?.length && <button type="button" className="selection-action" onClick={() => {
        window.clearTimeout(timer.current);
        onNote(subject);
        dismissSelection();
        window.getSelection()?.removeAllRanges();
      }}><NotebookPen size={14}/>笔记</button>}
      <button className="selection-icon" type="button" title="取消选择" aria-label="取消选择"
        onClick={() => {
          window.clearTimeout(timer.current);
          setCustomSelection(null);
          dismissSelection();
          closeAllPopups();
          window.getSelection()?.removeAllRanges();
        }}><X size={14} /></button>
    </div>
  );
}
