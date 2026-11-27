import { useEffect, useMemo, useState, type RefObject } from 'react';
import { Trash2 } from 'lucide-react';
import { joinLineFragments, type ReadingMark } from '../../services/readingMarks';

interface Props {
  pageRef: RefObject<HTMLDivElement | null>;
  pageNumber: number;
  aspect: number;
  marks: ReadingMark[];
  onRemove: (id: string) => Promise<void>;
}

export function PageMarks({ pageRef, pageNumber, aspect, marks, onRemove }: Props) {
  const visible = useMemo(() => marks.map(mark => ({
    mark, regions: joinLineFragments(mark.regions.filter(region => region.pageNumber === pageNumber), aspect),
  })).filter(({ regions }) => regions.length > 0), [marks, pageNumber, aspect]);
  const [active, setActive] = useState<{ id: string; left: number; top: number } | null>(null);

  useEffect(() => {
    const page = pageRef.current;
    if (!page || !visible.length) return;
    const click = (event: MouseEvent) => {
      if (event.defaultPrevented || !window.getSelection()?.isCollapsed) return;
      const bounds = page.getBoundingClientRect();
      const x = (event.clientX - bounds.left) / bounds.width;
      const y = (event.clientY - bounds.top) / bounds.height;
      // Only a finished click opens the action. Text-layer dragging still selects normally.
      for (let i = visible.length - 1; i >= 0; i--) {
        const { mark, regions } = visible[i];
        const hit = regions.find(r => x >= r.left && x <= r.left + r.width && y >= r.top && y <= r.top + r.height);
        if (hit) {
          setActive({ id: mark.id, left: x, top: hit.top });
          return;
        }
      }
    };
    page.addEventListener('click', click);
    return () => page.removeEventListener('click', click);
  }, [visible, pageRef]);

  useEffect(() => {
    if (!active) return;
    const outside = (event: PointerEvent) => {
      if (!(event.target instanceof Element) || !event.target.closest('.mark-delete')) setActive(null);
    };
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setActive(null); };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('keydown', escape);
    };
  }, [active]);

  if (!visible.length) return null;
  return <>
    <div className="reading-mark-layer" aria-hidden="true">
      {visible.flatMap(({ mark, regions }) => regions.map((r, index) => (
        <span key={mark.id + '-' + index} className="reading-mark-stroke" data-mark-id={mark.id}
          style={{ backgroundColor: mark.color, left: r.left * 100 + '%', top: r.top * 100 + '%',
            width: r.width * 100 + '%', height: r.height * 100 + '%' }} />
      )))}
    </div>
    {visible.map(({ mark, regions }) => {
      const open = active?.id === mark.id;
      const pos = open ? active : regions[0];
      return <button type="button" key={mark.id} className="mark-delete" data-open={open}
        aria-label={'删除标记：' + mark.excerpt}
        style={{ left: 'clamp(2px, ' + pos.left * 100 + '%, calc(100% - 84px))',
          top: 'max(34px, ' + pos.top * 100 + '% - 3px)' }}
        onClick={event => { event.stopPropagation(); void onRemove(mark.id); }}>
        <Trash2 size={13} />删除标记
      </button>;
    })}
  </>;
}
