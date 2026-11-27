/**
 * 可拖拽定位钩子（供翻译浮窗使用）。
 *
 * 支持：
 * - 指针拖拽（鼠标 / 触屏统一用 Pointer Events）
 * - 把浮窗**严格限制在浏览器可视区域内**（需求：浮窗不得超出可视区域）
 * - 窗口尺寸变化时重新夹取位置
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { clamp } from '../utils';

export interface DragPosition {
  x: number;
  y: number;
}

interface UseDraggableOptions {
  position: DragPosition;
  /** 浮窗尺寸（用于边界夹取）。 */
  size: { width: number; height: number };
  onPositionChange: (position: DragPosition) => void;
  /** 拖拽开始时回调（例如把浮窗置顶）。 */
  onDragStart?: () => void;
  /** 边距。 */
  margin?: number;
  enabled?: boolean;
}

export interface UseDraggableResult {
  /** 挂到拖拽手柄（通常是浮窗标题栏）上。 */
  onPointerDown: (event: React.PointerEvent) => void;
  dragging: boolean;
}

/** 把位置夹取到可视区域内。 */
export function clampToViewport(
  position: DragPosition,
  size: { width: number; height: number },
  margin = 12,
): DragPosition {
  const maxX = Math.max(margin, window.innerWidth - size.width - margin);
  const maxY = Math.max(margin, window.innerHeight - size.height - margin);
  return {
    x: clamp(position.x, margin, maxX),
    y: clamp(position.y, margin, maxY),
  };
}

export function useDraggable({
  position,
  size,
  onPositionChange,
  onDragStart,
  margin = 12,
  enabled = true,
}: UseDraggableOptions): UseDraggableResult {
  const [dragging, setDragging] = useState(false);
  const offset = useRef<DragPosition>({ x: 0, y: 0 });
  // 用 ref 保存最新值，避免把 position/size 放进 pointerdown 的依赖里导致频繁重建
  const latest = useRef({ position, size, onPositionChange, margin });
  latest.current = { position, size, onPositionChange, margin };

  // 窗口尺寸变化时把浮窗拉回可视区域
  useEffect(() => {
    const onResize = () => {
      const current = latest.current;
      const clamped = clampToViewport(current.position, current.size, current.margin);
      if (clamped.x !== current.position.x || clamped.y !== current.position.y) {
        current.onPositionChange(clamped);
      }
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const onPointerDown = useCallback(
    (event: React.PointerEvent) => {
      if (!enabled) return;
      // 只响应主键，避免右键菜单触发拖拽
      if (event.button !== 0) return;

      const target = event.target as HTMLElement;
      // 在交互元素上不启动拖拽
      if (target.closest('button:not([data-drag-page]), input, textarea, select, a, [data-no-drag]')) return;

      const handle = event.currentTarget as HTMLElement;
      offset.current = {
        x: event.clientX - latest.current.position.x,
        y: event.clientY - latest.current.position.y,
      };
      let moved = false;
      const origin = { x: event.clientX, y: event.clientY };

      const onMove = (moveEvent: PointerEvent) => {
        if (moveEvent.pointerId !== event.pointerId) return;
        if (!moved) {
          if (Math.hypot(moveEvent.clientX-origin.x, moveEvent.clientY-origin.y) < 3) return;
          moved = true;
          try { handle.setPointerCapture(moveEvent.pointerId); } catch { /* Window listeners still track the drag. */ }
          setDragging(true);
          onDragStart?.();
        }
        const current = latest.current;
        current.onPositionChange(
          clampToViewport(
            {
              x: moveEvent.clientX - offset.current.x,
              y: moveEvent.clientY - offset.current.y,
            },
            current.size,
            current.margin,
          ),
        );
      };

      const finish = (upEvent: PointerEvent) => {
        if (upEvent.pointerId !== event.pointerId) return;
        setDragging(false);
        try {
          handle.releasePointerCapture(upEvent.pointerId);
        } catch {
          // ignore
        }
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', finish);
        window.removeEventListener('pointercancel', finish);
      };

      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', finish);
      window.addEventListener('pointercancel', finish);
    },
    [enabled, onDragStart],
  );

  return { onPointerDown, dragging };
}
