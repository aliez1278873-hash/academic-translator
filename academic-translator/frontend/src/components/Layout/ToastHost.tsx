/**
 * 轻量提示条（toast）。
 */

import { AlertTriangle, CheckCircle2, Info, X } from 'lucide-react';

import { useAppStore } from '../../stores/useAppStore';
import { cx } from '../../utils';

const ICONS = {
  info: Info,
  success: CheckCircle2,
  error: AlertTriangle,
} as const;

export function ToastHost() {
  const toasts = useAppStore((state) => state.toasts);
  const dismiss = useAppStore((state) => state.dismissToast);

  if (toasts.length === 0) return null;

  return (
    <div className="pointer-events-none fixed bottom-10 left-1/2 z-[70] flex w-[min(560px,92vw)] -translate-x-1/2 flex-col gap-2">
      {toasts.map((toast) => {
        const Icon = ICONS[toast.kind];
        return (
          <div
            key={toast.id}
            className={cx(
              'pointer-events-auto flex items-start gap-2 rounded-md border px-3 py-2 text-sm shadow-lg',
              toast.kind === 'error'
                ? 'border-danger/40 bg-surface text-danger'
                : toast.kind === 'success'
                  ? 'border-success/40 bg-surface text-ink'
                  : 'border-line bg-surface text-ink',
            )}
            role="status"
          >
            <Icon
              className={cx(
                'mt-0.5 size-4 shrink-0',
                toast.kind === 'error'
                  ? 'text-danger'
                  : toast.kind === 'success'
                    ? 'text-success'
                    : 'text-accent',
              )}
            />
            <p className="min-w-0 flex-1 leading-relaxed">{toast.message}</p>
            <button
              type="button"
              className="shrink-0 rounded p-0.5 text-ink-faint hover:text-ink"
              onClick={() => dismiss(toast.id)}
              aria-label="关闭提示"
            >
              <X className="size-3.5" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
