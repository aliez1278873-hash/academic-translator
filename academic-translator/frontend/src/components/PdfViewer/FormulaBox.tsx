import { useRef, useState, type PointerEvent } from 'react';
import type { MarkRegion } from '../../types';
import { createAreaNote, type ReadingNote } from '../../services/readingNotes';

type Point = { x: number; y: number };
type BoxEvent = PointerEvent<HTMLDivElement>;

function pagePoint(event: BoxEvent): Point {
  const bounds = event.currentTarget.getBoundingClientRect();
  const clamp = (value: number) => Math.min(1, Math.max(0, value));
  return {
    x: clamp((event.clientX - bounds.left) / bounds.width),
    y: clamp((event.clientY - bounds.top) / bounds.height),
  };
}

function rectangle(pageNumber: number, start: Point, end: Point): MarkRegion {
  return {
    pageNumber,
    left: Math.min(start.x, end.x),
    top: Math.min(start.y, end.y),
    width: Math.abs(start.x - end.x),
    height: Math.abs(start.y - end.y),
  };
}

export function FormulaBox({ pageNumber, onSelect }: {
  pageNumber: number;
  onSelect: (note: ReadingNote) => void;
}) {
  const drag = useRef<{ origin: Point; pointerId: number } | null>(null);
  const [rect, setRect] = useState<MarkRegion | null>(null);

  function reset() {
    drag.current = null;
    setRect(null);
  }

  function start(event: BoxEvent) {
    if (!event.isPrimary || event.button !== 0) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { origin: pagePoint(event), pointerId: event.pointerId };
  }

  function selection(event: BoxEvent) {
    if (drag.current?.pointerId === event.pointerId)
      return rectangle(pageNumber, drag.current.origin, pagePoint(event));
  }

  function finish(event: BoxEvent) {
    const box = selection(event);
    if (!box) return;
    reset();
    const bounds = event.currentTarget.getBoundingClientRect();
    if (box.width * bounds.width >= 4 && box.height * bounds.height >= 4)
      onSelect(createAreaNote(box));
  }

  return <div className="absolute inset-0 z-10 cursor-crosshair touch-none select-none" data-formula-box
    onPointerDown={start} onPointerMove={event => {
      const box = selection(event);
      if (box) setRect(box);
    }}
    onPointerCancel={reset} onLostPointerCapture={reset} onPointerUp={finish}>
    {rect && <span className="absolute border-2 border-accent bg-accent/10" style={{
      left: rect.left * 100 + '%', top: rect.top * 100 + '%',
      width: rect.width * 100 + '%', height: rect.height * 100 + '%',
    }}/>}
  </div>;
}
